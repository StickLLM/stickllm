"""First boot on the A/B image: grow Data, verify, check free space, then allow the Agent Zero load.

Order is enforced, not just hoped for:

    grow (restartable) -> verify -> free-space gate -> state files -> docker load

`stickllm-agent` refuses to load the image unless `require_ready()` passes, and the
gate is re-evaluated on every boot (the state is tied to the boot id). Nothing in
here formats a partition: Data and the vault are never `mkfs`'d.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

try:
    import stickllm_layout as layout
except ImportError:  # run from the source tree
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import stickllm_layout as layout

GIB = 1 << 30
DATA_MNT = Path(os.environ.get("STICKLLM_DATA_MNT", "/mnt/stickllm-data"))
STATE_DIR = Path(os.environ.get("STICKLLM_FIRSTBOOT_DIR", str(DATA_MNT / ".stickllm" / "firstboot")))
RUN_DIR = Path(os.environ.get("STICKLLM_RUN", "/run/stickllm"))
STATUS_PATH = Path(os.environ.get("STICKLLM_FIRSTBOOT_STATUS", str(RUN_DIR / "firstboot.json")))
MANIFEST_PATH = Path(
    os.environ.get("STICKLLM_RELEASE_MANIFEST", "/usr/local/share/stickllm/release-manifest.json")
)
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")
CMDLINE_PATH = Path("/proc/cmdline")

GROW_STATE = "data-grow.state"
GATE_STATE = "space-gate.state"
MAX_RETRIES = 3
GROW_STEPS = ("preflight", "fix_gpt", "grow_partition", "reread", "resize_fs", "verify")
SLACK_SECTORS = 2048  # 1 MiB of alignment slack at the end of the stick
MARGIN = 1.10
FIXED_MARGIN_BYTES = int(0.5 * GIB)
OS_HEADROOM_BYTES = 2 * GIB

Runner = Callable[..., "tuple[int, str]"]


class GrowError(RuntimeError):
    pass


def real_runner(argv: list[str], input: str | None = None, timeout: int = 900) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, input=input, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, str(exc)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


# ---- free-space gate ----------------------------------------------------------

def load_manifest(path: Path | None = None) -> dict:
    p = Path(path) if path else MANIFEST_PATH
    doc = json.loads(p.read_text(encoding="utf-8"))
    if int(doc.get("agent_zero_loaded_bytes", 0)) <= 0:
        raise ValueError("release manifest has no agent_zero_loaded_bytes")
    return doc


def required_free_bytes(manifest: dict) -> int:
    """ceil_to_0.1_GiB(A0_loaded * 1.10 + 0.5 GiB + 2 GiB + model_copy)."""
    raw = (
        int(manifest["agent_zero_loaded_bytes"]) * MARGIN
        + FIXED_MARGIN_BYTES
        + OS_HEADROOM_BYTES
        + int(manifest.get("model_copy_bytes", 0))
    )
    tenths = math.ceil(raw / GIB * 10 - 1e-9)
    return int(round(tenths * GIB / 10))


# A0PRE1: when Data already has a bindable seed matching the pin, skip the
# docker-load sized gate (~11.4 GiB) and only require writable headroom.
PREINSTALL_WRITABLE_BYTES = int(0.5 * GIB)
PREINSTALL_HEADROOM_BYTES = 2 * GIB
PREINSTALLED_PATH = Path(
    os.environ.get(
        "STICKLLM_A0_PREINSTALLED",
        str(DATA_MNT / "stickllm" / "agent-zero" / "PREINSTALLED.json"),
    )
)
DATA_A0_SEED_PATH = Path(
    os.environ.get(
        "STICKLLM_A0_DATA_SEED",
        str(DATA_MNT / "stickllm" / "a0-seed"),
    )
)


def preinstall_gate_required_bytes() -> int:
    raw = PREINSTALL_WRITABLE_BYTES + PREINSTALL_HEADROOM_BYTES
    tenths = math.ceil(raw / GIB * 10 - 1e-9)
    return int(round(tenths * GIB / 10))


def a0_data_seed_skips_load(data_mnt: Path | None = None) -> bool:
    """True when A0PRE1 Data seed is present and marked to skip docker load."""
    pre_path = PREINSTALLED_PATH
    seed_path = DATA_A0_SEED_PATH
    if data_mnt is not None:
        pre_path = Path(data_mnt) / "stickllm" / "agent-zero" / "PREINSTALLED.json"
        seed_path = Path(data_mnt) / "stickllm" / "a0-seed"
    try:
        doc = json.loads(pre_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(doc, dict):
        return False
    form = str(doc.get("form") or "")
    if form not in {"data-seed", "bindable-seed"}:
        return False
    if not doc.get("skips_docker_load"):
        return False
    if not (seed_path / "image").is_dir() or not (seed_path / "overlay2").is_dir():
        return False
    return True


def gib(n: int) -> float:
    return round(n / GIB, 1)


def space_gate(
    avail_bytes: int,
    manifest: dict,
    *,
    data_mnt: Path | None = None,
) -> dict:
    skip_load = a0_data_seed_skips_load(data_mnt)
    required = (
        preinstall_gate_required_bytes() if skip_load else required_free_bytes(manifest)
    )
    missing = max(0, required - int(avail_bytes))
    ok = missing == 0
    doc = {
        "ok": ok,
        "required_bytes": required,
        "avail_bytes": int(avail_bytes),
        "missing_bytes": missing,
        "required_gib": gib(required),
        "avail_gib": gib(int(avail_bytes)),
        "missing_gib": math.ceil(missing / GIB * 10) / 10 if missing else 0.0,
        "a0_preinstall_skip_load": skip_load,
    }
    if ok:
        doc["message"] = (
            "Enough free space for Agent Zero (pre-installed on Data)."
            if skip_load
            else "Enough free space for Agent Zero."
        )
    else:
        doc["message"] = (
            f"This stick is too small. Agent Zero needs {doc['required_gib']} GiB free after setup "
            f"and this stick has {doc['avail_gib']} GiB free ({doc['missing_gib']} GiB missing). "
            "A 64 GB stick is the minimum; 32 GB sticks are not supported. "
            "Nothing was installed or changed."
        )
    return doc


def parse_df_avail(text: str) -> int:
    for line in reversed([ln.strip() for ln in (text or "").splitlines() if ln.strip()]):
        if line.split()[0].isdigit():
            return int(line.split()[0])
    raise ValueError("cannot parse df output")


# ---- grow state machine -------------------------------------------------------

def find_data_partition(lsblk_doc: dict, boot_disk: str | None = None) -> dict:
    """The one STICKLLM-DATA partition, on the boot disk when that is known.

    A second StickLLM stick (or an SSD that once held one) plugged in must never
    be grown: only the disk the running system booted from is touched.
    """
    found = []

    def walk(nodes, disk=None):
        for n in nodes or []:
            if n.get("type") == "disk":
                walk(n.get("children"), n)
            elif n.get("type") == "part" and (n.get("label") or "") == layout.LABEL_DATA:
                found.append((n, disk))
    walk(lsblk_doc.get("blockdevices"))
    if boot_disk:
        found = [(p, d) for p, d in found if d is not None and (d.get("path") or f"/dev/{d['name']}") == boot_disk]
        if len(found) != 1:
            raise GrowError(f"expected one {layout.LABEL_DATA} partition on the boot disk {boot_disk}, found {len(found)}")
    if len(found) != 1:
        raise GrowError(f"expected exactly one {layout.LABEL_DATA} partition, found {len(found)}")
    part, disk = found[0]
    if disk is None:
        raise GrowError("data partition has no parent disk")
    return {
        "part": part.get("path") or f"/dev/{part['name']}",
        "disk": disk.get("path") or f"/dev/{disk['name']}",
        "partn": int(part.get("partn") or 0),
        "fstype": part.get("fstype") or "",
        "part_bytes": int(part.get("size") or 0),
        "disk_bytes": int(disk.get("size") or 0),
    }


def _sfdisk(run: Runner, disk: str) -> dict:
    rc, out = run(["sfdisk", "-J", disk])
    if rc != 0:
        raise GrowError(f"sfdisk -J failed: {out.strip()[-160:]}")
    return parse_sfdisk_json(out)


def _json_object(text: str, what: str) -> dict:
    start = (text or "").find("{")
    if start < 0:
        raise GrowError(f"{what} printed no JSON: {(text or '').strip()[-160:]}")
    try:
        doc, _ = json.JSONDecoder().raw_decode(text[start:])
    except ValueError as exc:
        raise GrowError(f"{what} output not understood: {exc}") from exc
    if not isinstance(doc, dict):
        raise GrowError(f"{what} gave no JSON object")
    return doc


def parse_sfdisk_json(text: str) -> dict:
    """The runner returns stdout+stderr; sfdisk prints warnings (e.g. "The backup GPT table is
    not on the end of the device") around the JSON on a stick that has not been grown yet."""
    doc = _json_object(text, "sfdisk -J")
    if "partitiontable" not in doc:
        raise GrowError("sfdisk -J gave no partitiontable")
    return doc


def _data_geometry(table_doc: dict, partn: int) -> tuple[int, int, int, bool]:
    table = table_doc["partitiontable"]
    parts = table.get("partitions") or []
    if not parts:
        raise GrowError("partition table is empty")
    mine = max(parts, key=lambda q: int(q["start"]))
    if not str(mine["node"]).endswith(str(partn)):
        raise GrowError("data partition is not the last partition; refusing to grow")
    lastlba = int(table.get("lastlba") or 0)
    start = int(mine["start"])
    size = int(mine["size"])
    return start, size, lastlba, True


def _disk_last_lba(disk_bytes: int) -> int:
    if disk_bytes < layout.SECTOR * 34:
        raise GrowError(f"disk is too small to hold a GPT backup header: {disk_bytes} bytes")
    return disk_bytes // layout.SECTOR - 34


class Grow:
    """Restartable grow with a persisted step and bounded retries."""

    def __init__(
        self,
        run: Runner = real_runner,
        state_dir: Path | None = None,
        max_retries: int = MAX_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.run = run
        self.dir = Path(state_dir) if state_dir else STATE_DIR
        self.max_retries = max_retries
        self.sleep = sleep
        self.doc: dict = {}

    @property
    def path(self) -> Path:
        return self.dir / "grow.json"

    def _load(self) -> dict:
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                return doc
        except (OSError, ValueError):
            pass
        return {"state": "pending", "step": GROW_STEPS[0], "retries": 0, "detail": ""}

    def _save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.doc, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def _boot_disk(self) -> str | None:
        """Disk holding the live medium (the booted OS slot), or None if unknown."""
        rc, out = self.run(["findmnt", "-n", "-o", "SOURCE", "/run/live/medium"])
        src = (out or "").strip().splitlines()[0].strip() if rc == 0 and (out or "").strip() else ""
        if not src.startswith("/dev/"):
            return None
        rc, out = self.run(["lsblk", "-ndo", "PKNAME", src])
        name = (out or "").strip().splitlines()[0].strip() if rc == 0 and (out or "").strip() else ""
        return f"/dev/{name}" if name else None

    def _step_preflight(self) -> None:
        boot_disk = self._boot_disk()
        rc, out = self.run(["lsblk", "-b", "-J", "-p", "-o", "NAME,PATH,SIZE,TYPE,LABEL,FSTYPE,PARTN"])
        if rc != 0:
            raise GrowError(f"lsblk failed: {out.strip()[-160:]}")
        info = find_data_partition(_json_object(out, "lsblk"), boot_disk)
        info["boot_disk"] = boot_disk or ""
        if info["fstype"] != "ext4":
            raise GrowError(f"data partition is {info['fstype'] or 'unformatted'}, not ext4")
        start, size, lastlba, _ = _data_geometry(_sfdisk(self.run, info["disk"]), info["partn"])
        real_lastlba = _disk_last_lba(info["disk_bytes"])
        self.doc.update(info)
        self.doc["before_end_sector"] = start + size - 1
        self.doc["last_lba"] = lastlba
        self.doc["real_last_lba"] = real_lastlba
        if real_lastlba - (start + size - 1) <= SLACK_SECTORS:
            self.doc["already_full"] = True
        else:
            self.doc["already_full"] = False
        self.doc["before_bytes"] = size * layout.SECTOR

    def _step_fix_gpt(self) -> None:
        disk = self.doc["disk"]
        rc, out = self.run(["sgdisk", "-e", disk])
        if rc == 127 or "not found" in out.lower():
            rc, out = self.run(["parted", "---pretend-input-tty", "-s", disk, "print"], input="Fix\n")
        if rc != 0:
            raise GrowError(f"could not move the GPT backup header: {out.strip()[-160:]}")

    def _step_grow_partition(self) -> None:
        rc, out = self.run(
            ["sfdisk", "--no-reread", "--force", "-N", str(self.doc["partn"]), self.doc["disk"]],
            input=", +\n",
        )
        if rc != 0:
            raise GrowError(f"sfdisk grow failed: {out.strip()[-160:]}")

    def _step_reread(self) -> None:
        rc, out = self.run(["partx", "-u", self.doc["disk"]])
        if rc != 0:
            self.run(["partprobe", self.doc["disk"]])
        self.run(["udevadm", "settle", "--timeout=10"])

    def _step_resize_fs(self) -> None:
        rc, out = self.run(["resize2fs", self.doc["part"]], timeout=3600)
        if rc != 0:
            raise GrowError(f"resize2fs failed: {out.strip()[-160:]}")

    def _step_verify(self) -> None:
        d = self.doc
        start, size, lastlba, _ = _data_geometry(_sfdisk(self.run, d["disk"]), d["partn"])
        end = start + size - 1
        if lastlba - end > SLACK_SECTORS:
            raise GrowError(f"partition ends {lastlba - end} sectors before the end of the stick")
        rc, out = self.run(["dumpe2fs", "-h", d["part"]])
        if rc != 0:
            raise GrowError(f"dumpe2fs failed: {out.strip()[-160:]}")
        blocks = bsize = 0
        for line in out.splitlines():
            if line.startswith("Block count:"):
                blocks = int(line.split(":", 1)[1])
            elif line.startswith("Block size:"):
                bsize = int(line.split(":", 1)[1])
        if not blocks or not bsize:
            raise GrowError("dumpe2fs gave no block count")
        fs_bytes = blocks * bsize
        part_bytes = size * layout.SECTOR
        if fs_bytes < part_bytes * 0.995 - 4 * layout.MIB:
            raise GrowError(f"filesystem is {fs_bytes} bytes, partition is {part_bytes}")
        d["after_bytes"] = part_bytes
        d["fs_bytes"] = fs_bytes
        d["after_end_sector"] = end

    def execute(self) -> dict:
        self.doc = self._load()
        if self.doc.get("state") == "failed" and self.doc.get("retries", 0) >= self.max_retries:
            return self.doc
        self.doc["state"] = "running"
        steps = list(GROW_STEPS)
        while True:
            step = self.doc.get("step") or steps[0]
            if step not in steps:
                step = steps[0]
            try:
                if step == "preflight":
                    self._step_preflight()
                    nxt = "verify" if self.doc.get("already_full") else "fix_gpt"
                else:
                    getattr(self, f"_step_{step}")()
                    nxt = steps[steps.index(step) + 1] if step != "verify" else None
            except (GrowError, ValueError, KeyError, TypeError, OSError) as exc:
                self.doc["retries"] = int(self.doc.get("retries", 0)) + 1
                self.doc["detail"] = str(exc)
                if self.doc["retries"] >= self.max_retries:
                    self.doc["state"] = "failed"
                    self._save()
                    return self.doc
                self._save()
                self.sleep(2)
                continue
            self.doc["detail"] = ""
            if nxt is None:
                self.doc["state"] = "verified"
                self.doc["step"] = "verify"
                self._save()
                return self.doc
            self.doc["step"] = nxt
            self._save()


# ---- orchestration + state files ---------------------------------------------

def boot_id() -> str:
    try:
        return BOOT_ID_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def write_status(doc: dict, path: Path | None = None) -> None:
    doc = dict(doc, updated=int(time.time()))
    _write(Path(path) if path else STATUS_PATH, json.dumps(doc, indent=2) + "\n")


def read_status(path: Path | None = None) -> dict:
    try:
        return json.loads(Path(path if path else STATUS_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "unknown"}


def run_firstboot(
    run: Runner = real_runner,
    manifest: dict | None = None,
    state_dir: Path | None = None,
    status_path: Path | None = None,
    cmdline: str | None = None,
    data_mnt: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    sdir = Path(state_dir) if state_dir else STATE_DIR
    mnt = Path(data_mnt) if data_mnt else DATA_MNT
    if cmdline is None:
        try:
            cmdline = CMDLINE_PATH.read_text(encoding="utf-8")
        except OSError:
            cmdline = ""
    if layout.layout_mode(cmdline) != "ab":
        doc = {"state": "na", "message": "Not the A/B image; nothing to grow."}
        write_status(doc, status_path)
        return doc
    for stale in (GROW_STATE, GATE_STATE):
        try:
            (sdir / stale).unlink()
        except OSError:
            pass
    write_status({"state": "growing", "message": "Expanding storage to the whole stick…"}, status_path)
    grow = Grow(run, sdir, sleep=sleep).execute()
    if grow["state"] != "verified":
        doc = {
            "state": "failed",
            "message": "Storage could not be expanded; Agent Zero not installed.",
            "detail": grow.get("detail", ""),
            "grow": _public_grow(grow),
        }
        write_status(doc, status_path)
        return doc
    _write(sdir / GROW_STATE, "verified\n")
    man = manifest if manifest is not None else load_manifest()
    rc, out = run(["df", "-B1", "--output=avail", str(mnt)])
    if rc != 0:
        doc = {
            "state": "failed",
            "message": "Free space could not be measured; Agent Zero not installed.",
            "detail": out.strip()[-160:],
            "grow": _public_grow(grow),
        }
        write_status(doc, status_path)
        return doc
    gate = space_gate(parse_df_avail(out), man, data_mnt=mnt)
    if not gate["ok"]:
        doc = {"state": "space_low", "message": gate["message"], "gate": gate, "grow": _public_grow(grow)}
        write_status(doc, status_path)
        return doc
    _write(sdir / GATE_STATE, f"ok\n{boot_id()}\n")
    doc = {"state": "ok", "message": gate["message"], "gate": gate, "grow": _public_grow(grow)}
    write_status(doc, status_path)
    return doc


def _public_grow(grow: dict) -> dict:
    return {k: grow.get(k) for k in ("state", "step", "retries", "before_bytes", "after_bytes", "fs_bytes")}


def require_ready(state_dir: Path | None = None, current_boot_id: str | None = None) -> tuple[bool, str]:
    """The only gate in front of the Agent Zero docker load."""
    sdir = Path(state_dir) if state_dir else STATE_DIR
    try:
        grow = (sdir / GROW_STATE).read_text(encoding="utf-8").split()
    except OSError:
        return False, "Data has not been verified as expanded yet"
    if not grow or grow[0] != "verified":
        return False, "Data expansion is not verified"
    try:
        gate = (sdir / GATE_STATE).read_text(encoding="utf-8").split()
    except OSError:
        return False, "free-space check has not passed"
    if not gate or gate[0] != "ok":
        return False, "free-space check did not pass"
    want = current_boot_id if current_boot_id is not None else boot_id()
    if len(gate) < 2 or gate[1] != want:
        return False, "free-space check is from an earlier boot"
    return True, "ready"


def publish_agent_status(doc: dict, run: Runner = real_runner) -> None:
    """Make the Apps page say why Agent Zero is not being installed (best effort)."""
    state = doc.get("state")
    if state not in ("space_low", "failed"):
        return
    argv = [
        sys.executable,
        "/usr/local/lib/stickllm_agent.py",
        "write-status",
        "--state",
        "low_space" if state == "space_low" else "error",
        "--low_space",
        "true" if state == "space_low" else "false",
        "--image_present",
        "false",
        "--message",
        str(doc.get("message") or ""),
    ]
    run(argv, timeout=30)


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "run":
        doc = run_firstboot()
        publish_agent_status(doc)
        print(json.dumps({"state": doc["state"], "message": doc["message"]}))
        return 0 if doc["state"] in ("ok", "na") else 3
    if cmd == "require-ready":
        if layout.layout_mode(CMDLINE_PATH.read_text(encoding="utf-8") if CMDLINE_PATH.exists() else "") != "ab":
            return 0
        ok, why = require_ready()
        if not ok:
            print(why, file=sys.stderr)
        return 0 if ok else 3
    if cmd == "status":
        print(json.dumps(read_status()))
        return 0
    if cmd == "gate":
        man = load_manifest()
        rc, out = real_runner(["df", "-B1", "--output=avail", str(DATA_MNT)])
        print(json.dumps(space_gate(parse_df_avail(out), man)))
        return 0 if rc == 0 else 1
    print("usage: stickllm_firstboot.py run|status|require-ready|gate", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
