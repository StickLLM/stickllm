"""Experimental tab: classify GPUs, gate offers, plan downloads, unlock preflight."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOD = ROOT / "overlay" / "usr" / "local" / "lib" / "stickllm_experimental.py"


def _load():
    spec = importlib.util.spec_from_file_location("stickllm_experimental", MOD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_classify_cmp_8gb_10gb_and_3090():
    m = _load()
    cmp = m.classify_nvidia_card("10de:20c2", memory_total_mib=8192, bus="0000:81:00.0")
    assert cmp["kind"] == "cmp_170hx"
    assert cmp["unlock_path"] == "cmpunlocker"
    assert cmp["unlock_in_scope"] is True
    assert cmp["likely_unlocked"] is False
    cmp10 = m.classify_nvidia_card("10de:2082", memory_total_mib=10240, bus="0000:82:00.0")
    assert cmp10["kind"] == "cmp_170hx"
    assert cmp10["pci_id"] == "10de:2082"
    assert cmp10["unlock_in_scope"] is True
    rtx = m.classify_nvidia_card("10de:2204", memory_total_mib=24576, bus="0000:21:00.0")
    assert rtx["kind"] == "rtx_3090"
    assert rtx["unlock_path"] == "gpu_unlock"


def test_skip_cmp_32gb_subsystem_and_3090_ti():
    m = _load()
    bad = m.classify_nvidia_card("10de:20c2", subsystem_id="10de:1586")
    assert bad["unlock_in_scope"] is False
    assert "1586" in bad["skip_reason"]
    ti = m.classify_nvidia_card("10de:2203")
    assert ti["unlock_in_scope"] is False


def test_offers_3090_ninfer_needs_debian_13():
    m = _load()
    cards = [m.classify_nvidia_card("10de:2204", bus="0000:21:00.0")]
    blocked = m.engine_offers(cards, debian_major_version=12, platform="linux")
    ninfer = [o for o in blocked if o["engine"] == "ninfer-all"]
    assert ninfer and ninfer[0]["blocked"]
    ok = m.engine_offers(cards, debian_major_version=13, platform="linux")
    ninfer13 = [o for o in ok if o["engine"] == "ninfer-all"]
    assert ninfer13 and not ninfer13[0]["blocked"]
    strata = [o for o in ok if o["engine"] == "strata"]
    assert strata and not strata[0]["blocked"]


def test_offers_windows_builds_catalogued():
    m = _load()
    cards = [m.classify_nvidia_card("10de:2204", bus="0000:21:00.0")]
    win = m.engine_offers(cards, debian_major_version=13, platform="windows")
    assert any(o["engine"] == "strata" and not o["blocked"] for o in win)
    assert any(o["engine"] == "ninfer-all" and not o["blocked"] for o in win)


def test_locked_cmp_blocks_engines():
    m = _load()
    cards = [m.classify_nvidia_card("10de:20c2", memory_total_mib=8192)]
    offers = m.engine_offers(cards, debian_major_version=13)
    assert offers
    assert all(o["blocked"] for o in offers)


def test_unlocked_cmp_offers_engines():
    m = _load()
    cards = [m.classify_nvidia_card("10de:20c2", memory_total_mib=65536)]
    assert cards[0]["likely_unlocked"] is True
    offers = m.engine_offers(cards, debian_major_version=13)
    assert any(o["engine"] == "strata" and not o["blocked"] for o in offers)


def test_report_line_and_driver_gate():
    m = _load()
    c = m.classify_nvidia_card("10de:20c2", bus="0000:81:00.0")
    line = m.unlock_report_line(c, "skipped", "off by default; not confirmed")
    assert "CMP 170HX" in line and "skipped" in line
    ok, _ = m.cmp_driver_ok("615.71.09")
    assert ok is True
    bad, reason = m.cmp_driver_ok("615.78.08")
    assert bad is False and "615.78.08" in reason


def test_unlock_preflight_cmp_needs_open_and_allowlist():
    m = _load()
    c = m.classify_nvidia_card("10de:20c2", bus="0000:81:00.0")
    gate = m.unlock_preflight(c, driver_version="615.71.09", secure_boot=False, nvidia_open=False)
    assert gate["ok"] is False and "nvidia-open" in gate["reason"]
    gate2 = m.unlock_preflight(c, driver_version="615.71.09", secure_boot=False, nvidia_open=True)
    assert gate2["ok"] is True
    gate3 = m.unlock_preflight(c, driver_version="615.78.08", secure_boot=False, nvidia_open=True)
    assert gate3["ok"] is False
    gate4 = m.unlock_preflight(c, driver_version="615.71.09", secure_boot=True, nvidia_open=True)
    assert gate4["ok"] is False and "Secure Boot" in gate4["reason"]


def test_unlock_preflight_3090():
    m = _load()
    c = m.classify_nvidia_card("10de:2204", bus="0000:21:00.0")
    gate = m.unlock_preflight(c, secure_boot=False)
    assert gate["ok"] is True
    assert "gpu_unlock" in (gate.get("path") or "")


def test_snapshot_per_card_intent_no_master_toggle():
    m = _load()
    rows = [{"vendor": "nvidia", "pci_id": "10de:2204", "bus": "0000:21:00.0", "memory_total_mib": 24576, "name": "RTX 3090"}]
    snap = m.experimental_snapshot(rows, os_release='VERSION_ID="13"\n', card_unlock_intent={})
    assert snap["ninfer_linux_ok"] is True
    assert snap["auto_install"] is False
    assert "master_unlocks_enabled" not in snap
    assert snap["wired"]["download"] is True
    assert snap["wired"]["set_default"] is True
    assert snap["wired"]["use"] is True
    assert snap["active_engine"] == "llama.cpp"
    assert any("off by default" in r for r in snap["reports"])
    on = m.experimental_snapshot(
        rows,
        os_release='VERSION_ID="13"\n',
        card_unlock_intent={"0000:21:00.0": True},
    )
    assert any("intent on" in r for r in on["reports"])
    assert "3 November" not in snap["nov3_context"]
    assert "Continue" in snap["nov3_context"]
    assert "Debian 13" not in snap["nov3_context"]


def test_strata_cuda_for_driver():
    m = _load()
    assert m.strata_cuda_for_driver("550.163.01") == "cuda12"
    assert m.strata_cuda_for_driver("580.65.00") == "cuda13"
    assert m.strata_cuda_for_driver("580.64.00") == "cuda12"
    assert m.strata_cuda_for_driver("") == "cuda12"


def test_ensure_ninfer_extracted(tmp_path):
    m = _load()
    dest = tmp_path / "ninfer-all" / "tag1"
    dest.mkdir(parents=True)
    import io
    import tarfile

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo(name="ninfer-serve")
        payload = b"#!/bin/sh\n"
        info.size = len(payload)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(payload))
        info2 = tarfile.TarInfo(name="run.sh")
        payload2 = b"#!/bin/sh\n"
        info2.size = len(payload2)
        info2.mode = 0o755
        tf.addfile(info2, io.BytesIO(payload2))
    raw = buf.getvalue()
    part1 = dest / "ninfer-linux-x64-cuda12.9-sm70.tar.gz.001"
    part2 = dest / "ninfer-linux-x64-cuda12.9-sm70.tar.gz.002"
    mid = max(1, len(raw) // 2)
    part1.write_bytes(raw[:mid])
    part2.write_bytes(raw[mid:])
    ready = m.ensure_ninfer_extracted(dest)
    assert ready.get("ok") is True, ready
    root = Path(ready["root"])
    assert (root / "ninfer-serve").is_file()
    assert (root / ".ok").is_file()
    again = m.ensure_ninfer_extracted(dest)
    assert again.get("already") is True


def test_scan_installed_engines_from_marker(tmp_path):
    m = _load()
    dest = tmp_path / "ninfer-all" / "2026-11-22.1"
    dest.mkdir(parents=True)
    part = dest / "ninfer-linux-x64-cuda12.9-sm70.tar.gz.001"
    part.write_bytes(b"x" * (2 * 1024 * 1024))
    marker = {
        "ok": True,
        "state": "done",
        "engine": "ninfer-all",
        "tag": "2026-11-22.1",
        "dest": dest.as_posix(),
        "bytes_done": 2 * 1024 * 1024,
    }
    (dest / "stickllm-download.json").write_text(json.dumps(marker) + "\n", encoding="utf-8")
    found = m.scan_installed_engines(tmp_path)
    assert "ninfer-all" in found
    assert found["ninfer-all"]["installed"] is True
    assert found["ninfer-all"]["tag"] == "2026-11-22.1"
    rows = [{"vendor": "nvidia", "pci_id": "10de:2204", "bus": "0000:21:00.0", "memory_total_mib": 24576}]
    snap = m.experimental_snapshot(rows, os_release='VERSION_ID="13"\n', engines_root=tmp_path)
    ninfer = [o for o in snap["offers"] if o["engine"] == "ninfer-all"][0]
    assert ninfer["installed"] is True
    assert "Installed" in ninfer["note"]
    assert snap["engines"]["ninfer-all"]["dest"]


def test_name_fallback_3090():
    m = _load()
    cards = m.classify_inventory(
        [{"vendor": "nvidia", "name": "NVIDIA GeForce RTX 3090", "bus": "0000:10:00.0", "memory_total_mib": 24576}]
    )
    assert cards and cards[0]["kind"] == "rtx_3090" and cards[0]["unlock_in_scope"] is True


def test_plan_strata_and_ninfer_from_fixture():
    m = _load()
    strata_release = {
        "tag_name": "v0.2.18",
        "html_url": "https://github.com/Niko1221/Strata/releases/tag/v0.2.18",
        "assets": [
            {
                "name": "Strata-0.2.18-linux-x86_64.AppImage",
                "browser_download_url": "https://example.test/AppImage",
                "size": 100,
            },
            {
                "name": "strata-engine-0.1.64-linux-x86_64-cuda-cuda13.tar.gz",
                "browser_download_url": "https://example.test/engine",
                "size": 200,
            },
            {
                "name": "Strata-0.2.18-windows-x64-setup.exe",
                "browser_download_url": "https://example.test/setup.exe",
                "size": 50,
            },
            {
                "name": "strata-engine-0.1.64-windows-x86_64-cuda-cuda13.tar.gz",
                "browser_download_url": "https://example.test/win-engine",
                "size": 60,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.test/SHA256SUMS.txt",
                "size": 10,
            },
        ],
    }
    linux = m.plan_engine_download("strata", strata_release, platform="linux", cuda="cuda13")
    assert not linux["blocked"]
    names = [a["name"] for a in linux["assets"]]
    assert any(n.endswith(".AppImage") for n in names)
    assert any("cuda13" in n and "linux" in n for n in names)
    assert any("SHA256" in n for n in names)
    win = m.plan_engine_download("strata", strata_release, platform="windows", cuda="cuda13")
    assert not win["blocked"]
    assert any("setup.exe" in a["name"] for a in win["assets"])

    ninfer_release = {
        "tag_name": "2026-11-21.4",
        "html_url": "https://github.com/iamwavecut/ninfer-all/releases/tag/2026-11-21.4",
        "assets": [
            {
                "name": "ninfer-linux-x64-cuda12.9-sm70-75-80-86-89-bd8195f42e87.tar.gz.001",
                "browser_download_url": "https://example.test/n1",
                "size": 10,
            },
            {
                "name": "ninfer-linux-x64-cuda12.9-sm70-75-80-86-89-bd8195f42e87.tar.gz.002",
                "browser_download_url": "https://example.test/n2",
                "size": 10,
            },
            {
                "name": "SHA256SUMS-ninfer-linux-x64-cuda12.9-sm70-75-80-86-89-bd8195f42e87.txt",
                "browser_download_url": "https://example.test/nsha",
                "size": 5,
            },
            {
                "name": "ninfer-windows-x64-cuda12.9-sm70-75-80-86-89-bd8195f42e87.7z.001",
                "browser_download_url": "https://example.test/w1",
                "size": 10,
            },
            {
                "name": "SHA256SUMS-ninfer-windows-x64-cuda12.9-sm70-75-80-86-89-bd8195f42e87.txt",
                "browser_download_url": "https://example.test/wsha",
                "size": 5,
            },
        ],
    }
    blocked = m.plan_engine_download(
        "ninfer-all", ninfer_release, platform="linux", cuda="cuda12.9", debian_major_version=12
    )
    assert blocked["blocked"]
    ok = m.plan_engine_download(
        "ninfer-all", ninfer_release, platform="linux", cuda="cuda12.9", debian_major_version=13
    )
    assert not ok["blocked"]
    assert len([a for a in ok["assets"] if a.get("role") == "payload"]) == 2
    win_n = m.plan_engine_download(
        "ninfer-all", ninfer_release, platform="windows", cuda="cuda12.9", debian_major_version=13
    )
    assert not win_n["blocked"]
    assert any(".7z." in a["name"] for a in win_n["assets"])


def test_parse_sha256sums():
    m = _load()
    text = "aabbccddeeff00112233445566778899aabbccddeeff00112233445566778899  foo.bin\n"
    got = m.parse_sha256sums(text)
    assert got["foo.bin"] == "aabbccddeeff00112233445566778899aabbccddeeff00112233445566778899"


def test_github_archive_urls_and_family_stem():
    m = _load()
    urls = m.github_archive_urls("https://github.com/Zagitta/gpu-unlock.git")
    assert urls[0].endswith("/main.tar.gz")
    assert urls[1].endswith("/master.tar.gz")
    assert m.archive_family_stem("ninfer-linux-x64-cuda12.9-sm70.tar.gz.001").endswith("sm70")
    assert "tar.gz" not in m.archive_family_stem("pkg.tar.gz.002")


def test_ninfer_sha_matches_payload_family_not_dual_pack():
    m = _load()
    release = {
        "tag_name": "2026-11-22.1",
        "assets": [
            {
                "name": "ninfer-linux-x64-cuda12.9-sm70-75-80-86-89-c14e46605b97.tar.gz.001",
                "browser_download_url": "https://example.test/1",
                "size": 10,
            },
            {
                "name": "ninfer-linux-x64-cuda12.9-sm70-75-80-86-89-c14e46605b97.tar.gz.002",
                "browser_download_url": "https://example.test/2",
                "size": 10,
            },
            {
                "name": "SHA256SUMS-ninfer-linux-x64-cuda12.9-13.4-c14e46605b97.txt",
                "browser_download_url": "https://example.test/dual-sha",
                "size": 5,
            },
            {
                "name": "SHA256SUMS-ninfer-linux-x64-cuda12.9-sm70-75-80-86-89-c14e46605b97.txt",
                "browser_download_url": "https://example.test/sm-sha",
                "size": 5,
            },
        ],
    }
    plan = m.plan_engine_download(
        "ninfer-all", release, platform="linux", cuda="cuda12.9", debian_major_version=13
    )
    assert not plan["blocked"]
    sha = [a for a in plan["assets"] if a.get("role") == "checksums"]
    assert sha and "sm70" in sha[0]["name"]
    assert "12.9-13.4" not in sha[0]["name"]


def test_ninfer_catalog_rows_and_artifact_lookup(tmp_path):
    m = _load()
    art = tmp_path / "qwen3_8_27b.ninfer"
    art.write_bytes(b"x" * 64)
    rows = m.ninfer_catalog_rows(tmp_path, active_key="qwen38-27b", serving=False)
    ids = {r["id"] for r in rows}
    assert "qwen38-27b" in ids
    hit = next(r for r in rows if r["id"] == "qwen38-27b")
    assert hit["installed"] is True
    assert hit["active"] is True
    assert hit["running"] is False  # selected but :8080 not healthy yet
    assert hit["path"].endswith("qwen3_8_27b.ninfer")
    assert m.find_ninfer_artifact("qwen38-27b", tmp_path) == art
    hot = m.ninfer_catalog_rows(tmp_path, active_key="qwen38-27b", serving=True)
    assert next(r for r in hot if r["id"] == "qwen38-27b")["running"] is True


def test_install_strata_engine_into_components(tmp_path, monkeypatch):
    """CUDA pack under extracted/ must land in components/engine with pin (ISS-092)."""
    m = _load()
    dest = tmp_path / "strata" / "v0"
    extracted = dest / "extracted"
    pack = extracted / "strata-engine-experimental-noavx2-linux-x86_64-cuda12"
    pack.mkdir(parents=True)
    exe = pack / "strata"
    exe.write_bytes(b"\x7fELFfake")
    exe.chmod(0o755)
    (pack / "BUILD.json").write_text(
        '{"version":"0.1.70","backend":"cuda","archs":["sm_86"],"commit":"abc"}\n',
        encoding="utf-8",
    )
    (pack / "libcudart.so.12").write_bytes(b"lib")
    (extracted / "squashfs-root").mkdir()
    (extracted / ".ok").write_text("ok\n", encoding="utf-8")

    components = tmp_path / "components"
    out = m.install_strata_engine_into_components(dest, components_dir=components)
    assert out["ok"] is True
    assert out["folder"] == "0.1.70-linux-x86_64-cuda-local"
    final = Path(out["path"])
    assert (final / "strata").is_file()
    assert (final / "engine-component.json").is_file()
    manifest = json.loads((final / "engine-component.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "strata-engine"
    assert manifest["local"] is True
    assert any(f["path"] == "strata" for f in manifest["files"])
    state = json.loads((components / ".updates" / "state.json").read_text(encoding="utf-8"))
    assert state["engine"]["pinned"] == out["folder"]

    # ensure_strata_extracted (already extracted) still installs components.
    again = components / "again"
    monkeypatch.setenv("STRATA_COMPONENTS_DIR", str(again))
    ready = m.ensure_strata_extracted(dest)
    assert ready["ok"] is True
    assert ready["already"] is True
    assert ready["components"]["ok"] is True
    assert Path(ready["components"]["path"]).is_relative_to(again)


def test_discover_strata_openai_and_auth_inject(tmp_path):
    """Ready + native-instance → :18500 upstream; A0 dummy key rewritten (ISS-092)."""
    m = _load()
    runtime = tmp_path / "runtime"
    instances = tmp_path / "instances"
    runtime.mkdir()
    instances.mkdir()
    (runtime / "app-1.ready.json").write_text(
        json.dumps(
            {
                "api_state": "ready",
                "model_state": "ready",
                "api_url": "http://127.0.0.1:18500",
                "bound_host": "127.0.0.1",
                "bound_port": 18500,
                "model_id": "ornith-1.5-35b-a3b-q4_k_m",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (instances / "native.json").write_text(
        json.dumps(
            {
                "host": "127.0.0.1",
                "port": 18500,
                "model_name": "ornith-1.5-35b-a3b-q4_k_m",
                "api_key": "secret-strata-key",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    hit = m.discover_strata_openai(instances_dir=instances, runtime_dir=runtime)
    assert hit is not None
    assert hit["port"] == 18500
    assert hit["model"] == "ornith-1.5-35b-a3b-q4_k_m"
    assert hit["api_key"] == "secret-strata-key"
    req = (
        b"GET /v1/models HTTP/1.1\r\nHost: 127.0.0.1:8080\r\n"
        b"Authorization: Bearer dummy\r\n\r\n"
    )
    out = m.inject_strata_auth_headers(req, hit["api_key"])
    assert b"Authorization: Bearer secret-strata-key" in out
    assert b"Bearer dummy" not in out


def test_write_active_engine_gates_strata_openai_bridge(tmp_path, monkeypatch):
    m = _load()
    path = tmp_path / "active-engine.json"
    monkeypatch.setattr(m, "ACTIVE_ENGINE_PATH", path)
    m.write_active_engine({"engine": "strata", "tag": "t", "dest": "/x", "root": "/x/e"})
    assert (tmp_path / "exp-engine.enabled").read_text(encoding="utf-8").strip() == "strata"
    assert (tmp_path / "strata-openai.enabled").is_file()
    m.write_active_engine({"engine": "ninfer-all", "tag": "t", "dest": "/x", "root": "/x/e"})
    assert not (tmp_path / "strata-openai.enabled").exists()
    assert (tmp_path / "exp-engine.enabled").read_text(encoding="utf-8").strip() == "ninfer-all"


def test_active_engine_env_id_does_not_override_json_path(tmp_path, monkeypatch):
    """systemd EnvironmentFile sets STICKLLM_ACTIVE_ENGINE=ninfer-all (engine id).

    That must not be treated as the path to active-engine.json (ISS / lab: serve
    then always fell back to llama.cpp and exited).
    """
    import importlib.util

    json_path = tmp_path / "active-engine.json"
    json_path.write_text(
        json.dumps(
            {
                "engine": "ninfer-all",
                "tag": "t",
                "dest": "/x",
                "root": "/x/extracted",
                "model_dir": "/m",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("STICKLLM_ACTIVE_ENGINE", "ninfer-all")
    monkeypatch.setenv("STICKLLM_ACTIVE_ENGINE_FILE", str(json_path))
    spec = importlib.util.spec_from_file_location("stickllm_experimental_env", MOD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    doc = mod.read_active_engine()
    assert doc["engine"] == "ninfer-all"
    # Without FILE override, STICKLLM_ACTIVE_ENGINE must still not become the path.
    monkeypatch.delenv("STICKLLM_ACTIVE_ENGINE_FILE", raising=False)
    monkeypatch.setenv("STICKLLM_ACTIVE_ENGINE", "ninfer-all")
    spec2 = importlib.util.spec_from_file_location("stickllm_experimental_env2", MOD)
    mod2 = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(mod2)
    assert Path(mod2.ACTIVE_ENGINE_PATH).as_posix() == "/var/lib/stickllm/experimental/active-engine.json"


def test_read_active_engine_preserves_model_path_and_max_context(tmp_path, monkeypatch):
    """ISS-092: read_active_engine keeps model_path and max_context written by control."""
    m = _load()
    path = tmp_path / "active-engine.json"
    monkeypatch.setattr(m, "ACTIVE_ENGINE_PATH", path)
    m.write_active_engine(
        {
            "engine": "strata",
            "tag": "v0.2.23",
            "dest": "/x",
            "root": "/x/e",
            "model_key": "inkling-2-mini-sq-10",
            "model_path": "/mnt/data/models/strata/inkling/config.json",
            "max_context": 65536,
        }
    )
    doc = m.read_active_engine()
    assert doc["engine"] == "strata"
    assert doc["model_key"] == "inkling-2-mini-sq-10"
    assert doc["model_path"] == "/mnt/data/models/strata/inkling/config.json"
    assert doc["max_context"] == 65536


def test_discover_strata_openai_candidates_newest_first(tmp_path):
    """Multiple ready files return newest-first so stale dead ports don't shadow live ones."""
    import os
    import time

    m = _load()
    runtime = tmp_path / "runtime"
    instances = tmp_path / "instances"
    runtime.mkdir()
    instances.mkdir()
    old_f = runtime / "old.ready.json"
    new_f = runtime / "new.ready.json"
    old_f.write_text(
        json.dumps({"api_state": "ready", "bound_host": "127.0.0.1", "bound_port": 18500, "model_id": "old"}),
        encoding="utf-8",
    )
    new_f.write_text(
        json.dumps({"api_state": "ready", "bound_host": "127.0.0.1", "bound_port": 18501, "model_id": "new"}),
        encoding="utf-8",
    )
    now = time.time()
    os.utime(old_f, (now - 100, now - 100))
    os.utime(new_f, (now, now))
    cands = m.discover_strata_openai_candidates(instances_dir=instances, runtime_dir=runtime)
    assert [c["port"] for c in cands] == [18501, 18500]


