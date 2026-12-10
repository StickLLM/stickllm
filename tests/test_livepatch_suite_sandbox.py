"""Items 19-22: run tools/selftest/patch_suite.sh against the real stickllm-livepatch in a
throwaway user+mount namespace (scratch tmpfs over /usr/local/share, /root, /home).

Uses a throwaway Ed25519 seed generated for this test only; nothing on the host changes.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "tools/selftest/patch_suite.sh"
LIVEPATCH = ROOT / "overlay/usr/local/sbin/stickllm-livepatch"
LIB = ROOT / "overlay/usr/local/lib"
RUNNER = ROOT / "tools/selftest/run-selftest.py"


def _runner():
    loader = importlib.machinery.SourceFileLoader("run_selftest_mod", str(RUNNER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _can_unshare() -> bool:
    if sys.platform != "linux" or not shutil.which("unshare"):
        return False
    r = subprocess.run(["unshare", "-rm", "true"], capture_output=True)
    return r.returncode == 0


@pytest.mark.skipif(not _can_unshare(), reason="needs Linux user+mount namespaces")
def test_patch_suite_all_pass_in_sandbox(tmp_path):
    sys.path.insert(0, str(LIB))
    import base64
    import json

    import stickllm_ed25519 as ed

    seed = os.urandom(32)
    pub = {"alg": "ed25519", "key_id": "selftest-sandbox", "public_key": base64.b64encode(ed.public_key(seed)).decode()}
    (tmp_path / "pub.json").write_text(json.dumps(pub), encoding="utf-8")
    body = SUITE.read_text(encoding="utf-8").split("\n")
    script = "\n".join(body[:1] + [_runner().build_prebuilt(seed)] + body[1:])
    (tmp_path / "suite.sh").write_text(script, encoding="utf-8")
    inner = f"""
set -e
mount -t tmpfs t /usr/local/share
mkdir -p /usr/local/share/stickllm
cp {tmp_path}/pub.json /usr/local/share/stickllm/update-pubkey.json
mount -t tmpfs t /root
mount --bind {LIB} /usr/local/lib
mount -t tmpfs t /home
mkdir -p /home/stickllm-test/livepatch
mount -t tmpfs t /var/log
set +e
SUDO= LP="python3 {LIVEPATCH}" SKIP_SUDO02=1 bash {tmp_path}/suite.sh
"""
    r = subprocess.run(["unshare", "-rm", "bash", "-c", inner], capture_output=True, text=True, timeout=300)
    results = {}
    for line in r.stdout.splitlines():
        parts = line.split(" ", 3)
        if len(parts) >= 3 and parts[0] == "RESULT":
            results[parts[1]] = (parts[2], parts[3] if len(parts) > 3 else "")
    want = ["PATCH-%02d" % i for i in range(1, 14)]
    assert set(want) <= set(results), (r.stdout, r.stderr)
    bad = {k: v for k, v in results.items() if k in want and v[0] != "PASS"}
    assert not bad, (bad, r.stderr[-2000:])
    assert "Traceback" not in r.stdout + r.stderr
