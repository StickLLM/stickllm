#!/usr/bin/env python3
"""StickLLM Update Admin — localhost-only helper for USB sign + publish.

Bind: 127.0.0.1 only. Never logs, prints, or returns seed/token bytes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HOST = "127.0.0.1"
PORT = 8765
ROOT = Path(__file__).resolve().parents[2]  # repo root (…/stickllm-v0812-int-wt)
STATIC = Path(__file__).resolve().parent / "static"
CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "StickLLM"
CONFIG_PATH = CONFIG_DIR / "update-admin.json"
DEFAULT_TOKEN = Path(r"C:\Users\peter\.stickllm-secrets\cloudflare-r2-token.txt")
PUBLIC_BASE = "https://updates.stickllm.com"
SEED_NAMES = ("update-signing-seed.bin", "seed.bin")

sys.path.insert(0, str(ROOT / "overlay" / "usr" / "local" / "lib"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import stickllm_ed25519 as ed  # noqa: E402
import stickllm_updater as updater  # noqa: E402


def fingerprint(pub: bytes) -> str:
    h = hashlib.sha256(pub).hexdigest().upper()
    return ":".join(h[i : i + 4] for i in range(0, 32, 4))


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(doc: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    tmp.replace(CONFIG_PATH)


def removable_drives() -> list[str]:
    if os.name != "nt":
        return []
    import ctypes

    out = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if mask & (1 << i):
            root = f"{chr(65 + i)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) == 2:
                out.append(root)
    return out


def find_seeds_on_drive(root: Path) -> list[Path]:
    hits: list[Path] = []
    try:
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.name in SEED_NAMES and p.stat().st_size == 32:
                hits.append(p)
            if len(hits) >= 20:
                break
    except OSError:
        pass
    return hits


def seed_info(seed_path: Path) -> dict:
    """Read seed from disk, return public metadata only. Seed never leaves this function as output."""
    raw = seed_path.read_bytes()
    if len(raw) != 32:
        raise ValueError("seed file must be exactly 32 bytes")
    pub = ed.public_key(raw)
    # wipe local reference promptly (best-effort)
    key_id_guess = "unknown"
    # sibling pubkey json if present
    for cand in (seed_path.parent / "update-pubkey.json", seed_path.parent.parent / "update-pubkey.json"):
        if cand.is_file():
            try:
                doc = json.loads(cand.read_text(encoding="utf-8"))
                if doc.get("public_key") == base64.b64encode(pub).decode():
                    key_id_guess = str(doc.get("key_id") or key_id_guess)
            except (OSError, ValueError):
                pass
    if key_id_guess == "unknown":
        # folder name stickllm-update-key-<id>
        parent = seed_path.parent.name
        if parent.startswith("stickllm-update-key-"):
            key_id_guess = parent[len("stickllm-update-key-") :]
        elif "lab" in str(seed_path).lower():
            key_id_guess = "lab-local"
        else:
            key_id_guess = "usb-key"
    info = {
        "path": str(seed_path),
        "key_id": key_id_guess,
        "fingerprint": fingerprint(pub),
        "public_key_b64": base64.b64encode(pub).decode(),
        "exists": True,
    }
    del raw
    return info


def json_response(handler: BaseHTTPRequestHandler, code: int, obj: dict) -> None:
    body = json.dumps(obj, indent=2).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def read_json(handler: BaseHTTPRequestHandler) -> dict:
    n = int(handler.headers.get("Content-Length") or 0)
    if n <= 0 or n > 2_000_000:
        return {}
    raw = handler.rfile.read(n)
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return {}


def fetch_manifest(channel: str) -> dict:
    url = f"{PUBLIC_BASE}/v1/{channel}/manifest.json"
    req = urllib.request.Request(url, headers={"User-Agent": "StickLLM-UpdateAdmin/1", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read(64 * 1024)
            doc = json.loads(raw.decode("utf-8"))
            payload = doc.get("payload") or {}
            return {
                "ok": True,
                "channel": channel,
                "http": getattr(resp, "status", 200),
                "version": payload.get("version"),
                "bytes": payload.get("os_image_bytes"),
                "sha256_prefix": str(payload.get("os_image_sha256") or "")[:16],
                "notes": payload.get("notes") or "",
                "url": url,
            }
    except urllib.error.HTTPError as exc:
        return {"ok": False, "channel": channel, "http": exc.code, "error": f"HTTP {exc.code}", "url": url}
    except Exception as exc:
        return {"ok": False, "channel": channel, "error": str(exc)[:160], "url": url}


def stick_status() -> dict:
    """Best-effort LAN probe of the lab stick (no secrets returned)."""
    host = load_config().get("stick_host") or "10.0.0.165"
    out: dict = {"host": host, "reachable": False}
    try:
        req = urllib.request.Request(
            f"http://{host}/api/health",
            headers={"User-Agent": "StickLLM-UpdateAdmin/1", "X-StickLLM-Client": "ui"},
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            # Do not forward ssh_password or similar fields
            raw = json.loads(resp.read(256_000).decode("utf-8", "replace"))
            out["reachable"] = True
            out["version"] = raw.get("version")
            out["vault"] = (raw.get("vault") or {}).get("status")
    except Exception as exc:
        out["error"] = type(exc).__name__
        return out
    # Best-effort: read public update-pubkey.json via Files API (pair may be required).
    try:
        req2 = urllib.request.Request(
            f"http://{host}/api/files/read?path=/usr/local/share/stickllm/update-pubkey.json",
            headers={"User-Agent": "StickLLM-UpdateAdmin/1", "X-StickLLM-Client": "ui"},
        )
        with urllib.request.urlopen(req2, timeout=4) as resp2:
            body = resp2.read(8192).decode("utf-8", "replace")
            doc = json.loads(body)
            pub_b64 = str(doc.get("public_key") or "")
            pub = base64.b64decode(pub_b64) if pub_b64 else b""
            out["pubkey"] = {
                "key_id": doc.get("key_id"),
                "fingerprint": fingerprint(pub) if len(pub) == 32 else "",
            }
    except urllib.error.HTTPError as exc:
        out["pubkey_error"] = f"HTTP {exc.code} (pair may be required)"
    except Exception as exc:
        out["pubkey_error"] = type(exc).__name__
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "StickLLMUpdateAdmin/1"

    def log_message(self, fmt: str, *args) -> None:
        # Never log request bodies (may contain paths; still avoid noise/secrets).
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _only_loopback(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1")

    def do_GET(self) -> None:
        if not self._only_loopback():
            self.send_error(403, "localhost only")
            return
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._static("index.html", "text/html; charset=utf-8")
            return
        if path == "/app.js":
            self._static("app.js", "text/javascript; charset=utf-8")
            return
        if path == "/style.css":
            self._static("style.css", "text/css; charset=utf-8")
            return
        if path == "/api/config":
            cfg = load_config()
            # Preferred local lab test bundle (Path L e2e) — tar file for "Existing tar".
            lab_tar = ROOT / "out" / "update-0.8.17-lab" / "StickLLM-os-0.8.17.tar"
            lab_bundle = ROOT / "out" / "update-0.8.17-lab"
            fixture_tar = ROOT / "out" / "update-admin-fixture" / "StickLLM-os-0.0.0-test.tar"
            defaults = {
                "existing_tar": str(lab_tar) if lab_tar.is_file() else "",
                "bundle_dir": str(lab_bundle) if lab_bundle.is_dir() else "",
                "fixture_tar": str(fixture_tar) if fixture_tar.is_file() else "",
                "out_dir": str(ROOT / "out" / "update-0.8.17-lab-resign"),
                "version": "0.8.17",
                "min_from": "0.8.16",
                "notes": "LAB TEST — resign via Update Admin",
                "note": (
                    "Use Existing tar (the .tar file), not a slot/squashfs path. "
                    "No separate next-version slot tree is present on this PC; "
                    "the Path L lab bundle tar is the file to sign."
                ),
            }
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "repo": str(ROOT),
                    "seed_path": cfg.get("seed_path") or "",
                    "stick_host": cfg.get("stick_host") or "10.0.0.165",
                    "default_token_exists": DEFAULT_TOKEN.is_file(),
                    "lab_pubkey": str(ROOT / "docs" / "update-pubkey.lab-2026-12.json"),
                    "prod_pubkey": str(ROOT / "docs" / "update-pubkey.prod-2026-12.json"),
                    "defaults": defaults,
                },
            )
            return
        if path == "/api/drives":
            drives = []
            for d in removable_drives():
                seeds = find_seeds_on_drive(Path(d))
                meta: dict = {}
                for p in seeds:
                    try:
                        info = seed_info(p)
                        meta[str(p)] = {
                            "key_id": info["key_id"],
                            "fingerprint": info["fingerprint"],
                        }
                    except Exception as exc:
                        meta[str(p)] = {"error": str(exc)[:120]}
                drives.append({"root": d, "seed_files": [str(p) for p in seeds], "seed_meta": meta})
            json_response(self, 200, {"ok": True, "drives": drives})
            return
        if path == "/api/seed-status":
            cfg = load_config()
            sp = Path(cfg.get("seed_path") or "")
            if not sp.is_file():
                json_response(self, 200, {"ok": True, "present": False, "message": "No seed path remembered, or the USB is not inserted."})
                return
            try:
                info = seed_info(sp)
                json_response(
                    self,
                    200,
                    {
                        "ok": True,
                        "present": True,
                        "path": info["path"],
                        "key_id": info["key_id"],
                        "fingerprint": info["fingerprint"],
                        # public_key_b64 is public; still useful for matching
                        "public_key_b64": info["public_key_b64"],
                    },
                )
            except Exception as exc:
                json_response(self, 200, {"ok": False, "present": False, "error": str(exc)[:200]})
            return
        if path == "/api/status":
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "lab": fetch_manifest("lab"),
                    "stable": fetch_manifest("stable"),
                    "stick": stick_status(),
                },
            )
            return
        self.send_error(404)

    def do_POST(self) -> None:
        if not self._only_loopback():
            self.send_error(403, "localhost only")
            return
        path = urlparse(self.path).path
        body = read_json(self)
        if path == "/api/remember-seed-path":
            p = Path(str(body.get("path") or "")).expanduser()
            if not p.is_file():
                json_response(self, 400, {"ok": False, "error": "That file does not exist. Insert the USB and pick the seed file."})
                return
            if p.stat().st_size != 32:
                json_response(self, 400, {"ok": False, "error": "Seed file must be exactly 32 bytes."})
                return
            cfg = load_config()
            cfg["seed_path"] = str(p.resolve())
            save_config(cfg)
            try:
                info = seed_info(p)
            except Exception as exc:
                json_response(self, 400, {"ok": False, "error": str(exc)[:200]})
                return
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "path": info["path"],
                    "key_id": info["key_id"],
                    "fingerprint": info["fingerprint"],
                    "public_key_b64": info["public_key_b64"],
                    "message": "Remembered seed path (path only — seed stays on the USB).",
                },
            )
            return
        if path == "/api/sign":
            self._sign(body)
            return
        if path == "/api/publish":
            self._publish(body)
            return
        self.send_error(404)

    def _static(self, name: str, ctype: str) -> None:
        p = STATIC / name
        if not p.is_file():
            self.send_error(404)
            return
        data = p.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _sign(self, body: dict) -> None:
        cfg = load_config()
        seed_path = Path(str(body.get("seed_path") or cfg.get("seed_path") or ""))
        if not seed_path.is_file():
            json_response(self, 400, {"ok": False, "error": "Insert the USB and remember the seed path first."})
            return
        version = str(body.get("version") or "").strip()
        channel = str(body.get("channel") or "lab").strip()
        if channel not in ("lab", "stable"):
            json_response(self, 400, {"ok": False, "error": "channel must be lab or stable"})
            return
        try:
            updater.version_tuple(version)
        except Exception:
            json_response(self, 400, {"ok": False, "error": "version must look like X.Y.Z"})
            return
        min_from = str(body.get("min_from") or "0.8.16").strip()
        notes = str(body.get("notes") or "")
        slot_dir = Path(str(body.get("slot_dir") or ""))
        existing_tar = Path(str(body.get("existing_tar") or ""))
        out_dir = Path(str(body.get("out_dir") or (ROOT / "out" / f"update-{version}-{channel}")))
        url = f"{PUBLIC_BASE}/v1/{channel}/StickLLM-os-{version}.tar"

        try:
            seed = seed_path.read_bytes()
            if len(seed) != 32:
                raise ValueError("seed must be 32 bytes")
            pub = ed.public_key(seed)
            info = seed_info(seed_path)

            if existing_tar.is_file():
                tar_path = existing_tar
                h = hashlib.sha256()
                with open(tar_path, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                payload = {
                    "version": version,
                    "os_image_url": url,
                    "os_image_sha256": h.hexdigest(),
                    "os_image_bytes": tar_path.stat().st_size,
                    "min_version_to_update_from": min_from,
                    "data_format": 1,
                }
                if notes:
                    payload["notes"] = notes
                doc = updater.sign_manifest(payload, seed)
                out_dir.mkdir(parents=True, exist_ok=True)
                dest_tar = out_dir / f"StickLLM-os-{version}.tar"
                if dest_tar.resolve() != tar_path.resolve():
                    dest_tar.write_bytes(tar_path.read_bytes())
                (out_dir / "manifest.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
            elif slot_dir.is_dir():
                import importlib.util

                spec = importlib.util.spec_from_file_location(
                    "make_update_bundle", ROOT / "scripts" / "make-update-bundle.py"
                )
                mod = importlib.util.module_from_spec(spec)
                assert spec.loader
                spec.loader.exec_module(mod)
                doc = mod.build(slot_dir, version, url, seed, out_dir, min_from, notes)
            else:
                json_response(
                    self,
                    400,
                    {
                        "ok": False,
                        "error": "Provide an existing StickLLM-os-*.tar path, or a slot directory with live/vmlinuz, initrd.img, filesystem.squashfs.",
                    },
                )
                return

            # verify with derived public key (never return seed)
            got = updater.verify_manifest(doc, pub)
            # also write a pubkey sidecar for publish step
            pub_doc = {
                "alg": "ed25519",
                "key_id": info["key_id"],
                "public_key": base64.b64encode(pub).decode(),
                "note": "Written by Update Admin after sign (public half only).",
            }
            pub_path = out_dir / "signing-pubkey.json"
            pub_path.write_text(json.dumps(pub_doc, indent=2) + "\n", encoding="utf-8")
            del seed
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "verify": "PASS",
                    "bundle_dir": str(out_dir),
                    "manifest": str(out_dir / "manifest.json"),
                    "tar": str(out_dir / f"StickLLM-os-{version}.tar"),
                    "pubkey_file": str(pub_path),
                    "key_id": info["key_id"],
                    "fingerprint": info["fingerprint"],
                    "payload": {
                        "version": got["version"],
                        "os_image_url": got["os_image_url"],
                        "os_image_sha256": got["os_image_sha256"],
                        "os_image_bytes": got["os_image_bytes"],
                        "min_version_to_update_from": got["min_version_to_update_from"],
                        "notes": got.get("notes") or "",
                    },
                },
            )
        except Exception as exc:
            json_response(self, 400, {"ok": False, "verify": "FAIL", "error": str(exc)[:300]})

    def _publish(self, body: dict) -> None:
        import importlib.util

        channel = str(body.get("channel") or "lab")
        confirm = str(body.get("confirm_stable") or "")
        bundle_dir = Path(str(body.get("bundle_dir") or ""))
        pubkey_file = Path(str(body.get("pubkey_file") or ""))
        token_file = Path(str(body.get("token_file") or DEFAULT_TOKEN))
        dry_run = bool(body.get("dry_run"))
        if channel == "stable":
            # Hard stop for this admin session unless explicitly confirmed —
            # still requires the magic phrase. Caller policy: no accidental stable.
            if confirm != "PUBLISH-STABLE":
                json_response(
                    self,
                    400,
                    {
                        "ok": False,
                        "error": "Stable publish requires typing PUBLISH-STABLE. Lab channel does not.",
                    },
                )
                return
        if not bundle_dir.is_dir():
            json_response(self, 400, {"ok": False, "error": "bundle_dir missing"})
            return
        if not pubkey_file.is_file():
            # fall back to sidecar from sign
            cand = bundle_dir / "signing-pubkey.json"
            if cand.is_file():
                pubkey_file = cand
            else:
                json_response(self, 400, {"ok": False, "error": "pubkey_file missing"})
                return
        if not token_file.is_file() and not dry_run:
            json_response(
                self,
                400,
                {"ok": False, "error": f"R2 token file not found at {token_file}"},
            )
            return
        spec = importlib.util.spec_from_file_location("publish_update", ROOT / "scripts" / "publish-update.py")
        pub_mod = importlib.util.module_from_spec(spec)
        assert spec.loader
        spec.loader.exec_module(pub_mod)
        try:
            plan = pub_mod.plan(bundle_dir, channel, pubkey_path=pubkey_file, confirm_stable=confirm)
        except Exception as exc:
            json_response(self, 400, {"ok": False, "error": str(exc)[:300]})
            return
        summary = {
            "channel": plan["channel"],
            "key_id": plan["key_id"],
            "version": plan["version"],
            "tar_key": plan["tar_key"],
            "manifest_key": plan["manifest_key"],
            "tar_bytes": plan["tar_bytes"],
        }
        if dry_run:
            json_response(self, 200, {"ok": True, "dry_run": True, "plan": summary})
            return
        try:
            client = pub_mod.r2_s3.R2Client(pub_mod.r2_s3.load_credentials(token_file), pub_mod.BUCKET)
            pub_mod.publish(plan, client)
        except Exception as exc:
            json_response(self, 400, {"ok": False, "error": f"NOT PUBLISHED: {exc}"[:300]})
            return
        verify = fetch_manifest(channel)
        json_response(self, 200, {"ok": True, "published": True, "plan": summary, "verify": verify})


def main() -> int:
    if not STATIC.is_dir():
        print(f"missing static dir: {STATIC}", file=sys.stderr)
        return 2
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}/"
    print(f"StickLLM Update Admin on {url} (localhost only)")
    print(f"Repo: {ROOT}")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