def test_strata_catalog_download_and_runtime_status():
    """ISS-092: Strata native JSON maps cleanly into StickLLM Models rows, progress, and health."""
    m = _load()
    native = {
        "available": True,
        "downloadDirectory": "/mnt/host/models/strata",
        "catalog": {
            "families": [
                {
                    "family": "inkling-2-mini",
                    "title": "Inkling-2-Mini",
                    "sizes": [
                        {
                            "id": "inkling-2-mini-sq-10",
                            "model": "SQ-10",
                            "download_gb": 11.7,
                            "on_this_pc": "Fastest — 100% GPU",
                            "installed": True,
                            "imagesCapable": True,
                            "about": "Fast 100% GPU",
                        },
                        {
                            "id": "inkling-2-mini-sq-15",
                            "model": "SQ-15",
                            "download_gb": 15.5,
                            "on_this_pc": "Fastest — 100% GPU",
                            "installed": False,
                            "imagesCapable": True,
                        },
                    ],
                }
            ]
        },
        "installed": {
            "models": [
                {
                    "model": "inkling-2-mini-sq-10",
                    "configPath": "/mnt/host/models/strata/inkling/config.json",
                    "ready": True,
                    "diskGb": 11.7,
                    "display_name": "Inkling-2-Mini (SQ-10)",
                }
            ]
        },
        "instances": [
            {
                "id": "inst-1",
                "model": "inkling-2-mini-sq-10",
                "label": "Inkling-2-Mini (SQ-10)",
                "status": "ready",
                "port": 18500,
            }
        ],
        "jobs": [
            {
                "id": "job-42",
                "kind": "install",
                "state": "running",
                "family": "inkling-2-mini",
                "model": "SQ-15",
                "progress": {"percent": 42, "bytesDone": 6_500_000_000, "bytesTotal": 15_500_000_000},
                "summary": "Downloading weights",
            }
        ],
    }
    rows = m.strata_catalog_rows(native, active_key="inkling-2-mini-sq-10", serving=True)
    assert len(rows) == 2
    r0 = next(r for r in rows if r["id"] == "inkling-2-mini-sq-10")
    r1 = next(r for r in rows if r["id"] == "inkling-2-mini-sq-15")
    assert r0["installed"] is True and r0["running"] is True and r0["vision"] is True
    assert r0["format"] == "strata" and r0["engine"] == "strata"
    assert r1["installed"] is False and r1["downloading"] is True

    dl = m.strata_download_progress(native)
    assert dl["state"] == "downloading"
    assert dl["id"] == "inkling-2-mini-sq-15"
    assert dl["percent"] == 42.0
    assert dl["engine"] == "strata"

    st = m.strata_runtime_status(native)
    assert st["state"] == "ready"
    assert st["model"] == "inkling-2-mini-sq-10"
    assert st["port"] == 18500

    # Idle host with no instances → no_model (never false "loading").
    idle = m.strata_runtime_status({"available": True, "instances": [], "jobs": []})
    assert idle["state"] == "no_model"
    assert m.strata_runtime_status(None)["state"] == "host_starting"


