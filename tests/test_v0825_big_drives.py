"""v0.8.25 item 26: big drives.

- STICKLLM-DATA grows to fill a large boot SSD (A/B first boot), and only the
  partition on the disk the system booted from is ever grown.
- stickllm-usb-claim accepts a boot disk over 512 GiB when the live medium
  itself names it; guesses keep the cap.
- Vault blobs >2 TiB on ext4/NTFS are covered for real in
  test_v0825_vault_bigblob_real.py (root + cryptsetup).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_firstboot_grow import CMD_AB, MANIFEST, F, FakeDisk  # noqa: E402

TB = 1_000_204_886_016


def _run(disk, tmp_path):
    return F.run_firstboot(disk.run, MANIFEST, tmp_path / "state", tmp_path / "status.json", CMD_AB,
                           tmp_path / "mnt", sleep=lambda s: None)


def test_data_grows_to_fill_a_1tb_boot_ssd(tmp_path):
    disk = FakeDisk(TB)
    doc = _run(disk, tmp_path)
    assert doc["state"] == "ok", doc
    assert disk.data_size * 512 > 0.99 * TB - 40 * 1024**3
    assert doc["grow"]["after_bytes"] > 900 * 1024**3


def test_data_partition_on_another_disk_is_never_grown(tmp_path):
    class OtherBoot(FakeDisk):
        def run(self, argv, input=None, timeout=0):
            if argv[0] == "lsblk" and "-ndo" in argv:
                return 0, "nvme0n1\n"
            return super().run(argv, input, timeout)

    disk = OtherBoot(TB)
    doc = _run(disk, tmp_path)
    assert doc["state"] == "failed"
    assert "boot disk" in doc["detail"]
    assert "sgdisk" not in disk.calls and "resize2fs" not in disk.calls


def _claim_resolve(tmp_path, with_medium: bool) -> subprocess.CompletedProcess:
    bash = shutil.which("bash")
    if not bash or not Path("/dev/loop0").is_block_device():
        pytest.skip("needs bash and /dev/loop0")
    src = (ROOT / "overlay/usr/local/bin/stickllm-usb-claim").read_text(encoding="utf-8")
    body = "resolve_boot_disk() {" + src.split("resolve_boot_disk() {", 1)[1].split("\n}\n", 1)[0] + "\n}\n"
    medium = "1" if with_medium else ""
    script = f"""
set -u
MEDIUM={medium}
findmnt() {{
  [[ -n "$MEDIUM" && "$*" == *"/run/live/medium"* ]] || return 1
  [[ "$*" == *SOURCE* ]] && echo /dev/loop0
  return 0
}}
lsblk() {{
  case "$*" in
    *PKNAME*) echo loop0 ;;
    *"-o NAME,TYPE,RM"*) echo "loop0 disk 1" ;;
    *"-o RM"*) echo 0 ;;
    *"-o SIZE"*) echo {TB} ;;
  esac
}}
{body}
if resolve_boot_disk; then echo "DISK=$DISK"; else echo NONE; fi
"""
    sh = tmp_path / "claim.sh"
    sh.write_text(script, encoding="utf-8", newline="\n")
    return subprocess.run([bash, str(sh)], capture_output=True, text=True, timeout=30)


def test_claim_accepts_large_boot_disk_named_by_live_medium(tmp_path):
    p = _claim_resolve(tmp_path, with_medium=True)
    assert p.stdout.strip() == "DISK=loop0", p.stdout + p.stderr


def test_claim_keeps_512g_cap_for_guessed_disks(tmp_path):
    p = _claim_resolve(tmp_path, with_medium=False)
    assert p.stdout.strip() == "NONE", p.stdout + p.stderr
