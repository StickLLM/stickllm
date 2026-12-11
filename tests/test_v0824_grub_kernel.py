"""v0.8.24 items 15-18: hidden self-test boot, no Safe mode, kernel parameters, boot-time ttm."""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AB = ROOT / "boot/grub-ab.cfg"
ISO = ROOT / "boot/grub.cfg"
ISOLINUX = ROOT / "boot/isolinux/live.cfg"
TTM_OPTS = ROOT / "overlay/usr/local/sbin/stickllm-ttm-opts"
TUNE = ("amdgpu.ppfeaturemask=0xfff7ffff", "transparent_hugepage=madvise")
# v0.8.25 item 29: gated off the default lines until timed on the RX 570 (tunetest).
GATED = ("iommu=pt", "amd_pstate=active")


def _code(path: Path) -> str:
    return "\n".join(ln for ln in path.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith("#"))


def _expanded_linux_lines(text: str) -> dict[str, str]:
    """Title -> linux line, with $stickllm_common / $stickllm_tune expanded."""
    var = dict(re.findall(r'^set (stickllm_\w+)="([^"]*)"', text, re.M))
    out = {}
    for m in re.finditer(r'menuentry "([^"]+)" \{(.*?)\n\}', text, re.S):
        line = next((ln.strip() for ln in m.group(2).splitlines() if ln.strip().startswith("linux ")), "")
        for k, v in var.items():
            line = line.replace("$" + k, v)
        out[m.group(1)] = line
    return out


@pytest.mark.parametrize("cfg", [AB, ISO])
def test_default_and_test_entries_have_new_params_once(cfg):
    lines = _expanded_linux_lines(cfg.read_text(encoding="utf-8"))
    for title in ("1 Server / Local", "3 Test - SSH Enabled"):
        line = lines[title]
        for p in TUNE + ("pcie_aspm=off",):
            assert line.split().count(p) == 1, (cfg.name, title, p)
        for p in GATED:
            assert p not in line.split(), (cfg.name, title, p)
        assert "mitigations=off" not in line
        assert "ttm.pages_limit" not in line and "ttm.page_pool_size" not in line  # computed at boot
    assert "mitigations=off" not in _code(cfg)


def test_isolinux_default_and_test_params():
    text = ISOLINUX.read_text(encoding="utf-8")
    for label in ("label stickllm\n", "label stickllm-test\n"):
        block = text.split(label, 1)[1].split("\nlabel ", 1)[0]
        for p in TUNE + ("pcie_aspm=off",):
            assert block.split().count(p) == 1, (label, p)
        for p in GATED:
            assert p not in block.split(), (label, p)
    assert "mitigations=off" not in _code(ISOLINUX)


@pytest.mark.parametrize("cfg", [AB, ISO, ISOLINUX])
def test_no_safe_mode(cfg):
    text = cfg.read_text(encoding="utf-8")
    assert "Safe" not in text and "amd_iommu=off" not in text


@pytest.mark.parametrize("cfg", [AB, ISO])
def test_hidden_selftest_is_a_function_not_a_menu_line(cfg):
    text = _code(cfg)
    assert "function selftest {" in text
    body = text.split("function selftest {", 1)[1].split("\n}\n", 1)[0]
    assert "stickllm.selftest" in body and "stickllm.ssh" in body and "boot" in body.split()
    assert not any("selftest" in t.lower() for t in _expanded_linux_lines(text))
    assert "hiddenentry" not in text


def test_isolinux_selftest_label_is_hidden():
    text = ISOLINUX.read_text(encoding="utf-8")
    block = text.split("label selftest\n", 1)[1]
    assert "menu hide" in block.split("\n")[0] or "\tmenu hide" in block
    assert "stickllm.selftest" in block


def test_selftest_service_and_baking():
    unit = (ROOT / "overlay/etc/systemd/system/stickllm-selftest-boot.service").read_text(encoding="utf-8")
    assert "ConditionKernelCommandLine=stickllm.selftest" in unit
    assert "Type=simple" in unit and "After=multi-user.target" not in unit
    hook = (ROOT / "live-build/hooks/normal/0100-stickllm-setup.hook.chroot").read_text(encoding="utf-8")
    assert "systemctl enable stickllm-selftest-boot.service" in hook
    build = (ROOT / "scripts/lib/docker-build-live.sh").read_text(encoding="utf-8")
    for f in ("run-selftest.py", "yamlite.py", "patch_suite.sh", "NEW-STICK-SELFTEST.yaml"):
        assert f"usr/local/share/stickllm/selftest/{f}" in build
    script = (ROOT / "overlay/usr/local/sbin/stickllm-selftest-boot").read_text(encoding="utf-8")
    assert "--local" in script and "--destructive" not in script and "systemctl reboot" in script