def test_inkling_shape_engine_is_absent_until_a_pack_exists(tmp_path):
    m = _load()
    assert m.strata_shape_for_family("inkling-2-mini") == "inkling2"
    assert m.strata_shape_for_family("ornith") == ""
    assert m.strata_shape_engine_installed("inkling2", tmp_path) is False
    pack = tmp_path / "shapes" / "inkling2" / "engine" / "0.1.70"
    pack.mkdir(parents=True)
    assert m.strata_shape_engine_installed("inkling2", tmp_path) is True


def test_dismissed_failed_strata_download_stays_hidden():
    m = _load()
    failed = {
        "state": "failed",
        "id": "inkling-2-mini-sq-20",
        "job_id": "c7f6593c-8fb8-4a7b-b596-ec3f43126a42",
    }
    assert m.strata_failed_download_hidden(failed, []) is False
    assert m.strata_failed_download_hidden(failed, [failed["job_id"]]) is True
    assert m.strata_failed_download_hidden(
        {"state": "downloading", "id": "inkling-2-mini-sq-20", "job_id": failed["job_id"]},
        [failed["job_id"]],
    ) is False


def _make_tar_gz(path: Path, entries: dict[str, bytes]) -> None:
    import io
    import tarfile

    with tarfile.open(path, "w:gz") as tf:
        for name, data in entries.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = 0o755 if name.rsplit("/", 1)[-1].startswith("strata") else 0o644
            tf.addfile(info, io.BytesIO(data))


