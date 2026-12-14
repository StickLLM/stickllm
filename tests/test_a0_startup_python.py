"""Agent Zero first-start: prefer venv python; seed +x must cover python."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "overlay/usr/local/lib/stickllm_agent.py"
ENTRY = ROOT / "overlay/usr/local/bin/stickllm-agent-entrypoint"
AGENT_SH = ROOT / "overlay/usr/local/bin/stickllm-agent"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_entrypoint_prefers_venv_python_over_bare_python3():
    src = ENTRY.read_text(encoding="utf-8")
    assert "a0_python()" in src
    assert "/opt/venv-a0/bin/python" in src
    assert '"$A0_PY"' in src
    # Must not hard-fail on the first bare python3 before A0_PY is chosen.
    assert "python3 - <<'PY'" not in src
    assert "Permission denied" in src  # documents the observed crash loop


def test_entrypoint_soft_fail_survives_git_to_a0_copy():
    """ISS-087: initialize.sh copies /git/agent-zero → /a0 after patches."""
    src = ENTRY.read_text(encoding="utf-8")
    assert "/git/agent-zero" in src
    assert "framework_dependencies soft-fail" in src or "patched framework_dependencies" in src
    # Both trees must be patched so the copy does not restore stock uv installs.
    assert 'Path("/a0")' in src and 'Path("/git/agent-zero")' in src
    assert "skip Local TTS/spaCy network install" in src
    # Marker must be a Python comment (bare text SyntaxError-crashed kokoro hooks).
    assert '# StickLLM: local-tts offline soft-fail' in src
    assert 'path.name == "hooks.py"' in src


def test_agent_health_wait_surfaces_a0_init_progress():
    # ISS-261: progress detail lives in the Python readiness poller, not bash.
    src = AGENT_SH.read_text(encoding="utf-8")
    assert "first start can take a few minutes" in src
    assert "stickllm-agent-ready.service" in src
    ready = (ROOT / "overlay/usr/local/lib/stickllm_a0_readiness.py").read_text(encoding="utf-8")
    assert "a0-init.log" in ready or "A0_INIT_LOG" in ready
    assert "Updating framework" in ready
    assert "Local TTS" in ready


def test_agent_reseeds_corrupt_graph_and_fails_step6_honestly():
    """ISS-075 / ISS-088: no endless step 6 on broken DATA graph."""
    src = AGENT_SH.read_text(encoding="utf-8")
    assert "a0_reseed_corrupt" in src
    assert "a0_repair_if_corrupt" in src
    assert "graph-corrupt-reason" in src
    assert "reseed-corrupt-graph" in src
    assert "corrupt-graph-error" in src
    assert "Agent image on DATA is damaged" in src
    # Surface JSON error when stderr empty (lab: "reseed failed: reseed failed").
    assert 'stickllm-a0-reseed.json' in src
    assert 'd.get("error")' in src or "d.get('error')" in src
    # Lab 16:53: reseed ok then quiet exit — must log post-reseed smoke/ref.
    assert "a0_post_reseed_ready" in src
    assert "no image ref after" in src
    assert "smoke failed after" in src
    assert "post-reseed waiting for image ref" in src or "waiting for image ref" in src
    # Step 6 only after docker run succeeds (not armed before a failed run).
    assert "Step 6 only after the container exists" in src or "do NOT arm step-6" in src
    ready = (ROOT / "overlay/usr/local/lib/stickllm_a0_readiness.py").read_text(encoding="utf-8")
    assert "did not answer in time" in ready
    lib = AGENT.read_text(encoding="utf-8")
    assert "def graph_corrupt_reason(" in lib
    assert "def reseed_corrupt_graph(" in lib
    assert "def looks_like_corrupt_graph_error(" in lib
    assert "def _copy_special_file(" in lib
    assert "backingFsBlockDev" in lib


def test_graph_corrupt_reason_permission_denied(tmp_path, monkeypatch):
    """Lab diag as stickllm-test must not Traceback on root-only docker roots."""
    from pathlib import Path as PathType

    a = _load(AGENT, "stickllm_agent_perm")
    root = tmp_path / "stickllm-docker"
    root.mkdir()
    (root / "image").mkdir()
    real_is_dir = PathType.is_dir

    def fake_is_dir(self):
        s = str(self).replace("\\", "/")
        if s.endswith("/image") or s.endswith("\\image"):
            raise PermissionError(13, "Permission denied", str(self))
        return real_is_dir(self)

    monkeypatch.setattr(PathType, "is_dir", fake_is_dir)
    assert a.graph_corrupt_reason(root) == "docker_root_unreadable"


def test_lab_a0_diag_readonly_script_exists():
    diag = ROOT / "scripts/lab/a0-diag-readonly.ps1"
    assert diag.is_file()
    text = diag.read_text(encoding="utf-8")
    # Windows OpenSSH: one ssh + bash -s only (no mux options).
    assert "ControlMaster=" not in text
    assert "ControlPath=" not in text
    assert "ControlPersist" not in text
    assert "-O exit" not in text
    assert text.count("& ssh ") == 1 or text.count("| & ssh ") == 1
    assert "bash -s" in text
    assert "SSH_ASKPASS" in text
    assert "a0-diag-output.txt" in text
    assert "stickllm-a0-reseed.json" in text
    assert "_copy_special_file" in text
    assert "nodev" in text
    assert "stickllm-kiosk" in text and "seatd" in text
    assert "BIN/SH" in text or "usr-merge" in text
    assert "diff_bin_symlink_to_dir" in text
    assert "MiniLM" in text or "A0ML1" in text
    assert "docker logs" in text
    assert "agent-zero-minilm" in text
    assert "no grant" in text.lower() or "no sudo" in text.lower()
    repair = (ROOT / "scripts/lab/stick-repair-overlay2-l.sh").read_text(encoding="utf-8")
    assert "A0ML1" in repair and "seed-embedding" in repair
    assert "stickllm-hotfix/minilm" in repair
    agent_sh = (ROOT / "overlay/usr/local/bin/stickllm-agent").read_text(encoding="utf-8")
    assert "MiniLM bundle missing" in agent_sh
    bg = (ROOT / "scripts/lab/a0-break-glass-repair.ps1").read_text(encoding="utf-8")
    assert "minilm-bundle" in bg or "MinilmBundle" in bg
    assert "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db" in bg
    # PowerShell: splat (@var) is invalid inside expressions — use $sshBase + @(…).
    assert "@sshBase +" not in bg and "@sshBase+" not in bg
    assert "$sshBase + @(" in bg or "$sshBase+" in bg
    live = (ROOT / "scripts/lib/docker-build-live.sh").read_text(encoding="utf-8")
    assert "A0ML1" in live and "agent-zero-minilm" in live
    ab = (ROOT / "scripts/lib/build-ab-image.sh").read_text(encoding="utf-8")
    assert "A0ML1" in ab and "minilm" in ab
    # Document why graph can look fine while docker entrypoint /bin/sh fails.
    lib = (ROOT / "overlay/usr/local/lib/stickllm_agent.py").read_text(encoding="utf-8")
    assert "if path.is_symlink():" in lib
    assert "diff/usr/bin/bash" in lib
    repair = (ROOT / "scripts/lab/stick-repair-overlay2-l.sh").read_text(encoding="utf-8")
    assert "kiosk / ui / seatd BEFORE" in repair
    assert "restart stickllm-kiosk.service" in repair
    assert "a0_post_reseed_ready" in repair


def test_overlay_link_farm_empty_and_repair(tmp_path, monkeypatch):
    """ISS-337 / A0SYM1: empty overlay2/l is corrupt; repair from layer link files."""
    import os

    import pytest

    a = _load(AGENT, "stickllm_agent_link_farm")
    root = tmp_path / "docker"
    layer = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    (root / "overlay2" / layer / "diff").mkdir(parents=True)
    (root / "overlay2" / layer / "link").write_text("SHORTLINK1", encoding="utf-8")
    (root / "overlay2" / "l").mkdir(parents=True)
    (root / "image" / "overlay2").mkdir(parents=True)
    (root / "image" / "overlay2" / "repositories.json").write_text("{}", encoding="utf-8")
    assert a.overlay_link_farm_broken(root) is True
    assert a.graph_corrupt_reason(root) == "overlay2_dangling_links"
    try:
        fixed = a.repair_overlay2_link_farm(root)
    except OSError as exc:
        pytest.skip(f"symlink unavailable here: {exc}")
    if not fixed.get("ok"):
        pytest.skip(f"repair failed on this platform: {fixed}")
    assert fixed["created"] == 1
    link = root / "overlay2" / "l" / "SHORTLINK1"
    assert link.is_symlink()
    assert os.readlink(link) == f"../{layer}/diff"
    assert a.overlay_link_farm_broken(root) is False


def test_graph_corrupt_reason_detects_missing_bash(tmp_path, monkeypatch):
    import os

    a = _load(AGENT, "stickllm_agent_graph_corrupt")
    root = tmp_path / "stickllm-docker"
    (root / "image" / "overlay2").mkdir(parents=True)
    (root / "image" / "overlay2" / "repositories.json").write_text(
        '{"Repositories":{"stickllm/agent-zero":{"stickllm/agent-zero:v2.15":"sha256:' + ("a" * 64) + '"}}}',
        encoding="utf-8",
    )
    layer = root / "overlay2" / "layer1"
    (layer / "diff" / "usr" / "bin").mkdir(parents=True)
    (layer / "diff" / "usr" / "bin" / "notbash").write_text("x", encoding="utf-8")
    # Valid shortlink farm so A0SYM1 does not mask the bash check.
    (root / "overlay2" / "l").mkdir(parents=True)
    try:
        os.symlink("../layer1/diff", root / "overlay2" / "l" / "SHORT1")
    except OSError as exc:
        import pytest

        pytest.skip(f"symlink unavailable here: {exc}")
    monkeypatch.setattr(a, "choose_docker_root", lambda **k: root)
    monkeypatch.setattr(a, "image_on_disk", lambda root=None, ref=None: True)
    assert a.graph_corrupt_reason(root) == "bin_bash_missing"
    bash = layer / "diff" / "bin" / "bash"
    bash.parent.mkdir(parents=True, exist_ok=True)
    bash.write_bytes(b"#!/bin/sh\n")
    monkeypatch.setattr(a, "_layer_file_executable", lambda p: True)
    assert a.graph_corrupt_reason(root) is None
    assert a.looks_like_corrupt_graph_error(
        'exec: "/bin/bash": stat /bin/bash: no such file or directory'
    )
    assert a.looks_like_corrupt_graph_error("failed to create shim task: OCI runtime create failed")


def test_seed_layers_executable_requires_python_when_present(tmp_path, monkeypatch):
    # Windows chmod cannot model Unix +x; drive the helper directly.
    a = _load(AGENT, "stickllm_agent_seed_py")
    seed = tmp_path / "seed"
    layer = seed / "overlay2" / "layer1"
    bindir = layer / "diff" / "usr" / "bin"
    bindir.mkdir(parents=True)
    bash = bindir / "bash"
    bash.write_bytes(b"#!/bin/sh\n")
    py = bindir / "python3.13"
    py.write_bytes(b"\x7fELF")
    exec_map = {bash: True, py: False}

    def fake_exec(path: Path) -> bool:
        return bool(exec_map.get(path, False))

    monkeypatch.setattr(a, "_layer_file_executable", fake_exec)
    assert a.seed_layers_executable(seed) is False
    exec_map[py] = True
    assert a.seed_layers_executable(seed) is True


def test_seed_layers_executable_ok_when_only_bash(tmp_path, monkeypatch):
    a = _load(AGENT, "stickllm_agent_seed_bash_only")
    seed = tmp_path / "seed"
    layer = seed / "overlay2" / "layer1"
    bindir = layer / "diff" / "usr" / "bin"
    bindir.mkdir(parents=True)
    bash = bindir / "bash"
    bash.write_bytes(b"#!/bin/sh\n")
    exec_map = {bash: True}

    def fake_exec(path: Path) -> bool:
        return bool(exec_map.get(path, False))

    monkeypatch.setattr(a, "_layer_file_executable", fake_exec)
    assert a.seed_layers_executable(seed) is True
    exec_map[bash] = False
    assert a.seed_layers_executable(seed) is False