def test_modprobe_hook_falls_back_and_initramfs_copies_helpers():
    conf = (ROOT / "overlay/etc/modprobe.d/stickllm-ttm.conf").read_text(encoding="utf-8")
    for mod in ("ttm", "amdgpu"):
        assert re.search(rf"^install {mod} .*stickllm-ttm-modprobe {mod} .*\|\| /sbin/modprobe --ignore-install {mod}", conf, re.M)
    hook = (ROOT / "overlay/etc/initramfs-tools/hooks/stickllm-ttm").read_text(encoding="utf-8")
    assert "stickllm-ttm-opts" in hook and "stickllm-ttm-modprobe" in hook and "stickllm-ttm.conf" in hook


def _fake_root(tmp_path: Path, *, cpu: str, vendor: str, mem_gib: int, cmdline: str = "", kernel: str = "6.12.0") -> Path:
    r = tmp_path / "r"
    (r / "proc").mkdir(parents=True)
    (r / "proc/cmdline").write_text(cmdline + "\n")
    (r / "proc/cpuinfo").write_text(f"vendor_id\t: {vendor}\nmodel name\t: {cpu}\n")
    (r / "proc/meminfo").write_text(f"MemTotal:       {mem_gib * 1048576} kB\n")
    d = r / "sys/bus/pci/devices/0000:c4:00.0"
    d.mkdir(parents=True)
    (d / "class").write_text("0x030000\n")
    (d / "vendor").write_text("0x1002\n")
    bin_ = r / "bin"
    bin_.mkdir()
    (bin_ / "uname").write_text(f"#!/bin/sh\necho {kernel}\n")
    (bin_ / "uname").chmod(0o755)
    return r


def _run_opts(root: Path, mod: str) -> str:
    src = TTM_OPTS.read_text(encoding="utf-8")
    for p in ("/proc/cmdline", "/proc/cpuinfo", "/proc/meminfo", "/sys/bus/pci/devices"):
        src = src.replace(p, str(root) + p)
    src = src.replace(">/dev/kmsg", ">/dev/null")
    script = root / "opts.sh"
    script.write_text(src)
    env = dict(os.environ, PATH=f"{root / 'bin'}:{os.environ.get('PATH', '')}")
    r = subprocess.run(["sh", str(script), mod], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


posix_sh = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a POSIX sh")


@posix_sh
def test_ttm_computed_from_memtotal_on_amd_apu(tmp_path):
    root = _fake_root(tmp_path, cpu="AMD Ryzen AI Max+ 395 w/ Radeon 8060S", vendor="AuthenticAMD", mem_gib=128)
    out = _run_opts(root, "ttm")
    pages = (128 - 8) * 1048576 // 4
    assert out == f"pages_limit={pages} page_pool_size={pages}"
    assert _run_opts(root, "amdgpu") == ""  # 6.12: ttm drives the GTT size


@posix_sh
def test_ttm_leaves_at_least_4gib_on_16gib_apu_and_gttsize_on_old_kernel(tmp_path):
    root = _fake_root(tmp_path, cpu="AMD Ryzen 5 5600G with Radeon Graphics", vendor="AuthenticAMD", mem_gib=16, kernel="6.1.0-18-amd64")
    out = _run_opts(root, "ttm")
    pages = int(out.split()[0].split("=")[1])
    assert pages * 4096 <= (16 - 4) * 1024**3
    assert _run_opts(root, "amdgpu") == f"gttsize={pages // 256}"


@posix_sh
@pytest.mark.parametrize(
    "cpu,vendor,mem,cmdline",
    [
        ("AMD Ryzen 7 5800X 8-Core Processor", "AuthenticAMD", 32, ""),  # discrete Radeon only
        ("Intel(R) Core(TM) i7-12700K", "GenuineIntel", 32, ""),
        ("AMD Ryzen 5 5600G with Radeon Graphics", "AuthenticAMD", 8, ""),  # too little RAM
        ("AMD Ryzen 5 5600G with Radeon Graphics", "AuthenticAMD", 32, "quiet stickllm.nottm"),
        ("AMD Ryzen 5 5600G with Radeon Graphics", "AuthenticAMD", 32, "ttm.pages_limit=1000"),
    ],
)
def test_ttm_nothing_elsewhere(tmp_path, cpu, vendor, mem, cmdline):
    root = _fake_root(tmp_path, cpu=cpu, vendor=vendor, mem_gib=mem, cmdline=cmdline)
    assert _run_opts(root, "ttm") == ""


def test_ttm_scripts_executable_in_git():
    out = subprocess.run(
        ["git", "ls-files", "-s", "overlay/usr/local/sbin/stickllm-ttm-opts", "overlay/usr/local/sbin/stickllm-ttm-modprobe",
         "overlay/usr/local/sbin/stickllm-selftest-boot", "overlay/etc/initramfs-tools/hooks/stickllm-ttm"],
        cwd=ROOT, capture_output=True, text=True,
    ).stdout
    if not out.strip():
        pytest.skip("files not staged yet")
    for line in out.strip().splitlines():
        assert line.startswith("100755"), line