def test_strata_v0224_asset_selection_skips_sig_files():
    """Real v0.2.24 release includes .sig companions that must not be picked as payloads."""
    m = _load()
    release = {
        "tag_name": "v0.2.24",
        "html_url": "https://github.com/Niko1221/Strata/releases/tag/v0.2.24",
        "assets": [
            {"name": "SHA256SUMS.txt", "browser_download_url": "https://example.test/SHA256SUMS.txt", "size": 5241},
            {"name": "Strata-0.2.24-linux-x86_64.AppImage.sig", "browser_download_url": "https://example.test/app.sig", "size": 428},
            {"name": "Strata-0.2.24-linux-x86_64.AppImage", "browser_download_url": "https://example.test/app", "size": 289245688},
            {"name": "strata-engine-0.1.72-linux-x86_64-cuda-cuda12.tar.gz.sig", "browser_download_url": "https://example.test/c12.sig", "size": 428},
            {"name": "strata-engine-0.1.72-linux-x86_64-cuda-cuda12.tar.gz", "browser_download_url": "https://example.test/c12", "size": 822122546},
            {"name": "strata-engine-0.1.72-linux-x86_64-cuda-cuda13.tar.gz", "browser_download_url": "https://example.test/c13", "size": 611878955},
            {"name": "strata-inkling-0.1.72-linux-x86_64-cuda-cuda12.tar.gz", "browser_download_url": "https://example.test/ink12", "size": 663491122},
        ],
    }
    plan = m.plan_engine_download("strata", release, platform="linux", driver_version="550.163.01")
    assert not plan["blocked"]
    assert plan["cuda"] == "cuda12"
    names = [a["name"] for a in plan["assets"]]
    assert "Strata-0.2.24-linux-x86_64.AppImage" in names
    assert "strata-engine-0.1.72-linux-x86_64-cuda-cuda12.tar.gz" in names
    assert "SHA256SUMS.txt" in names
    assert not any(n.endswith(".sig") for n in names)


