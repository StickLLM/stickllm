"""v0.8.25 item 29: RX 570 boot regression (close-dialogs, KMS wait, software GL fallback,
first-paint mark, splash, gated kernel parameters, Agent Zero after the desktop)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KIOSK = ROOT / "overlay/usr/local/bin/stickllm-kiosk"
XFCE_OPEN = ROOT / "overlay/usr/local/bin/stickllm-xfce-open"
AGENT = ROOT / "overlay/usr/local/bin/stickllm-agent"
AGENT_UNIT = ROOT / "overlay/etc/systemd/system/stickllm-agent.service"
AB = ROOT / "boot/grub-ab.cfg"

bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")


def _fn(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.S | re.M)
    assert m, name
    return m.group(0)


def test_close_dialogs_only_on_reload_and_non_blocking():
    body = _fn(KIOSK, "restore_display_console")
    assert "stickllm-ssh-grant --close-dialogs" in body
    assert "kiosk-launched-once" in body
    line = next(ln for ln in body.splitlines() if "--close-dialogs" in ln)
    assert "timeout" in line and line.rstrip().endswith("&")
    text = KIOSK.read_text(encoding="utf-8")
    assert 'touch "$RUN/kiosk-launched-once"' in text


def test_kms_wait_runs_before_display_pick():
    text = KIOSK.read_text(encoding="utf-8")
    main = text.split('restore_display_console "pre-launch"', 1)[1]
    assert main.index("wait_kms_bound") < main.index("pick_display_drm")
    assert "udevadm settle" in _fn(KIOSK, "wait_kms_bound")


@bash
def test_pci_display_unbound_detects_amd_card_without_drm(tmp_path):
    sysfs = tmp_path / "devices"
    amd = sysfs / "0000:03:00.0"
    amd.mkdir(parents=True)
    (amd / "class").write_text("0x030000\n")
    (amd / "vendor").write_text("0x1002\n")
    nv = sysfs / "0000:01:00.0"
    nv.mkdir(parents=True)
    (nv / "class").write_text("0x030000\n")
    (nv / "vendor").write_text("0x10de\n")
    fn = _fn(KIOSK, "pci_display_unbound").replace("/sys/bus/pci/devices", str(sysfs))
    run = lambda: subprocess.run(["bash", "-c", fn + "\npci_display_unbound && echo unbound || echo bound"],
                                 capture_output=True, text=True).stdout.strip()
    assert run() == "0000:03:00.0unbound"
    (amd / "drm/card1").mkdir(parents=True)
    assert run() == "bound"  # NVIDIA is never waited on


def test_kiosk_marks_software_gl_on_weak_drm_or_xorg_gl_failure():
    body = _fn(KIOSK, "xorg_gl_check")
    assert "is_weak_drm" in body and "glamor" in body and "kmsro: driver missing" in body
    assert 'touch "$SW_GL_MARK"' in body
    assert 'xorg_gl_check "$drm"' in _fn(KIOSK, "start_xorg")
    assert 'rm -f "$RUN/kiosk-sw-gl"' in KIOSK.read_text(encoding="utf-8")


def _common_flags(tmp_path: Path, marker: bool) -> list[str]:
    mark = tmp_path / "kiosk-sw-gl"
    if marker:
        mark.write_text("")
    src = "\n".join([
        f'SW_GL_MARK="{mark}"', 'PROFILE=/tmp/p',
        _fn(XFCE_OPEN, "sw_gl_wanted"), _fn(XFCE_OPEN, "build_common"),
        'build_common; printf "%s\\n" "${common[@]}"',
    ])
    env = {k: v for k, v in os.environ.items() if k != "STICKLLM_KIOSK_SW_GL"}
    return subprocess.run(["bash", "-c", src], capture_output=True, text=True, env=env).stdout.split()


@bash
def test_chromium_switches_to_disable_gpu_when_marked(tmp_path):
    hw = _common_flags(tmp_path, marker=False)
    assert "--use-angle=gl" in hw and "--disable-gpu" not in hw
    sw = _common_flags(tmp_path, marker=True)
    assert "--disable-gpu" in sw and "--use-angle=gl" not in sw


def _watch(tmp_path: Path, ready: bool, chrome_log: str) -> str:
    ready_f = tmp_path / "ui-boot.ready"
    if ready:
        ready_f.write_text("")
    log = tmp_path / "chromium.log"
    log.write_text(chrome_log)
    klog = tmp_path / "kiosk.log"
    mark = tmp_path / "kiosk-sw-gl"
    src = "\n".join([
        f'UI_BOOT_READY="{ready_f}"', f'CHROME_LOG_FILE="{log}"', f'KIOSK_LOG="{klog}"',
        f'SW_GL_MARK="{mark}"', f'SPLASH_PID="{tmp_path}/splash.pid"',
        "GPU_FAIL_RE=" + re.search(r"^GPU_FAIL_RE=(.*)$", XFCE_OPEN.read_text(encoding="utf-8"), re.M).group(1),
        _fn(XFCE_OPEN, "sw_gl_wanted"), _fn(XFCE_OPEN, "stop_splash"),
        "NO_PAINT_AFTER_WINDOW_S=20", "desktop_window_id() { :; }",
        _fn(XFCE_OPEN, "watch_first_paint").replace("sleep 0.5", "sleep 0.01"),
        "sleep 30 & p=$!; watch_first_paint $p 1; if [ -e \"$SW_GL_MARK\" ]; then wait $p; echo killed rc=$?; else kill $p; echo alive; fi",
    ])
    out = subprocess.run(["bash", "-c", src], capture_output=True, text=True, timeout=60).stdout.strip()
    return out + "\n" + (klog.read_text() if klog.exists() else "") + ("\nMARK" if mark.exists() else "")


@bash
def test_first_paint_logged_as_kiosk_phase(tmp_path):
    out = _watch(tmp_path, ready=True, chrome_log="")
    assert "STICKLLM_KIOSK_T phase=ui-painted up=" in out and "alive" in out and "MARK" not in out


@bash
def test_gpu_errors_without_paint_restart_in_software_mode(tmp_path):
    out = _watch(tmp_path, ready=False, chrome_log="[ERROR:gpu_init] Exiting GPU process due to errors during initialization\n")
    assert "killed rc=143" in out and "MARK" in out and "chromium-gpu-errors-no-paint" in out


def test_splash_until_first_paint_and_dark_page_background():
    text = XFCE_OPEN.read_text(encoding="utf-8")
    home = text.split("  home)", 1)[1]
    assert home.index("start_splash") < home.index("home_url")
    assert "wait_gateway_ready" in _fn(XFCE_OPEN, "home_url")
    assert "stop_splash" in _fn(XFCE_OPEN, "watch_first_paint")
    html = (ROOT / "overlay/opt/stickllm/ui/index.html").read_text(encoding="utf-8")
    head = html.split("</head>", 1)[0]
    assert 'name="color-scheme" content="dark"' in head and "background:#0b0d10" in head


def _expanded(text: str, title: str) -> str:
    var = dict(re.findall(r'^set (stickllm_\w+)="([^"]*)"', text, re.M))
    m = re.search(rf'menuentry "{re.escape(title)}" \{{(.*?)\n\}}', text, re.S)
    line = next(ln.strip() for ln in m.group(1).splitlines() if ln.strip().startswith("linux "))
    for k, v in var.items():
        line = line.replace("$" + k, v)
    return line


def test_gated_params_only_in_hidden_tunetest():
    text = AB.read_text(encoding="utf-8")
    for title in ("1 Server / Local", "3 Test - SSH Enabled"):
        line = _expanded(text, title).split()
        assert "iommu=pt" not in line and "amd_pstate=active" not in line
        assert "transparent_hugepage=madvise" in line and "amdgpu.ppfeaturemask=0xfff7ffff" in line
    assert "function tunetest {" in text and 'menuentry "tunetest' not in text
    body = text.split("function tunetest {", 1)[1].split("\n}\n", 1)[0]
    assert "$1 $2 $3 ---" in body and "stickllm.ssh" in body and "boot" in body.split()


def test_agent_zero_after_desktop_with_idle_io():
    run = _fn(AGENT, "cmd_run")
    assert "ionice -c3" in run and "wait_for_desktop_first" in run
    assert run.index("wait_for_desktop_first") < run.index("cmd_run_container")
    wait = _fn(AGENT, "wait_for_desktop_first")
    assert "/run/stickllm/ui-boot.ready" in wait and "stickllm.chat" in wait
    unit = AGENT_UNIT.read_text(encoding="utf-8")
    assert "IOSchedulingClass=idle" in unit
