"""Kiosk model-loading fixes (ngram exclude, PLE/split, argv, override, Strata pack)."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "overlay" / "usr" / "local" / "lib"
CTRL = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-control"
CATALOG = ROOT / "config" / "models" / "catalog.toml"


def _load_launch():
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    spec = importlib.util.spec_from_file_location("stickllm_llama_launch", LIB / "stickllm_llama_launch.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _load_experimental():
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    spec = importlib.util.spec_from_file_location("stickllm_experimental", LIB / "stickllm_experimental.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def _load_control(monkeypatch, tmp_path):
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    if "fcntl" not in sys.modules:
        sys.modules["fcntl"] = types.ModuleType("fcntl")
    monkeypatch.setenv("STICKLLM_CATALOG", str(CATALOG))
    loader = importlib.machinery.SourceFileLoader("stickllm_control_kiosk_ml", str(CTRL))
    spec = importlib.util.spec_from_loader("stickllm_control_kiosk_ml", loader)
    mod = importlib.util.module_from_spec(spec)
    old = sys.argv[:]
    sys.argv = [str(CTRL)]
    try:
        loader.exec_module(mod)
    finally:
        sys.argv = old
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    monkeypatch.setattr(mod, "RUN", run)
    monkeypatch.setattr(mod, "MODELS_DIR_PATH", run / "models-dir.json")
    monkeypatch.setattr(mod, "DISCOVERED_MODELS_PATH", run / "discovered-models.json")
    return mod


def test_ngram_excluded_from_loadability_and_discovery(tmp_path, monkeypatch):
    m = _load_launch()
    ctl = _load_control(monkeypatch, tmp_path)
    ngram = "Qwen4-35B-A3B-ngram-BF16.gguf"
    assert m.is_ngram_ple_table(ngram) is True
    assert m.is_ngram_ple_table(str(tmp_path / "ngram" / ngram)) is True
    assert m.is_ngram_ple_table("Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf") is False
    # Main IQ3_S carries qwen4exp.ple.* hyperparams — must stay a main model.
    iq3_meta = {
        "general.type": "model",
        "general.architecture": "qwen4exp",
        "general.name": "Qwen4 35B A3B GSQ-RCO",
        "qwen4exp.ple.ngram_size": 3,
        "qwen4exp.ple.heads_per_ngram": 8,
    }
    assert m.is_ngram_ple_table(
        "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf", iq3_meta
    ) is False
    cl_main = ctl.classify_gguf_loadability(
        "Qwen4 35B A3B GSQ RCO IQ3 S",
        18.0,
        "qwen4exp",
        path="/models/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf",
        meta=iq3_meta,
    )
    assert cl_main["cant_load"] is False
    cl = ctl.classify_gguf_loadability(ngram, 2.0, path=str(tmp_path / "ngram" / ngram))
    assert cl["cant_load"] is True
    assert "n-gram" in cl["cant_load_reason"].lower() or "ple" in cl["cant_load_reason"].lower()


def test_ple_family_match_and_incomplete_split_ok(tmp_path):
    m = _load_launch()
    model = tmp_path / "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
    ngram_dir = tmp_path / "ngram"
    ngram_dir.mkdir()
    ngram = ngram_dir / "Qwen4-35B-A3B-ngram-BF16.gguf"
    other = ngram_dir / "OtherFamily-ngram-BF16.gguf"
    model.write_bytes(b"0" * 2_000_000)
    ngram.write_bytes(b"1" * 2_000_000)
    other.write_bytes(b"2" * 2_000_000)
    # No -00002 present.
    assert not (tmp_path / "Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00002-of-00002.gguf").exists()
    ple = m.find_ngram_ple(model)
    assert ple.endswith("Qwen4-35B-A3B-ngram-BF16.gguf")
    st = m.gguf_split_status(model)
    assert st["split"] is True
    assert st["complete"] is False
    assert st["ple_covers_missing"] is True
    assert st["ok"] is True
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server",
        model=str(model),
        ctx=32768,
        fit_supported=True,
        kv_type="q8_0",
    )
    assert "--ple" in argv
    assert argv[argv.index("--model") + 1] == str(model)


def test_argv_preview_includes_model_path(tmp_path):
    m = _load_launch()
    model = str(tmp_path / "spark.gguf")
    Path(model).write_bytes(b"x" * 2_000_000)
    argv = m.build_llama_argv(
        binary="/opt/stickllm/bin/llama-server",
        model=model,
        ctx=8192,
        fit_supported=False,
        n_gpu_layers=12,
    )
    # Mimic the write shape used in run_llama_with_retry.
    preview = list(argv)
    assert "--model" in preview
    assert model in preview


def test_allowlisted_override_blocks_host():
    m = _load_launch()
    bad = m.parse_allowlisted_override("--host 0.0.0.0 -ngl 40")
    assert bad["ok"] is False or (bad["ok"] and "--host" not in bad["argv"])
    if bad["ok"]:
        assert "--host" not in bad["argv"]
        assert bad["dropped"]
    else:
        assert "allowlisted" in (bad.get("error") or "").lower() or bad.get("dropped")
    good = m.parse_allowlisted_override("-ngl 99 -c 32768 --ple /mnt/x/ngram.gguf")
    assert good["ok"] is True
    assert good["argv"][good["argv"].index("-ngl") + 1] == "99"
    assert good["argv"][good["argv"].index("--ple") + 1] == "/mnt/x/ngram.gguf"


def test_strata_q4_lite_engine_pack_selected():
    m = _load_experimental()
    release = {
        "tag_name": "v0.2.28",
        "html_url": "https://example.test/strata",
        "assets": [
            {
                "name": "Strata-0.2.28-linux-x86_64.AppImage",
                "browser_download_url": "https://example.test/app",
                "size": 100,
            },
            {
                "name": "strata-q4-lite-0.1.75.1-linux-x86_64-cuda-cuda12.tar.gz",
                "browser_download_url": "https://example.test/eng12",
                "size": 200,
            },
            {
                "name": "strata-q4-lite-0.1.75.1-linux-x86_64-cuda-cuda13.tar.gz",
                "browser_download_url": "https://example.test/eng13",
                "size": 200,
            },
            {
                "name": "SHA256SUMS.txt",
                "browser_download_url": "https://example.test/sha",
                "size": 10,
            },
        ],
    }
    plan = m.plan_engine_download(
        "strata", release, platform="linux", driver_version="550.163.01"
    )
    assert not plan["blocked"]
    names = [a["name"] for a in plan["assets"]]
    assert any(n.endswith(".AppImage") for n in names)
    assert any("q4-lite" in n and "cuda12" in n for n in names)
    assert plan["cuda"] == "cuda12"
    assert plan.get("driver_check")
    assert plan["driver_check"]["ok"] is False
    assert "575.51" in plan["driver_check"]["message"]
    assert "550.163" in plan["driver_check"]["message"]


def test_strata_driver_ok_on_new_enough():
    m = _load_experimental()
    ok = m.strata_driver_plain_words("580.65.00", cuda="cuda13")
    assert ok["ok"] is True
    soft = m.strata_driver_plain_words("575.51.00", cuda="cuda12")
    assert soft["ok"] is True
    # Lab bake pin
    pin = m.strata_driver_plain_words("575.57.08", cuda="cuda12")
    assert pin["ok"] is True


def test_nvidia_driver_pin_file_present():
    pin = ROOT / "live-build" / "nvidia-driver.pin"
    text = pin.read_text(encoding="utf-8")
    # DRV1 (item 37): NVIDIA's production branch on 2026-12-11; SHA256 = NVIDIA's .run.sha256sum.
    assert "VERSION=620.85.02" in text
    assert "SHA256=7e4d8a1e690ca3d4b9bd5650d19450b864ef970eb4d0a8b3a74dfcb84395e534" in text
    assert "MODULE_TYPE=proprietary" in text
    hook = ROOT / "live-build" / "hooks" / "normal" / "0120-nvidia-run-pin.hook.chroot"
    assert hook.is_file()
    assert "nvidia-driver.pin" in hook.read_text(encoding="utf-8")


def test_data_location_not_changed_by_model_source(tmp_path, monkeypatch):
    ctl = _load_control(monkeypatch, tmp_path)
    data = tmp_path / "data" / "models"
    data.mkdir(parents=True)
    usb = tmp_path / "usb-qwen"
    usb.mkdir()
    # Allow paths under /mnt via monkeypatch of _safe_models_dir.
    monkeypatch.setattr(ctl, "_safe_models_dir", lambda p: Path(p) if p else None)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: Path(p).is_dir())
    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 24 * (1024**3))
    set_r = ctl.set_preferred_models_dir(str(data))
    assert set_r["ok"]
    assert set_r["path"] == str(data)
    remembered = ctl.remember_discovered_models([{"path": str(usb)}])
    assert str(usb) in remembered
    # Preferred download target must stay on data, not the USB source.
    assert str(ctl.get_preferred_models_dir()) == str(data)
    info = ctl.data_location_info()
    assert info["path"] == str(data)
    assert str(usb) in info["model_sources"]


def test_strata_scratch_follows_ml4_data_location(tmp_path, monkeypatch):
    """Strata scratch/data_dir is sibling Strata-data of ML4 preferred models dir."""
    ctl = _load_control(monkeypatch, tmp_path)
    data = tmp_path / "bigdisk" / "models"
    data.mkdir(parents=True)
    monkeypatch.setattr(ctl, "_safe_models_dir", lambda p: Path(p) if p else None)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: Path(p).is_dir())
    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 30 * (1024**3))
    assert ctl.set_preferred_models_dir(str(data))["ok"]
    scratch = ctl._strata_scratch_dir()
    assert scratch == data.parent / "Strata-data"
    # Downloads land under preferred/strata
    assert Path(ctl._strata_models_dir(types.SimpleNamespace(STRATA_DATA_DIR="/x"))) == data / "strata"
    prep = ctl._strata_prepare_scratch()
    assert prep["ok"] is True
    assert prep["data_dir"] == str(data.parent / "Strata-data")
    # Too small → refuse with plain words (do not fall back to a host USB).
    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 10 * (1024**3))
    bad = ctl._strata_prepare_scratch()
    assert bad["ok"] is False
    assert "Not enough free space" in bad["error"]
    assert "Strata-data" in bad["data_dir"]


def test_ui_has_data_location_and_override_controls():
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    assert "Data location" in html
    assert "Data location storage" in html
    assert "openDataLocFiles" in html
    assert "advOverride" in html
    assert "Model sources" in html
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert "ngram" in js
    assert "llama_override_set" in js
    assert "add_model_source" in js
    assert "data_location_free_gb" in js
    assert "openDataLocationFiles" in js
    files_js = (ROOT / "ui" / "apps" / "files" / "files.js").read_text(encoding="utf-8")
    assert "DELETE_STORAGE" not in files_js
    assert "window.confirm" in files_js
    assert "ssd_drive" in files_js or "Data models" in (ROOT / "ui" / "apps" / "files" / "index.html").read_text(encoding="utf-8")


def test_data_location_inventory_and_delete(tmp_path, monkeypatch):
    ctl = _load_control(monkeypatch, tmp_path)
    vol = tmp_path / "bigdisk"
    models = vol / "models"
    models.mkdir(parents=True)
    gguf = models / "orphan.gguf"
    gguf.write_bytes(b"x" * 2048)
    scratch = vol / "Strata-data"
    scratch.mkdir()
    (scratch / "ple.bin").write_bytes(b"y" * 4096)
    vault_img = vol / "stickllm-vault.img"
    vault_img.write_bytes(b"z" * 128)
    monkeypatch.setattr(ctl, "_safe_models_dir", lambda p: Path(p) if p else None)
    monkeypatch.setattr(ctl, "_path_is_dir", lambda p: Path(p).is_dir())
    monkeypatch.setattr(ctl, "_free_bytes", lambda p: 40 * (1024**3))
    monkeypatch.setattr(ctl, "_experimental_mod", lambda: None)
    assert ctl.set_preferred_models_dir(str(models))["ok"]
    inv = ctl.data_location_inventory()
    assert inv["ok"] is True
    assert inv["data_location"] == str(models)
    paths = {row["path"]: row for row in inv["items"]}
    assert str(gguf) in paths
    assert paths[str(gguf)]["deletable"] is True
    assert str(scratch) in paths
    assert paths[str(scratch)]["kind"] == "strata_scratch"
    assert paths[str(scratch)]["deletable"] is True
    # Vault image must never appear as deletable under this page (protected name).
    if str(vault_img) in paths:
        assert paths[str(vault_img)]["deletable"] is False
    bad = ctl.data_location_delete({"path": str(gguf)})
    assert bad["ok"] is False and bad.get("need_confirm")
    gone = ctl.data_location_delete({"path": str(gguf), "confirmed": True})
    assert gone["ok"] is True
    assert not gguf.exists()
    cleared = ctl.data_location_delete({"path": str(scratch), "confirmed": True})
    assert cleared["ok"] is True
    assert not scratch.exists()
    # Refuse deleting models root / vault image.
    assert ctl.data_location_delete({"path": str(models), "confirmed": True})["ok"] is False
    assert ctl.data_location_delete({"path": str(vault_img), "confirmed": True})["ok"] is False
    assert vault_img.exists()