def test_strata_flat_v0224_tarball_extract_and_set_default(tmp_path, monkeypatch):
    """Real v0.2.24 flat strata-engine tarball (no top-level dir) extracts and installs cleanly."""
    import subprocess

    m = _load()
    dest = tmp_path / "engines" / "strata" / "v0.2.24"
    dest.mkdir(parents=True)
    app = dest / "Strata-0.2.24-linux-x86_64.AppImage"
    app.write_bytes(b"#!/bin/sh\n")

    upstream_manifest = {
        "schema_version": 2,
        "id": "strata-engine",
        "name": "strata-engine",
        "version": "0.1.72",
        "platform": "linux-x86_64",
        "backend": "cuda",
        "archs": ["sm_60", "sm_61", "sm_70", "sm_75", "sm_80", "sm_86", "sm_120", "sm_89", "compute_89"],
        "min_driver": {"nvidia": "575.51"},
        "build_id": "de049c2208cb+cuda12.9",
        "entrypoint": "strata",
        "files": [
            {"path": "strata", "sha256": "0" * 64, "bytes": 8},
            {"path": "BUILD.json", "sha256": "0" * 64, "bytes": 10},
            {"path": "SYSTEM-LIBS.txt", "sha256": "0" * 64, "bytes": 4},
            {"path": "libcublas.so.12", "sha256": "0" * 64, "bytes": 4},
            {"path": "libcublasLt.so.12", "sha256": "0" * 64, "bytes": 4},
            {"path": "libcudart.so.12", "sha256": "0" * 64, "bytes": 4},
            {"path": "strata-vision", "sha256": "0" * 64, "bytes": 8},
            {"path": "strata-split-2-sm86", "sha256": "0" * 64, "bytes": 8},
        ],
        "signature": {"alg": "ed25519", "key_id": "5d1bc23abbeffd0d", "value": "sig=="},
        "variant": "cuda12",
    }
    build_json = {
        "version": "0.1.72",
        "source": "tools/packaging/build_cuda_linux.sh",
        "archs": "60;61;70;75;80;86;120;89",
        "cuda": "12.9",
        "portable": True,
        "vision_archs": "60;61;70;75;80;86;120;89",
    }
    tar_path = dest / "strata-engine-0.1.72-linux-x86_64-cuda-cuda12.tar.gz"
    _make_tar_gz(
        tar_path,
        {
            "BUILD.json": (json.dumps(build_json) + "\n").encode("utf-8"),
            "engine-component.json": (json.dumps(upstream_manifest) + "\n").encode("utf-8"),
            "SYSTEM-LIBS.txt": b"libc\n",
            "libcublas.so.12": b"cubl",
            "libcublasLt.so.12": b"cblt",
            "libcudart.so.12": b"cdrt",
            "strata": b"\x7fELFmain",
            "strata-vision": b"\x7fELFvisn",
            "strata-split-2-sm86": b"\x7fELFsplt",
        },
    )

    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if isinstance(cmd, list) and len(cmd) >= 2 and cmd[1] == "--appimage-extract":
            cwd = Path(kwargs.get("cwd") or ".")
            sq = cwd / "squashfs-root"
            (sq / "usr" / "bin").mkdir(parents=True, exist_ok=True)
            (sq / "AppRun").write_text("#!/bin/sh\n", encoding="utf-8")
            (sq / "usr" / "bin" / "strata").write_bytes(b"not-the-engine")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return real_run(cmd, *args, **kwargs)

    components = tmp_path / "components"
    monkeypatch.setenv("STRATA_COMPONENTS_DIR", str(components))
    monkeypatch.setattr(m.subprocess, "run", fake_run)

    # 1. Fresh Set default path (extract AppImage + flat tarball + install into components).
    ready = m.ensure_engine_ready("strata", dest)
    assert ready["ok"] is True, ready
    assert ready["already"] is False
    comp_info = ready["components"]
    assert comp_info["ok"] is True
    assert comp_info["folder"] == "0.1.72-linux-x86_64-cuda-local"
    final = Path(comp_info["path"])
    assert (final / "strata").is_file()
    assert (final / "strata-vision").is_file()
    assert (final / "strata-split-2-sm86").is_file()
    assert (final / "libcublas.so.12").is_file()
    assert (final / "libcublasLt.so.12").is_file()
    assert (final / "libcudart.so.12").is_file()
    assert (final / "BUILD.json").is_file()
    assert (final / "SYSTEM-LIBS.txt").is_file()
    assert not (final / ".ok").exists()
    assert not (final / "squashfs-root").exists()

    manifest = json.loads((final / "engine-component.json").read_text(encoding="utf-8"))
    assert manifest["local"] is True
    assert manifest["signature"] is None
    assert manifest["min_driver"] == {}
    assert manifest["variant"] == "cuda12"
    assert "sm_86" in manifest["archs"]
    paths = {f["path"] for f in manifest["files"]}
    assert {"strata", "strata-vision", "strata-split-2-sm86", "libcublas.so.12", "BUILD.json"} <= paths
    assert "engine-component.json" not in paths

    state = json.loads((components / ".updates" / "state.json").read_text(encoding="utf-8"))
    assert state["engine"]["pinned"] == "0.1.72-linux-x86_64-cuda-local"
    assert state["engine"]["active"] == "0.1.72-linux-x86_64-cuda-local"

    # 2. Idempotent re-Set-default when already extracted (e.g. retrying after hotfix).
    comp2 = tmp_path / "components-retry"
    monkeypatch.setenv("STRATA_COMPONENTS_DIR", str(comp2))
    again = m.ensure_engine_ready("strata", dest)
    assert again["ok"] is True, again
    assert again["already"] is True
    assert Path(again["components"]["path"]).is_relative_to(comp2)
    assert (Path(again["components"]["path"]) / "strata-vision").is_file()


