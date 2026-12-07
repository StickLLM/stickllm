"""ISS-188: customer-bound images must carry the production update key; lab-key bakes need an opt-in."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_release_key", ROOT / "scripts" / "check-release-key.py")
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)

LAB = {"alg": "ed25519", "key_id": "lab-2026-12", "public_key": "mWeMSrKwZt5/m1zZriBEekMEx2osdsHmeBPNPAfQPjo="}
PROD = {"alg": "ed25519", "key_id": "prod-2026-12", "public_key": "Gbdqz/xFAtbDzpNo8D1B5/KroyvSRANj2Y8zRSGYucA="}


def _put(path: Path, doc: dict) -> Path:
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_release_with_lab_key_is_refused(tmp_path):
    baked = _put(tmp_path / "baked.json", LAB)
    _put(tmp_path / "update-pubkey.prod-2026-12.json", PROD)
    code, msgs = G.check("release", True, baked, tmp_path)
    assert code == 1 and "LAB key" in " ".join(msgs)


def test_release_needs_the_staged_production_key(tmp_path):
    baked = _put(tmp_path / "baked.json", PROD)
    assert G.check("release", False, baked, tmp_path)[0] == 1, "no staged file to compare with"
    _put(tmp_path / "update-pubkey.prod-2026-12.json", PROD)
    code, msgs = G.check("release", False, baked, tmp_path)
    assert code == 0 and "production key" in msgs[0]
    other = dict(PROD, public_key="A" * 43 + "=")
    _put(tmp_path / "update-pubkey.prod-2026-12.json", other)
    assert G.check("release", False, baked, tmp_path)[0] == 1, "baked key differs from the staged production key"


def test_lab_build_with_lab_key_needs_opt_in_and_warns_loudly(tmp_path):
    baked = _put(tmp_path / "baked.json", LAB)
    assert G.check("lab", False, baked, tmp_path)[0] == 1
    code, msgs = G.check("lab", True, baked, tmp_path)
    assert code == 0 and any("NOT FOR CUSTOMERS" in m for m in msgs) and any("lab-2026-12" in m for m in msgs)


def test_lab_build_with_production_key_is_fine(tmp_path):
    baked = _put(tmp_path / "baked.json", PROD)
    assert G.check("lab", False, baked, tmp_path)[0] == 0


def test_bad_inputs(tmp_path):
    assert G.check("shipit", True, tmp_path / "x.json", tmp_path)[0] == 2
    assert G.check("lab", True, tmp_path / "missing.json", tmp_path)[0] == 2
    bad = _put(tmp_path / "bad.json", {"alg": "rsa", "key_id": "x", "public_key": "y"})
    assert G.check("lab", True, bad, tmp_path)[0] == 2


def test_fingerprint_matches_the_documented_production_key():
    assert G.fingerprint(PROD["public_key"]) == "FFD9:3FE5:8FCC:C043:F3CA:7D99:A238:5452"


def test_staged_production_file_is_the_documented_key():
    staged = json.loads((ROOT / "docs" / "update-pubkey.prod-2026-12.json").read_text(encoding="utf-8"))
    assert staged["key_id"] == "prod-2026-12" and staged["public_key"] == PROD["public_key"]


def test_todays_tree_refuses_a_release_bake_but_allows_the_deliberate_lab_bake():
    env_lab = {"STICKLLM_BUILD_KIND": "lab", "STICKLLM_ALLOW_LAB_KEY": "1", "PATH": ""}
    env_rel = {"STICKLLM_BUILD_KIND": "release", "PATH": ""}
    run = lambda env: subprocess.run([sys.executable, str(ROOT / "scripts" / "check-release-key.py")], env=env,
                                     capture_output=True, text=True)
    baked = json.loads(G.BAKED.read_text(encoding="utf-8"))
    if baked["key_id"].startswith("lab"):
        assert run(env_rel).returncode == 1
        assert run({"STICKLLM_BUILD_KIND": "lab", "PATH": ""}).returncode == 1
        r = run(env_lab)
        assert r.returncode == 0 and "NOT FOR CUSTOMERS" in r.stdout
    else:
        assert run(env_rel).returncode == 0


def test_build_runs_the_gate_before_the_bake_and_docs_name_the_rule():
    build = (ROOT / "scripts" / "build.sh").read_text(encoding="utf-8")
    assert build.index("check-release-key.py") < build.index("verify-host.sh")
    for doc in ("DEV-WORKFLOW.md", "UPDATE-SIGNING-KEY.md"):
        text = (ROOT / "docs" / doc).read_text(encoding="utf-8")
        assert "STICKLLM_BUILD_KIND=release" in text and "STICKLLM_ALLOW_LAB_KEY=1" in text
        assert "lab-signed update" in text
