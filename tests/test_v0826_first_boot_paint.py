"""v0.8.26 item 34: first-boot black screen. The paint marker means a real paint, Agent Zero's
bundle load waits for it at idle priority, dockerd runs at idle IO class, Chromium restarts
with --disable-gpu when its window has not painted for 20 s, and a dark local page covers a
gateway that is not up yet."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
XFCE_OPEN = ROOT / "overlay/usr/local/bin/stickllm-xfce-open"
AGENT = ROOT / "overlay/usr/local/bin/stickllm-agent"
DOCKERD = ROOT / "overlay/usr/local/bin/stickllm-dockerd"
DOCKERD_UNIT = ROOT / "overlay/etc/systemd/system/stickllm-dockerd.service"
APP_JS = ROOT / "overlay/opt/stickllm/ui/app.js"
LOADING = ROOT / "overlay/opt/stickllm/ui/loading.html"

bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")


def _fn(path: Path, name: str) -> str:
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", path.read_text(encoding="utf-8"), re.S | re.M)
    assert m, name
    return m.group(0)


def test_ui_boot_posted_only_after_a_painted_frame():
    head = APP_JS.read_text(encoding="utf-8").split('const $ = (s', 1)[0]
    post = head.index('fetch("/api/ui-boot"')
    assert head.rindex("const postUiBoot = () =>", 0, post) < post
    assert "requestAnimationFrame(() => requestAnimationFrame(postUiBoot))" in head
    assert 'addEventListener("DOMContentLoaded", afterFirstPaint' in head
    top_level = [ln for ln in head.splitlines() if ln.startswith("try {") or ln.startswith("fetch(")]
    assert top_level == [], "ui-boot must not be posted at script start"


def test_bundle_load_waits_for_desktop_at_idle_priority():
    body = _fn(AGENT, "cmd_install")
    load = body.index("ensure_dockerd agent-install")
    for step in ("ionice -c3 -p $$", "renice -n 10 -p $$", "wait_for_desktop_first"):
        assert body.index(step) < load, step
    assert body.index("refusing docker load") < body.index("wait_for_desktop_first")


def test_dockerd_runs_at_idle_io_class():
    unit = DOCKERD_UNIT.read_text(encoding="utf-8")
    for line in ("IOSchedulingClass=idle", "IOWeight=10", "Nice=10", "CPUWeight=20"):
        assert re.search(rf"^{line}$", unit, re.M), line
    bg = _fn(DOCKERD, "start_daemon_background")
    assert "prio+=(ionice -c3)" in bg and "prio+=(nice -n 10)" in bg and '"${prio[@]}" "$bin"' in bg


def _watch(tmp_path: Path, *, window: bool, url_kind: str, ready_after: float | None = None) -> str:
    ready = tmp_path / "ui-boot.ready"
    log = tmp_path / "chromium.log"
    log.write_text("")
    klog = tmp_path / "kiosk.log"
    mark = tmp_path / "kiosk-sw-gl"
    src = "\n".join([
        f'UI_BOOT_READY="{ready}"', f'CHROME_LOG_FILE="{log}"', f'KIOSK_LOG="{klog}"',
        f'SW_GL_MARK="{mark}"', f'SPLASH_PID="{tmp_path}/splash.pid"', "NO_PAINT_AFTER_WINDOW_S=20",
        "GPU_FAIL_RE=" + re.search(r"^GPU_FAIL_RE=(.*)$", XFCE_OPEN.read_text(encoding="utf-8"), re.M).group(1),
        f"desktop_window_id() {{ {'echo 0x1' if window else ':'}; }}",
        _fn(XFCE_OPEN, "sw_gl_wanted"), _fn(XFCE_OPEN, "stop_splash"),
        _fn(XFCE_OPEN, "watch_first_paint").replace("sleep 0.5", "sleep 0.02"),
        (f"( sleep {ready_after}; touch \"$UI_BOOT_READY\" ) &" if ready_after is not None else ""),
        f"sleep 30 & p=$!; watch_first_paint $p 1 {url_kind}; "
        "if [ -e \"$SW_GL_MARK\" ]; then wait $p; echo killed rc=$?; else kill $p; echo alive; fi",
    ])
    out = subprocess.run(["bash", "-c", src], capture_output=True, text=True, timeout=60).stdout.strip()
    return out + "\n" + (klog.read_text() if klog.exists() else "") + ("\nMARK" if mark.exists() else "")


@bash
def test_no_paint_after_window_restarts_with_disable_gpu(tmp_path):
    out = _watch(tmp_path, window=True, url_kind="base")
    assert "killed rc=143" in out and "MARK" in out
    assert "STICKLLM_KIOSK_SW_GL reason=no-paint-20s-after-window" in out
    assert "phase=window-mapped" in out


@bash
def test_paint_in_time_keeps_hardware_gl(tmp_path):
    out = _watch(tmp_path, window=True, url_kind="base", ready_after=0.2)
    assert "alive" in out and "MARK" not in out and "phase=ui-painted" in out


@bash
def test_loading_page_is_never_switched_to_software(tmp_path):
    out = _watch(tmp_path, window=True, url_kind="loading", ready_after=2.0)
    assert "alive" in out and "MARK" not in out


@bash
def test_no_window_no_restart(tmp_path):
    out = _watch(tmp_path, window=False, url_kind="base", ready_after=1.5)
    assert "alive" in out and "MARK" not in out


def test_no_paint_threshold_is_20s_and_counted_from_the_window():
    text = XFCE_OPEN.read_text(encoding="utf-8")
    assert 'NO_PAINT_AFTER_WINDOW_S="${STICKLLM_KIOSK_NO_PAINT_S:-20}"' in text
    body = _fn(XFCE_OPEN, "watch_first_paint")
    assert '[[ "$url_kind" == base ]] && (( win_at > 0 && i - win_at >= limit ))' in body


@bash
def test_home_url_uses_dark_loading_page_when_gateway_down(tmp_path):
    page = tmp_path / "loading.html"
    page.write_text("x")
    src = "\n".join([
        'BASE="http://127.0.0.1"', f'LOADING_PAGE="{page}"', f'KIOSK_LOG="{tmp_path}/k.log"',
        "wait_gateway_ready() { return $GW; }", _fn(XFCE_OPEN, "home_url"),
        'home_url; echo "$url_kind $url"',
    ])
    run = lambda gw: subprocess.run(["bash", "-c", src], capture_output=True, text=True,
                                    env={"GW": gw, "PATH": "/usr/bin:/bin"}).stdout.strip()
    assert run("0") == "base http://127.0.0.1/"
    assert run("1") == f"loading file://{page}#http://127.0.0.1/"


def test_home_loop_launches_home_url_and_reloads_only_the_real_page():
    home = XFCE_OPEN.read_text(encoding="utf-8").split("  home)", 1)[1].split(";;", 1)[0]
    assert '--app="$url"' in home and '--app="$BASE/"' not in home
    assert '[[ "$url_kind" == base ]] && schedule_home_reload "$pid"' in home
    assert 'watch_first_paint "$pid" "$_log_from" "$url_kind" &' in home


def test_loading_page_is_dark_and_only_follows_loopback():
    html = LOADING.read_text(encoding="utf-8")
    assert 'content="dark"' in html and "background: #0b0d10" in html
    assert r"/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?\//" in html
    assert 'mode: "no-cors"' in html and "location.replace(target)" in html


def test_splash_is_dark():
    assert "GTK_THEME=Adwaita:dark zenity --progress" in _fn(XFCE_OPEN, "start_splash")