def test_find_strata_engine_pack_supports_flat_and_nested_layouts(tmp_path):
    """Strata v0.2.24+/engine 0.1.72 unpacks flat; older packs nest under strata-engine-*/."""
    m = _load()

    flat = tmp_path / "flat"
    (flat / "extracted" / "squashfs-root").mkdir(parents=True)
    (flat / "extracted" / "squashfs-root" / "strata").write_bytes(b"wrong")
    (flat / "extracted" / "strata").write_bytes(b"\x7fELF")
    assert m.find_strata_engine_pack(flat) == flat / "extracted"
    assert m.find_strata_engine_pack(flat / "extracted") == flat / "extracted"

    nested = tmp_path / "nested"
    pack = nested / "extracted" / "strata-engine-experimental-noavx2-linux-x86_64-cuda12"
    pack.mkdir(parents=True)
    (pack / "strata").write_bytes(b"\x7fELF")
    assert m.find_strata_engine_pack(nested) == pack

    empty = tmp_path / "empty"
    (empty / "extracted").mkdir(parents=True)
    assert m.find_strata_engine_pack(empty) is None


def test_strata_flat_pack_without_upstream_manifest_normalizes_archs(tmp_path):
    """Flat pack with only BUILD.json normalizes bare numeric archs and copies strata-* helpers."""
    m = _load()
    dest = tmp_path / "strata" / "v0.2.24"
    extracted = dest / "extracted"
    (extracted / "squashfs-root" / "usr" / "bin").mkdir(parents=True)
    # Must never match a binary inside squashfs-root.
    (extracted / "squashfs-root" / "strata").write_bytes(b"wrong")
    assert m.find_strata_engine_pack(dest) is None

    (extracted / "strata").write_bytes(b"\x7fELF")
    (extracted / "strata-vision").write_bytes(b"\x7fELFvis")
    (extracted / "libcudart.so.12").write_bytes(b"rt")
    (extracted / "BUILD.json").write_text(
        json.dumps({"version": "0.1.72", "archs": "60;86;89", "source": "build_cuda_linux.sh"}) + "\n",
        encoding="utf-8",
    )
    (extracted / ".ok").write_text("ok\n", encoding="utf-8")

    assert m.find_strata_engine_pack(dest) == extracted
    comp = tmp_path / "components"
    out = m.install_strata_engine_into_components(dest, components_dir=comp)
    assert out["ok"] is True, out
    final = Path(out["path"])
    assert (final / "strata").is_file()
    assert (final / "strata-vision").is_file()
    manifest = json.loads((final / "engine-component.json").read_text(encoding="utf-8"))
    assert manifest["archs"] == ["sm_60", "sm_86", "sm_89"]


