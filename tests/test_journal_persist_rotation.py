"""ISS-265: journal-current → previous rotation must leave previous non-empty."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "overlay" / "usr" / "local" / "bin" / "stickllm-journal-persist"
BASH = shutil.which("bash")


@pytest.mark.skipif(not BASH or platform.system() == "Windows", reason="bash + journalctl required")
def test_journal_rotation_two_boots(tmp_path, monkeypatch):
    data = tmp_path / "data"
    logs = data / "logs"
    logs.mkdir(parents=True)
    # Fake findmnt + journalctl.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    boot = {"n": 0}

    (bin_dir / "findmnt").write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    (bin_dir / "findmnt").chmod(0o755)
    (bin_dir / "journalctl").write_text(
        "#!/bin/bash\n"
        "if [[ \"$1\" == \"-b\" && \"$2\" == \"-1\" ]]; then echo 'PREVBOOT'; exit 0; fi\n"
        f"n=$(cat '{(tmp_path / 'bootn').as_posix()}' 2>/dev/null || echo 1)\n"
        "echo \"BOOT${n} line1\"; echo \"BOOT${n} line2\"\n",
        encoding="utf-8",
    )
    (bin_dir / "journalctl").chmod(0o755)
    (bin_dir / "dmesg").write_text("#!/bin/bash\necho dmesg\n", encoding="utf-8")
    (bin_dir / "dmesg").chmod(0o755)
    (bin_dir / "wc").write_text(
        "#!/bin/bash\nexec /usr/bin/wc \"$@\"\n" if Path("/usr/bin/wc").exists() else "#!/bin/bash\necho 10\n",
        encoding="utf-8",
    )
    (bin_dir / "wc").chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["STICKLLM_DATA_MNT"] = str(data)

    (tmp_path / "bootn").write_text("1", encoding="utf-8")
    subprocess.run([BASH, str(SCRIPT)], env=env, check=False, timeout=20)
    cur1 = (logs / "journal-current.txt").read_text(encoding="utf-8")
    assert "BOOT1" in cur1

    (tmp_path / "bootn").write_text("2", encoding="utf-8")
    subprocess.run([BASH, str(SCRIPT)], env=env, check=False, timeout=20)
    prev = (logs / "journal-previous.txt").read_text(encoding="utf-8")
    cur2 = (logs / "journal-current.txt").read_text(encoding="utf-8")
    assert "BOOT1" in prev
    assert prev.strip() != ""
    assert "BOOT2" in cur2


def test_script_renames_before_write():
    src = SCRIPT.read_text(encoding="utf-8")
    assert "journal-previous.txt" in src
    assert "mv -f" in src or "rename" in src.lower()
    # The rotation block that moves current→previous must run before bound_copy of new current.
    rot = src.find("Rotate: current")
    if rot < 0:
        rot = src.find("journal-current.txt")
    idx_mv = src.find("mv -f", rot)
    idx_write = src.find('bound_copy "$TMP" "$DEST/journal-current.txt"')
    assert idx_mv > 0 and idx_write > 0
    assert idx_mv < idx_write
