"""v0.8.16 build glue: image tool, signed update bundle, units/hook wiring, grub config."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
sys.path.insert(0, str(LIB))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_layout as L  # noqa: E402
import stickllm_updater as U  # noqa: E402
import ab_image_tool as T  # noqa: E402


def _load_bundle_script():
    spec = importlib.util.spec_from_file_location("make_update_bundle", ROOT / "scripts" / "make-update-bundle.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sfdisk_doc_from_plan():
    return {
        "partitiontable": {
            "label": "gpt",
            "partitions": [
                {
                    "node": f"img{p['number']}",
                    "start": p["start_mib"] * L.MIB // L.SECTOR,
                    "size": p["size_mib"] * L.MIB // L.SECTOR,
                    "type": p["guid"],
                }
                for p in L.plan()
            ],
        }
    }


def test_offsets_match_plan_and_image_size():
    out = dict(line.split("=", 1) for line in T.offsets())
    assert int(out["IMAGE_BYTES"]) == L.image_bytes()
    assert int(out["P5_OFFSET"]) == L.data_start_bytes()
    assert out["P2_LABEL"] == "STICKLLM-OSA" and out["P3_LABEL"] == "STICKLLM-OSB"
    assert out["P4_LABEL"] == "" and out["P5_LABEL"] == "STICKLLM-DATA"
    assert int(out["P5_OFFSET"]) % L.MIB == 0


def test_validate_roundtrip_and_mismatch(tmp_path, capsys):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_sfdisk_doc_from_plan()))
    assert T.main(["validate", str(good), str(L.image_bytes())]) == 0
    bad_doc = _sfdisk_doc_from_plan()
    bad_doc["partitiontable"]["partitions"][2]["size"] -= 2048
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_doc))
    assert T.main(["validate", str(bad)]) == 1
    assert "MISMATCH" in capsys.readouterr().out


def test_initial_grubenv_selects_slot_a(tmp_path):
    out = tmp_path / "grubenv"
    assert T.main(["grubenv", str(out)]) == 0
    data = out.read_bytes()
    assert len(data) == L.GRUBENV_SIZE
    env = L.parse_grubenv(data)
    assert env["slot"] == "a" and env.get("trial_slot", "") == ""


def test_signed_bundle_is_accepted_by_the_updater(tmp_path):
    slot = tmp_path / "slot"
    (slot / "live").mkdir(parents=True)
    for rel, body in (("live/vmlinuz", b"k"), ("live/initrd.img", b"i"), ("live/filesystem.squashfs", b"s" * 4096)):
        (slot / rel).write_bytes(body)
    seed = bytes(range(32))
    mod = _load_bundle_script()
    # Fake squash has no stickllm.json — lab allow_relabel skips VER2 for this unit test.
    doc = mod.build(
        slot, "0.8.17", "https://updates.example/os.tar", seed, tmp_path / "out", "0.8.16",
        allow_relabel=True,
    )
    pub = U.ed25519.public_key(seed)
    payload = U.verify_manifest(json.loads((tmp_path / "out" / "manifest.json").read_text()), pub)
    assert payload["version"] == "0.8.17" and payload["os_image_url"].startswith("https://")
    tar_path = tmp_path / "out" / "StickLLM-os-0.8.17.tar"
    assert tar_path.stat().st_size == payload["os_image_bytes"]
    assert U.sha256_file(tar_path) == payload["os_image_sha256"] == doc["payload"]["os_image_sha256"]
    with tarfile.open(tar_path) as tar:
        names = {m.name for m in U.safe_members(tar)}
    assert names == set(U.SLOT_FILES) | {U.SLOT_MANIFEST}
    # tampering with the payload invalidates the signature
    forged = json.loads((tmp_path / "out" / "manifest.json").read_text())
    forged["payload"]["os_image_url"] = "https://evil.example/os.tar"
    with pytest.raises(U.ManifestError):
        U.verify_manifest(forged, pub)


def test_units_and_hook_wiring():
    units = ROOT / "overlay" / "etc" / "systemd" / "system"
    fb = (units / "stickllm-firstboot.service").read_text()
    assert "ConditionKernelCommandLine=stickllm.layout=ab" in fb
    assert "Before=" in fb and "stickllm-agent-install.service" in fb
    assert (units / "stickllm-os-commit.service").exists()
    assert (units / "stickllm-updater@.service").exists()
    hook = (ROOT / "live-build" / "hooks" / "normal" / "0100-stickllm-setup.hook.chroot").read_text()
    assert "systemctl enable stickllm-firstboot.service" in hook
    assert "systemctl enable stickllm-os-commit.service" in hook
    pk = (ROOT / "live-build" / "package-lists" / "stickllm.list.chroot").read_text().split()
    assert "gdisk" in pk and "dosfstools" in pk


def test_grub_ab_cfg_matches_layout_labels_and_cmdline():
    cfg = (ROOT / "boot" / "grub-ab.cfg").read_text()
    for label in (L.LABEL_A, L.LABEL_B):
        assert label in cfg
    assert "stickllm.layout=ab" in cfg and "stickllm.slot=${boot_slot}" in cfg
    assert "save_env --file $envfile slot trial_slot tries_left failed_slot" in cfg
    assert not re.search(r"\r", cfg)


def test_filesystem_labels_fit_their_filesystems():
    assert L.label_problems() == []
    assert len(L.LABEL_ESP) <= 11, "mformat truncates longer FAT labels (STICKLLM-BOOT became STICKLLM-BO, ISS-185)"
    assert all(len(x) <= 16 for x in (L.LABEL_A, L.LABEL_B, L.LABEL_DATA))
    assert {p["label"] for p in L.plan()} >= {L.LABEL_ESP, L.LABEL_A, L.LABEL_B, L.LABEL_DATA}


def test_grub_finds_the_boot_partition_by_file_not_label():
    cfg = (ROOT / "boot" / "grub-ab.cfg").read_text()
    script = (ROOT / "scripts" / "lib" / "build-ab-image.sh").read_text()
    for text in (cfg, script):
        assert "--file /EFI/stickllm/grub.cfg --set=esp" in text
        assert "--label STICKLLM-BOOT" not in text and f"--label {L.LABEL_ESP}" not in text
        assert "insmod search_fs_file" in text
    assert re.search(r"--modules=\"[^\"]*\bsearch_fs_file\b", script)
    assert 'fatlabel "$WORK/esp.fat"' in script, "the build must read back the FAT label it wrote"


def test_grub_refuses_empty_osroot_and_reprobes_in_menuentries():
    """ISS-191/192/194: empty osroot, no label search, no sleep insmod on stick GRUB."""
    cfg = (ROOT / "boot" / "grub-ab.cfg").read_text().replace("\r", "")
    script = (ROOT / "scripts" / "lib" / "build-ab-image.sh").read_text().replace("\r", "")
    qemu = (ROOT / "scripts" / "qemu-ab-usb-boot.sh").read_text().replace("\r", "")
    code = "\n".join(line for line in cfg.splitlines() if not line.lstrip().startswith("#"))
    head, _, _ = code.partition("menuentry")
    assert "linux ($osroot)" not in code, "never expand an empty ($osroot) into linux"
    assert "--set=osroot" not in head
    assert "search --label" not in code, "ISS-192: GRUB must not search --label for the OS slot"
    assert "insmod search_label" not in code
    assert "insmod sleep" not in code, "ISS-194: sleep is not in bake BOOTX64; failed insmod pauses"
    assert re.search(r"^sleep\b", code, re.M) is None
    assert "set timeout=10" in code
    assert "set timeout_style=menu" in code
    assert code.count("search --no-floppy --file /live/vmlinuz --set=osroot") >= 8
    assert "if [ -z \"$osroot\" ]" in code
    assert "set root=$osroot" in code
    assert "linux /live/vmlinuz" in code
    assert "initrd /live/initrd.img" in code
    assert "live-media=/dev/disk/by-label/STICKLLM-OSA" in code or "live-media=/dev/disk/by-label/${os_label}" in code
    assert "STICKLLM-OSA" in code and "StickLLM-OSA" not in code
    assert re.search(r"if \[ -z \"\$esp\" \]; then\s*\n\s*configfile", script) is None
    assert "else\n  configfile ($esp)/EFI/stickllm/grub.cfg" in script
    assert "sleep 2" in script and "sleep 3" in script
    assert "usb-storage,drive=stick,removable=on" in qemu
    assert "-device virtio-blk" not in qemu and "if=virtio,format" not in qemu


def test_updater_finds_the_boot_partition_with_the_short_label():
    src = (ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_updater.py").read_text()
    assert "layout.LABEL_ESP" in src and "STICKLLM-BOOT" not in src


def test_build_scripts_pass_layout_through():
    build = (ROOT / "scripts" / "build.sh").read_text()
    assert 'VERSION="${STICKLLM_VERSION:-0.8.18}"' in build
    assert '-e "STICKLLM_LAYOUT=${LAYOUT}"' in build
    live = (ROOT / "scripts" / "lib" / "docker-build-live.sh").read_text()
    assert 'STICKLLM_A0_SEED=0' in live.split("# 0.8.16: ISO bakes", 1)[0]
    ver = json.loads((ROOT / "overlay" / "opt" / "stickllm" / "ui" / "stickllm.json").read_text())
    # Overlay stamp may lead the build.sh default until the next bake bumps both.
    assert ver["version"].startswith("0.8.")
    assert L.OS_MIB == 6 * 1024