def test_strata_experimental_download_and_serve_plan_end_to_end(tmp_path, monkeypatch):
    """Download CLI + Set-default extract + stickllm-experimental-serve --print on flat v0.2.24 layout."""
    import hashlib
    import http.server
    import subprocess
    import threading

    m = _load()
    srv_dir = tmp_path / "remote"
    srv_dir.mkdir()
    app_bytes = b"#!/bin/sh\n# fake AppImage\n"
    (srv_dir / "Strata-0.2.24-linux-x86_64.AppImage").write_bytes(app_bytes)

    tar_file = srv_dir / "strata-engine-0.1.72-linux-x86_64-cuda-cuda12.tar.gz"
    _make_tar_gz(
        tar_file,
        {
            "BUILD.json": b'{"version":"0.1.72","archs":"86;89","cuda":"12.9"}\n',
            "SYSTEM-LIBS.txt": b"libc\n",
            "libcudart.so.12": b"cdrt",
            "strata": b"\x7fELFmain",
            "strata-vision": b"\x7fELFvis",
        },
    )
    tar_bytes = tar_file.read_bytes()
    sha_text = (
        f"{hashlib.sha256(app_bytes).hexdigest()}  Strata-0.2.24-linux-x86_64.AppImage\n"
        f"{hashlib.sha256(tar_bytes).hexdigest()}  strata-engine-0.1.72-linux-x86_64-cuda-cuda12.tar.gz\n"
    )
    (srv_dir / "SHA256SUMS.txt").write_text(sha_text, encoding="utf-8")

    class _Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(srv_dir), **kw)

        def log_message(self, *a, **kw):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        base_url = f"http://127.0.0.1:{port}"
        release_json = tmp_path / "release.json"
        release_json.write_text(
            json.dumps(
                {
                    "tag_name": "v0.2.24",
                    "html_url": f"{base_url}/v0.2.24",
                    "assets": [
                        {
                            "name": "Strata-0.2.24-linux-x86_64.AppImage",
                            "browser_download_url": f"{base_url}/Strata-0.2.24-linux-x86_64.AppImage",
                            "size": len(app_bytes),
                        },
                        {
                            "name": "strata-engine-0.1.72-linux-x86_64-cuda-cuda12.tar.gz",
                            "browser_download_url": f"{base_url}/strata-engine-0.1.72-linux-x86_64-cuda-cuda12.tar.gz",
                            "size": len(tar_bytes),
                        },
                        {
                            "name": "SHA256SUMS.txt",
                            "browser_download_url": f"{base_url}/SHA256SUMS.txt",
                            "size": len(sha_text.encode("utf-8")),
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )

        engines_root = tmp_path / "engines"
        run_dir = tmp_path / "run"
        monkeypatch.setenv("STICKLLM_EXPERIMENTAL_LIB", str(MOD))
        monkeypatch.setenv("STICKLLM_EXPERIMENTAL_ENGINES", str(engines_root))
        monkeypatch.setenv("STICKLLM_RUN", str(run_dir))

        import importlib.machinery

        dl_bin = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-experimental-engine"
        spec = importlib.util.spec_from_file_location(
            "stickllm_exp_dl",
            dl_bin,
            loader=importlib.machinery.SourceFileLoader("stickllm_exp_dl", str(dl_bin)),
        )
        dl_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dl_mod)
        rc = dl_mod.main(
            [
                "--i-understand",
                "--engine",
                "strata",
                "--cuda",
                "cuda12",
                "--release-json",
                str(release_json),
            ]
        )
        assert rc == 0
    finally:
        server.shutdown()
        server.server_close()

    found = m.scan_installed_engines(engines_root)
    assert "strata" in found and found["strata"]["tag"] == "v0.2.24"
    dest = Path(found["strata"]["dest"])

    # Simulate AppImage extract + run real Set-default extraction & component install.
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if isinstance(cmd, list) and len(cmd) >= 2 and cmd[1] == "--appimage-extract":
            cwd = Path(kwargs.get("cwd") or ".")
            sq = cwd / "squashfs-root"
            sq.mkdir(parents=True, exist_ok=True)
            (sq / "AppRun").write_text("#!/bin/sh\n", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return real_run(cmd, *args, **kwargs)

    components = tmp_path / "components"
    monkeypatch.setenv("STRATA_COMPONENTS_DIR", str(components))
    monkeypatch.setattr(m.subprocess, "run", fake_run)

    ready = m.ensure_engine_ready("strata", dest)
    assert ready["ok"] is True, ready

    # Now verify stickllm-experimental-serve --print resolves Strata cleanly.
    active_file = tmp_path / "active-engine.json"
    monkeypatch.setattr(m, "ACTIVE_ENGINE_PATH", active_file)
    monkeypatch.setenv("STICKLLM_ACTIVE_ENGINE_FILE", str(active_file))
    m.write_active_engine(
        {
            "engine": "strata",
            "tag": "v0.2.24",
            "dest": str(dest),
            "root": ready["root"],
            "model_dir": str(tmp_path / "strata-models"),
        }
    )
    import importlib.machinery

    serve_bin = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-experimental-serve"
    spec_s = importlib.util.spec_from_file_location(
        "stickllm_exp_serve",
        serve_bin,
        loader=importlib.machinery.SourceFileLoader("stickllm_exp_serve", str(serve_bin)),
    )
    serve_mod = importlib.util.module_from_spec(spec_s)
    spec_s.loader.exec_module(serve_mod)
    plan = serve_mod._plan(m)
    assert plan["ok"] is True, plan
    assert plan["engine"] == "strata"
    assert plan["argv"][0].endswith("AppRun")
    assert Path(plan["components_dir"]) == components


