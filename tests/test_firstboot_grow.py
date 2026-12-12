"""Phase B: first-boot grow state machine, ordering gate and free-space gate (offline, simulated disk)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
sys.path.insert(0, str(LIB))

import stickllm_firstboot as F  # noqa: E402
import stickllm_layout as L  # noqa: E402

GIB = 1 << 30
MANIFEST = {"agent_zero_loaded_bytes": 8_601_000_000, "model_copy_bytes": 0}
CMD_AB = "boot=live stickllm.layout=ab stickllm.slot=a"


# Real sfdisk on a stick whose backup GPT is not at the end yet: the runner appends stderr to stdout,
# and the JSON parse used to die on it ("Extra data") so the grow never ran (ISS-186).
SFDISK_STDERR_NOISE = (
    "GPT PMBR size mismatch (68685823 != 120831999) will be corrected by write.\n"
    "The backup GPT table is not on the end of the device.\n"
)


class FakeDisk:
    """Just enough sfdisk/lsblk/resize2fs/df behaviour to drive the state machine."""

    def __init__(self, disk_bytes, fail=None, avail_override=None, fstype="ext4", label=L.LABEL_DATA, stale_lastlba=None):
        self.disk_bytes = disk_bytes
        self.sectors = disk_bytes // 512
        self.lastlba = self.sectors - 34
        self.stale_lastlba = stale_lastlba
        self.data_start = L.data_start_bytes() // 512
        self.data_size = L.DATA_FLASH_MIB * L.MIB // 512
        self.fs_blocks = self.data_size * 512 // 4096
        self.calls = []
        self.fail = dict(fail or {})
        self.avail_override = avail_override
        self.fstype = fstype
        self.label = label
        self.header_fixed = False
        self.used = 7_800_000_000

    def run(self, argv, input=None, timeout=0):
        self.calls.append(argv[0])
        name = argv[0]
        if self.fail.get(name, 0) > 0:
            self.fail[name] -= 1
            return 1, f"{name}: simulated failure"
        if name == "findmnt":
            return 0, "/dev/sdx2\n"
        if name == "lsblk" and "-ndo" in argv:
            return 0, "sdx\n"
        if name == "lsblk":
            doc = {"blockdevices": [{
                "name": "sdx", "path": "/dev/sdx", "size": self.disk_bytes, "type": "disk",
                "children": [{
                    "name": "sdx5", "path": "/dev/sdx5", "size": self.data_size * 512, "type": "part",
                    "label": self.label, "fstype": self.fstype, "partn": 5,
                }],
            }]}
            return 0, json.dumps(doc)
        if name == "sfdisk" and argv[1] == "-J":
            parts = [{"node": f"/dev/sdx{p['number']}", "start": p["start_mib"] * L.MIB // 512,
                      "size": p["size_mib"] * L.MIB // 512} for p in L.plan()[:-1]]
            parts.append({"node": "/dev/sdx5", "start": self.data_start, "size": self.data_size})
            seen_lastlba = self.lastlba if self.header_fixed or self.stale_lastlba is None else self.stale_lastlba
            text = json.dumps({"partitiontable": {"label": "gpt", "lastlba": seen_lastlba, "partitions": parts}}, indent=3)
            return 0, text + "\n" + SFDISK_STDERR_NOISE
        if name == "sgdisk":
            self.header_fixed = True
            return 0, ""
        if name == "sfdisk" and "-N" in argv:
            assert input == ", +\n"
            self.data_size = self.lastlba - self.data_start + 1
            return 0, ""
        if name in ("partx", "partprobe", "udevadm"):
            return 0, ""
        if name == "resize2fs":
            self.fs_blocks = self.data_size * 512 // 4096
            return 0, ""
        if name == "dumpe2fs":
            return 0, f"Block count:              {self.fs_blocks}\nBlock size:               4096\n"
        if name == "df":
            avail = self.avail_override if self.avail_override is not None else self.fs_blocks * 4096 - self.used
            return 0, f"      Avail\n{avail}\n"
        raise AssertionError(f"unexpected command {argv}")


def _run(disk, tmp_path, manifest=MANIFEST, cmdline=CMD_AB):
    return F.run_firstboot(
        disk.run, manifest, tmp_path / "state", tmp_path / "status.json", cmdline, tmp_path / "mnt",
        sleep=lambda s: None,
    )


def test_required_free_matches_the_plan_for_todays_manifest():
    assert F.required_free_bytes(MANIFEST) == int(round(11.4 * GIB))
    assert F.required_free_bytes({"agent_zero_loaded_bytes": 8_601_000_000, "model_copy_bytes": GIB}) > int(round(12.4 * GIB)) - 1


def test_64gb_stick_grows_then_passes_the_gate(tmp_path):
    disk = FakeDisk(61_865_984_000)
    doc = _run(disk, tmp_path)
    assert doc["state"] == "ok", doc
    assert disk.data_size * 512 > 36 * GIB
    # order: preflight listing, header fix, partition grow, reread, resize, verify, df
    order = [c for c in disk.calls if c in ("sgdisk", "resize2fs", "df")]
    assert order == ["sgdisk", "resize2fs", "df"]
    assert disk.calls.index("sfdisk") < disk.calls.index("resize2fs")
    assert (tmp_path / "state" / F.GROW_STATE).read_text().startswith("verified")
    assert F.require_ready(tmp_path / "state", F.boot_id()) == (True, "ready")


def test_stale_gpt_header_on_a_larger_disk_still_grows(tmp_path):
    stale = 35_167_141_888 // 512 - 34
    disk = FakeDisk(61_865_984_000, stale_lastlba=stale)
    doc = _run(disk, tmp_path)
    assert doc["state"] == "ok", doc
    saved = json.loads((tmp_path / "state" / "grow.json").read_text())
    assert saved["already_full"] is False
    assert saved["last_lba"] == stale
    assert saved["real_last_lba"] == disk.lastlba
    assert disk.calls.count("sgdisk") == 1
    assert disk.data_size * 512 > 36 * GIB
    assert (tmp_path / "state" / F.GATE_STATE).read_text().startswith("ok\n")


def test_sfdisk_json_survives_stderr_warnings_before_and_after():
    body = json.dumps(
        {"partitiontable": {"label": "gpt", "lastlba": 9, "partitions": [{"node": "/dev/sdx1", "start": 1, "size": 2}]}},
        indent=3,
    )
    noise = SFDISK_STDERR_NOISE
    for text in (body, noise + body, body + "\n" + noise, noise + body + noise):
        assert F.parse_sfdisk_json(text)["partitiontable"]["lastlba"] == 9
    for bad in ("", "no json here", "{broken", "{}"):
        with pytest.raises(F.GrowError):
            F.parse_sfdisk_json(bad)


def test_unparseable_tool_output_fails_cleanly_instead_of_crashing(tmp_path):
    class Garbled(FakeDisk):
        def run(self, argv, input=None, timeout=0):
            if argv[0] == "sfdisk" and argv[1] == "-J":
                return 0, "totally not json"
            return super().run(argv, input, timeout)

    doc = _run(Garbled(61_865_984_000), tmp_path)
    assert doc["state"] == "failed" and "Agent Zero not installed" in doc["message"]


def test_load_is_refused_until_grow_and_gate_have_passed(tmp_path):
    sdir = tmp_path / "state"
    ok, why = F.require_ready(sdir, "boot-1")
    assert not ok and "not been verified" in why
    sdir.mkdir()
    (sdir / F.GROW_STATE).write_text("verified\n")
    ok, why = F.require_ready(sdir, "boot-1")
    assert not ok and "free-space" in why
    (sdir / F.GATE_STATE).write_text("ok\nboot-1\n")
    assert F.require_ready(sdir, "boot-1") == (True, "ready")
    assert not F.require_ready(sdir, "boot-2")[0], "gate is re-evaluated every boot"
    (sdir / F.GATE_STATE).write_text("fail\nboot-1\n")
    assert not F.require_ready(sdir, "boot-1")[0]


def test_stale_state_files_are_cleared_before_a_run(tmp_path):
    sdir = tmp_path / "state"
    sdir.mkdir()
    (sdir / F.GATE_STATE).write_text("ok\nold\n")
    disk = FakeDisk(61_865_984_000, fail={"sfdisk": 99})
    doc = _run(disk, tmp_path)
    assert doc["state"] == "failed"
    assert not (sdir / F.GATE_STATE).exists() and not (sdir / F.GROW_STATE).exists()


def test_small_virtual_disk_fails_the_space_gate_with_a_clear_message(tmp_path):
    # Force post-grow free space under the load gate (~11.4 GiB). With 6 GiB OS
    # slots a 36 GiB disk can leave >11.4 GiB free after grow, so pin avail.
    disk = FakeDisk(36 * GIB, avail_override=5 * GIB)
    doc = _run(disk, tmp_path)
    assert doc["state"] == "space_low"
    assert "Nothing was installed or changed" in doc["message"]
    assert "64 GB" in doc["message"] and "32 GB sticks are not supported" in doc["message"]
    assert doc["gate"]["missing_gib"] > 0
    assert not (tmp_path / "state" / F.GATE_STATE).exists()
    assert not F.require_ready(tmp_path / "state", F.boot_id())[0]


def test_gate_boundary():
    need = F.required_free_bytes(MANIFEST)
    assert F.space_gate(need, MANIFEST)["ok"]
    g = F.space_gate(need - 1, MANIFEST)
    assert not g["ok"] and g["missing_bytes"] == 1


def test_transient_failure_is_retried_then_succeeds(tmp_path):
    disk = FakeDisk(61_865_984_000, fail={"resize2fs": 1})
    doc = _run(disk, tmp_path)
    assert doc["state"] == "ok"
    assert disk.calls.count("resize2fs") == 2
    saved = json.loads((tmp_path / "state" / "grow.json").read_text())
    assert saved["retries"] == 1 and saved["state"] == "verified"


def test_persistent_failure_is_a_hard_failure_with_a_kiosk_message(tmp_path):
    disk = FakeDisk(61_865_984_000, fail={"resize2fs": 99})
    doc = _run(disk, tmp_path)
    assert doc["state"] == "failed"
    assert doc["message"] == "Storage could not be expanded; Agent Zero not installed."
    assert disk.calls.count("resize2fs") == F.MAX_RETRIES
    assert not F.require_ready(tmp_path / "state", F.boot_id())[0]
    assert "df" not in disk.calls, "no space check and no load after a failed grow"


def test_grow_resumes_at_the_persisted_step(tmp_path):
    disk = FakeDisk(61_865_984_000, fail={"resize2fs": 99})
    _run(disk, tmp_path)
    saved = json.loads((tmp_path / "state" / "grow.json").read_text())
    assert saved["step"] == "resize_fs"
    # power loss midway: the state says "running" at resize_fs, partition already grown
    saved.update(state="running", retries=0)
    (tmp_path / "state" / "grow.json").write_text(json.dumps(saved))
    disk.fail = {}
    disk.calls.clear()
    doc = _run(disk, tmp_path)
    assert doc["state"] == "ok"
    assert disk.calls.count("sgdisk") == 0 and disk.calls.count("resize2fs") == 1


def test_already_full_stick_only_verifies(tmp_path):
    disk = FakeDisk(61_865_984_000)
    _run(disk, tmp_path)
    disk.calls.clear()
    doc = _run(disk, tmp_path)
    assert doc["state"] == "ok"
    assert "resize2fs" not in disk.calls and "sgdisk" not in disk.calls


def test_never_formats_and_refuses_odd_layouts(tmp_path):
    disk = FakeDisk(61_865_984_000, fstype="")
    doc = _run(disk, tmp_path)
    assert doc["state"] == "failed"
    assert not any(c.startswith("mkfs") for c in disk.calls)
    disk2 = FakeDisk(61_865_984_000, label="OTHER")
    assert _run(disk2, tmp_path)["state"] == "failed"
    src = (LIB / "stickllm_firstboot.py").read_text(encoding="utf-8")
    assert "mkfs" not in src.replace("`mkfs`'d", "")


def test_not_the_ab_image_is_a_noop(tmp_path):
    disk = FakeDisk(61_865_984_000)
    doc = _run(disk, tmp_path, cmdline="boot=live components")
    assert doc["state"] == "na" and disk.calls == []


def test_parse_df_avail():
    assert F.parse_df_avail("      Avail\n1234567\n") == 1234567
    with pytest.raises(ValueError):
        F.parse_df_avail("nothing")
