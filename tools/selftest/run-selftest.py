#!/usr/bin/env python3
"""StickLLM new-stick self-test runner.

Reads NEW-STICK-SELFTEST.yaml, runs every check marked `automated: yes...` over an
existing SSH ControlMaster session from dealcheck, judges each one, prints a
PASS/FAIL/SKIP table and writes a JSON report (no secrets).

Read-only by design: checks that write, restart services, apply patches, need a
reboot or a person, or need a password are SKIPPED. It never asks for or stores a
password; it only uses the already-open master socket (ssh -o ControlMaster is
NOT started by this script; BatchMode=yes so it can never prompt).

Example (on dealcheck):
  python3 run-selftest.py --host 10.0.0.167 \\
     --control-path '~/.ssh/cm-kiosk-%r@%h' \\
     --known-hosts ~/.ssh/known_hosts_kiosk_test2 \\
     --yaml NEW-STICK-SELFTEST.yaml --json selftest-report.json

Destructive checks (SUDO-02, PATCH-01..13) run only with --destructive. They apply harmless
test patches to /usr/local/share/stickllm through stickllm-livepatch, roll them back and
check sha256. A check that cannot run because of permissions is reported BLOCKED (not FAIL
and not SKIP) with the reason. Without --destructive they are SKIPPED.
Since v0.8.24 every livepatch archive needs --sha256 and an Ed25519 .sig by the update key:
pass --sign-seed <seed file> (kept outside the repo; never printed or sent) so the runner
signs the test archives here and sends only archives + signatures. Without it the PATCH
checks are BLOCKED.

On the stick itself (hidden GRUB self-test entry, or a console): --local runs the commands
directly instead of over SSH; checks that need dealcheck are SKIPPED.

HARD RULE: never put a password or credential in this file, the YAML or the report.
"""
import argparse, json, os, re, shlex, subprocess, sys, time, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------- YAML loading
def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        try:
            import yaml
            return yaml.safe_load(f)
        except ImportError:
            import yamlite          # vendored tiny reader for this YAML's subset
            f.seek(0)
            return yamlite.safe_load(f)

# ---------------------------------------------------------------- skip policy
# id -> reason. Everything here is skipped even if the YAML says automated.
SKIP_IDS = {
    "PRE-01": "Windows image hash; not runnable over SSH",
    "PRE-02": "Windows flash log; not runnable over SSH",
    "SEC-05": "needs the password in memory; runner never handles credentials",
    "SEC-06": "needs the password in memory; runner never handles credentials",
    "SEC-08": "release-build check; this is a lab build",
    "LLM-05": "would restart llama on CPU",
}
DESTRUCTIVE_IDS = ["SUDO-02"] + ["PATCH-%02d" % i for i in range(1, 14)]
SKIP_PREFIX = {
    "PERS-": "reboot / persistence check",
    "MODE-": "boot-mode check needs a person at the stick",
    "APP-": "app check needs a person",
}

def skip_reason(c, destructive=False):
    cid = c["id"]
    if cid in DESTRUCTIVE_IDS:
        return None if destructive else "destructive check: run with --destructive"
    auto = str(c.get("automated", "")).strip().lower()
    if cid in SKIP_IDS:
        return SKIP_IDS[cid]
    for p, r in SKIP_PREFIX.items():
        if cid.startswith(p):
            return r
    if auto.startswith("no"):
        return "human check (automated: no)"
    if auto.startswith("partly"):
        return "partly automated: " + auto
    if "windows" in auto:
        return "Windows-only check"
    if not auto.startswith("yes"):
        return "not marked automated: " + auto
    return None

# ---------------------------------------------------------------- judging
def lines(out):
    return [l.strip() for l in out.splitlines() if l.strip()]

def env_lines(out):
    """key=value lines -> dict (first value wins)."""
    kv = {}
    for l in lines(out):
        k, sep, v = l.partition("=")
        if sep and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) and k not in kv:
            kv[k] = v.strip()
    return kv

def http_status_ok(out):
    return bool(lines(out)) and lines(out)[-1] == "200"

# Test-mode NOPASSWD allow-list written by stickllm-ssh-bootstrap (keep in step with _units).
SUDO_UNITS = ("stickllm-appagent", "stickllm-appagent-llm", "stickllm-control", "stickllm-ui",
              "stickllm-llama", "stickllm-kiosk", "stickllm-agent", "stickllm-files",
              "stickllm-filebrowser-quantum", "stickllm-kokoro", "stickllm-whisper", "stickllm-docs")
SUDO_ALLOWED = ({"/usr/bin/systemctl %s %s" % (v, u) for u in SUDO_UNITS for v in ("restart", "status")}
                | {"/usr/local/sbin/stickllm-livepatch"}
                | {"/usr/local/bin/stickllm-updater " + v for v in ("check", "install", "commit", "status")})


def sudo_rules(text):
    """Parse `sudo -n -l` output into (runas, tags, command) tuples; None if no rule list."""
    m = re.search(r"may run the following commands[^\n]*:\s*\n(.*)", text, re.S)
    if not m:
        return None
    body = " ".join(ln.strip() for ln in m.group(1).splitlines())
    parts = re.split(r"\(([^)]*)\)\s*", body)
    rules = []
    for i in range(1, len(parts) - 1, 2):
        runas, rest = parts[i].strip(), parts[i + 1]
        tags = []
        while True:
            t = re.match(r"([A-Z_]+):\s*", rest)
            if not t:
                break
            tags.append(t.group(1))
            rest = rest[t.end():]
        for cmd in rest.split(","):
            cmd = " ".join(cmd.split())
            if cmd:
                rules.append((runas, tags, cmd))
    return rules


def sudo_violations(rules):
    bad = []
    for runas, _tags, cmd in rules:
        user, _, group = runas.partition(":")
        if user.strip() != "root" or group.strip() not in ("", "root"):
            bad.append("(%s) %s" % (runas, cmd))
        elif cmd not in SUDO_ALLOWED and cmd.replace(".service", "") not in SUDO_ALLOWED:
            bad.append(cmd)
    return bad


def judge(cid, rc, out, err, ctx):
    """Return (result, note). result in PASS / FAIL / SKIP."""
    o = out.strip()
    L = lines(out)
    last = L[-1] if L else ""
    j = lambda ok, note="": ("PASS" if ok else "FAIL", note)

    if cid == "BOOT-02": return j(rc == 0 and "stickllm.ssh" in o)
    if cid in ("BOOT-03", "BOOT-04"):
        return j(rc == 0 and bool(ctx["version"]) and last.lstrip("v") == ctx["version"], "expected " + (ctx["version"] or "?"))
    if cid == "BOOT-06": return j(o == "0" or o == "")   # grep -c exits 1 when the count is 0
    if cid == "BOOT-07":
        if not L or L[0] == "NOJOURNAL": return ("FAIL", "journal not readable by the test user")
        cyc = L[0]; ntp = L[1] if len(L) > 1 else "ntp-unknown"
        return j(cyc == "0" and ntp == "yes", "ordering cycles=%s ntp=%s" % (cyc, ntp))
    if cid == "BOOT-08":
        m = re.search(r"phase=ui-painted up=([\d.]+)", o)
        if not m: return ("FAIL", "no ui-painted mark in kiosk.log")
        up = float(m.group(1))
        return j(up < 60, "kernel -> UI painted %.1f s" % up)
    if cid == "UI-01":
        rows = re.findall(r"MCFG_LAYOUT (\{.*?\})(?=\s|$)", o)
        if not rows: return ("FAIL", "no layout probe output (chromium headless did not run the page)")
        bad = []
        for raw in rows:
            try: d = json.loads(raw)
            except ValueError: bad.append("unreadable probe"); continue
            size = "%sx%s" % (d.get("vw"), d.get("vh"))
            if d.get("overflow_y") not in ("auto", "scroll"): bad.append(size + " body does not scroll")
            if not d.get("hd_above_bd"): bad.append(size + " header beside the body")
            if not d.get("actions_visible"): bad.append(size + " Save/Test/Reset hidden")
            if d.get("modal_h", 0) > 0.9 * d.get("vh", 0) + 2 and d.get("vw", 0) > 560: bad.append(size + " card taller than 90vh")
            if d.get("vw", 0) > 760 and not (630 <= d.get("modal_w", 0) <= 722): bad.append(size + " width %s" % d.get("modal_w"))
            if d.get("bd_scroll", 0) > d.get("bd_client", 0) + 1:
                sb = d.get("scrollbar_w", 0)
                # Headless Chromium hides all scrollbars (sb 0); then the card's CSS width counts.
                if sb < 8 and not (sb == 0 and d.get("scrollbar_css_px", 0) >= 8):
                    bad.append(size + " no visible scrollbar")
        if len(rows) < 2: bad.append("only %d of 2 sizes measured" % len(rows))
        note = "%d sizes OK" % len(rows)
        if not bad and all(json.loads(x).get("scrollbar_w", 0) == 0 for x in rows):
            note += " (scrollbar from CSS: headless draws none; check UI-02 by eye)"
        return j(not bad, "; ".join(bad) if bad else note)
    if cid == "KIOSK-07":
        if not L or L[0] == "NOLOG": return ("FAIL", "chromium-kiosk.log not readable")
        gpu = L[0]; sw = L[1] if len(L) > 1 else "0"
        return j(gpu == "0" and sw == "0", "gpu-errors=%s sw-gl-fallback=%s" % (gpu, sw))
    if cid == "HW-01": return j("avx2" in o.split())
    if cid == "HW-02":
        m = re.search(r"([\d.]+) GB", o); return j(bool(m) and float(m.group(1)) >= 16)
    if cid == "HW-03": return j(bool(re.search(r"nvidia|amd|intel|ati", o, re.I)))
    if cid == "HW-04":
        if re.search(r"couldn't communicate|not found|command not found", o + err, re.I) or rc != 0:
            return ("SKIP", "no NVIDIA GPU/driver on this box")
        return j(bool(o))
    if cid == "HW-10":
        kv = env_lines(out)
        pin_drv, man_drv = kv.get("nvidia_driver_version", ""), kv.get("man_driver", "")
        if not man_drv: return ("FAIL", "no /etc/stickllm/build-manifest.json nvidia record (baked before the driver gate?)")
        if "NO_NVIDIA_GPU" in o:
            return ("SKIP", "no NVIDIA GPU/driver on this box (manifest driver %s)" % man_drv)
        smi_drv, smi_cuda, man_api = kv.get("smi_driver", ""), kv.get("smi_cuda", ""), kv.get("man_cuda_api", "")
        bad = []
        if smi_drv != man_drv: bad.append("nvidia-smi driver %s != manifest %s" % (smi_drv or "?", man_drv))
        if pin_drv != man_drv: bad.append("pin.env driver %s != manifest %s" % (pin_drv or "?", man_drv))
        if smi_cuda != man_api: bad.append("nvidia-smi CUDA %s != manifest %s" % (smi_cuda or "?", man_api or "?"))
        return j(not bad, "; ".join(bad) if bad else "driver %s CUDA %s" % (smi_drv, smi_cuda))
    if cid == "HW-11":
        kv = env_lines(out)
        man_rt = kv.get("man_cuda_rt", "")
        if not man_rt: return ("FAIL", "no /etc/stickllm/build-manifest.json nvidia record (baked before the driver gate?)")
        major = man_rt.split(".")[0]
        libs = [l for l in L if l.startswith("libcudart.so.")]
        bad = []
        if not any(l.startswith("libcudart.so.%s." % major) or l == "libcudart.so.%s" % major for l in libs):
            bad.append("no libcudart.so.%s in /opt/stickllm/lib" % major)
        old = [l for l in libs if not (l.startswith("libcudart.so.%s." % major) or l == "libcudart.so.%s" % major)]
        if old: bad.append("other CUDA runtime shipped: " + ", ".join(old))
        if kv.get("cuda_runtime_version", "") != man_rt:
            bad.append("stamp/pin.env CUDA %s != manifest %s" % (kv.get("cuda_runtime_version") or "?", man_rt))
        stamps = [l.split("=", 1)[1] for l in L if l.startswith("cuda_runtime_version=")]
        if len(set(stamps)) > 1: bad.append("cuda-runtime.env and pin.env disagree: " + " vs ".join(stamps))
        return j(not bad, "; ".join(bad) if bad else "CUDA runtime %s (%s)" % (man_rt, kv.get("libcudart", "?")))
    if cid == "HW-05": return j(bool(re.search(r"Vulkan\d|CUDA\d", o)))
    if cid == "HW-06": return j(bool(re.search(r"--device (Vulkan|CUDA)\d", o)))
    if cid == "HW-07": return j("STICKLLM-OSA" in o and "STICKLLM-DATA" in o)
    if cid == "HW-08": return j(rc == 0 and "/mnt/stickllm-data" in o)
    if cid == "VAULT-01": return j(rc == 0 and last == "VAULTS_OK")
    if cid == "VAULT-02": return j(last == "rc=1" and len(L) == 1, "files still read a passcode from env: " + " ".join(L[:-1]) if len(L) > 1 else "")
    if cid in ("VAULT-04", "VAULT-05"):
        try:
            doc = json.loads(last)
        except ValueError:
            return j(False, "no JSON from stickllm-vaults verify-keys")
        vols = [v for v in doc.get("volumes") or [] if v.get("name") != "usb-settings"]
        bad = [v.get("name") for v in doc.get("volumes") or []
               if v.get("recovery") is False or v.get("passcode") is False]
        ok = bool(doc.get("ok")) and bool(doc.get("checked_recovery")) and bool(vols) and not bad
        if cid == "VAULT-05":
            ok = ok and bool(doc.get("checked_passcode")) and not doc.get("missing")
        return j(ok, "does not open: " + " ".join(map(str, bad)) if bad else "")
    if cid == "VAULT-07":
        if "UNREADABLE" in L:
            return ("FAIL", "vault-meta is not readable by the test user; run as root")
        weak = [l.split(" ", 1)[1] for l in L if l.startswith("WEAK ")]
        if weak:
            return ("FAIL", "plain-text vault key on DATA (run Settings > Vault > Secure my vaults): " + " ".join(weak))
        return j(last == "VKEY2_DONE", "check did not finish")
    if cid == "DATA-01":
        m = re.search(r"data=(\S+) boot=(\S+) tail_free_sectors=(-?\d+)", o)
        if not m: return ("FAIL", "could not locate STICKLLM-DATA or the boot disk")
        return j(m.group(1) == m.group(2) and int(m.group(3)) < 2097152,
                 "data=%s boot=%s unused tail %.2f GiB" % (m.group(1), m.group(2), int(m.group(3)) / 2097152))
    if cid == "NET-01": return j(bool(re.search(r"inet \d+\.\d+\.\d+\.\d+", o)))
    if cid == "NET-02": return j(bool(re.search(r"(ethernet|wifi):connected", o)))
    if cid == "NET-03": return j(rc == 0 and "SSH_OK" in o)
    if cid == "NET-04": return j(last == "200")
    if cid == "SVC-01": return j("stickllm-" in o)
    if cid in ("SVC-02", "SVC-04", "SVC-05", "SVC-08"): return j(last == "active")
    if cid == "SVC-03": return j(last == "200")
    if cid == "SVC-06": return j('"status"' in o and '"ok"' in o)
    if cid == "SVC-07":
        p = last.split(); return j(len(p) >= 3 and p[0] == "ok" and p[1] == "True" and p[2] in ("cuda", "vulkan", "cpu"))
    if cid == "SVC-09": return j(last == "200")   # /health; the bare / path is 404 even when the app agent is up
    if cid in ("SVC-10", "SVC-11"): return j(len(L) >= 2 and L[0] == "active" and L[-1].isdigit() and int(L[-1]) >= 1)
    if cid == "SVC-12":
        if '"not_installed"' in o: return ("SKIP", "Office add-on not installed")
        return j('"ok"' in o)
    if cid == "SVC-13":
        if not o: return ("SKIP", "Node-RED add-on not installed")
        return ("PASS", "")
    if cid == "LLM-01": return j('"models"' in o)
    if cid == "LLM-02": return j(bool(re.search(r"STICKLLM_BACKEND=(cuda|vulkan|cpu)", o)))
    if cid == "LLM-03":
        try:
            d = json.loads(o); c = d["choices"][0]["message"].get("content") or ""
            return j(bool(c.strip()), "reply=" + repr(c[:40]))
        except Exception:
            return ("FAIL", "no JSON reply")
    if cid == "LLM-04":
        if re.search(r"llama-server-vulkan|--device Vulkan", o) or "Vulkan" in o: return ("PASS", "")
        m = re.search(r"(\d+)\s*MiB", o)
        return j(bool(m) and int(m.group(1)) > 0)
    if cid == "KIOSK-01": return j(last == "200")
    if cid == "KIOSK-02": return j(rc == 0 and bool(re.match(r"\d{4}-\d\d-\d\dT", last)))
    if cid == "KIOSK-04":
        try:
            d = json.loads(o); return j(d.get("ok") is True and d.get("state") == "running")
        except Exception: return ("FAIL", "no JSON")
    if cid == "KIOSK-06":
        if rc != 0: return ("FAIL", "command failed rc=%d" % rc)
        return j(not re.search(r"\berror\b|monitor stopped", o, re.I))
    if cid == "SUDO-01": return j(rc == 0 and "-r--r-----" in o and "root root" in o)
    if cid == "SUDO-03":
        m = re.search(r"rc=(\d+)", o)
        if "a password is required" in o + err or "not allowed" in o + err: return ("FAIL", "sudo refused (known fix-list item 1)")
        return j(bool(m) and m.group(1) in ("0", "3"))
    if cid == "SUDO-09":
        m = re.search(r"rc=(\d+)", o); return j(bool(L) and L[0] == "0" and bool(m) and m.group(1) != "0")
    if cid in ("SUDO-04", "SUDO-05", "SUDO-08"):
        m = re.search(r"rc=(\d+)", o); return j(bool(m) and m.group(1) != "0")
    if cid == "SUDO-06":
        if "a password is required" in o + err: return ("FAIL", "sudo -n -l refused: no allow-list for the SSH user (known fix-list item 1)")
        rules = sudo_rules(o)
        if not rules: return ("FAIL", "no sudo rule list in sudo -n -l output")
        bad = sudo_violations(rules)
        if bad: return ("FAIL", "outside the allow-list: " + "; ".join(bad[:5]))
        return ("PASS", "%d allowed commands, nothing else" % len(rules))
    if cid == "SEC-04":
        codes = re.findall(r" (\d{3})$", o, re.M)
        return j(len(codes) >= 1 and all(c in ("403", "404") for c in codes))
    if cid == "SEC-07":
        if "may not view" in o + err: return ("SKIP", "needs root")
        p = o.split(); return j(len(p) >= 2 and p[1] in ("L", "NP"))
    if cid == "KERN-01":
        absent = re.findall(r"absent:(\S+)", o)
        pres = re.findall(r"present:(\S+)", o)
        if not pres and not absent: return ("FAIL", "no output")
        return j(not absent, ("missing: " + ", ".join(absent)) if absent else "all present")
    if cid == "KERN-02": return j("mitigations=off" not in o and "OK" in o)
    if cid == "KERN-03":
        return j(o.splitlines()[0:1] == ["0"] and "llama_ok=True" in o, o.replace("\n", " "))
    if cid == "HW-09":
        m = re.search(r"speed=(\d+)", o)
        return j(bool(m) and int(m.group(1)) >= 5000, ("stick link " + m.group(1) + "M") if m else "speed not found")
    return ("SKIP", "no judge rule for this check")

# ---------------------------------------------------------------- command overrides
# Runner-side rewrites of YAML commands that don't work on the stick (read-only replacements).
CMD_OVERRIDE = {
    "LLM-03": "curl -s --max-time 120 http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' -d '{\"messages\":[{\"role\":\"user\",\"content\":\"Reply with the single word: pong\"}],\"max_tokens\":256}'",
    "LLM-04": "ps -eo args | grep -E '^[a-z/]*llama-server' | grep -o -- '--device [A-Za-z0-9]*' | head -1",
    "HW-09": "d=$(readlink -f /sys/block/sda); u=$(echo \"$d\" | sed -E 's#(.*/usb[0-9]+/[0-9]+-[0-9]+).*#\\1#'); echo \"stick_dev=$(basename $u) speed=$(cat $u/speed)\"",
    "SVC-09": "curl -s -o /dev/null -w '%{http_code}\\n' --max-time 5 http://127.0.0.1:8795/health",
    "KIOSK-06": "curl -s http://127.0.0.1/api/agent/status | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d[\"state\"], d.get(\"message\"))'",
}

def strip_comment(cmd):
    # remove a trailing '   # ...' comment that is outside quotes
    m = re.search(r"\s+#\s", cmd)
    if not m: return cmd
    head = cmd[:m.start()]
    if head.count("'") % 2 == 0 and head.count('"') % 2 == 0:
        return head
    return cmd

# ---------------------------------------------------------------- signed test archives
SIG_KIND = "stickllm-livepatch-v1"

def _lib():
    lib = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "overlay", "usr", "local", "lib"))
    for cand in (lib, "/usr/local/lib"):
        if os.path.isfile(os.path.join(cand, "stickllm_ed25519.py")) and cand not in sys.path:
            sys.path.insert(0, cand)
    import stickllm_ed25519
    return stickllm_ed25519

def _tgz(members):
    import io, tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in members:
            info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o644; info.mtime = 0
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()

def _sig(data, name, seed):
    import base64, hashlib
    ed = _lib()
    payload = {"kind": SIG_KIND, "sha256": hashlib.sha256(data).hexdigest(), "archive": name}
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return (json.dumps({"payload": payload, "sig": base64.b64encode(ed.sign(seed, canon)).decode("ascii")}) + "\n").encode()

def build_prebuilt(seed):
    """Shell function `prebuilt` that writes the signed test archives into $DIR."""
    import base64
    S = "usr/local/share/stickllm/"
    arcs = {
        "p1": [(S + "selftest-smoke.txt", b"selftest\n"), (S + "selftest-replace.txt", b"v1\n")],
        "p2": [(S + "selftest-replace.txt", b"v2\n")],
        "p3": [(S + "selftest-replace.txt", b"v3\n")],
        "badout": [("etc/hostname", b"x\n")],
        "dotdot": [(S + "../../../../etc/selftest-x", b"x\n")],
        "broken": [(S + "zz-broken.py", b"def (\n")],
        "mixed": [(S + "selftest-a-good.txt", b"partial\n"), (S + "zz-broken.py", b"def (\n")],
        "badsig": [(S + "selftest-integrity.txt", b"wrong key\n")],
        "nosig": [(S + "selftest-integrity.txt", b"unsigned\n")],
    }
    files = {}
    for name, members in arcs.items():
        data = _tgz(members)
        files[name + ".tgz"] = data
        if name == "badsig":
            files[name + ".tgz.sig"] = _sig(data, name + ".tgz", os.urandom(32))  # throwaway key, never stored
        elif name != "nosig":
            files[name + ".tgz.sig"] = _sig(data, name + ".tgz", seed)
    files["tampered.tgz"] = _tgz([(S + "selftest-integrity.txt", b"tampered\n")])
    files["tampered.tgz.sig"] = files["p1.tgz.sig"]   # signature of a different archive
    out = ["prebuilt(){"]
    for fn, data in files.items():
        out.append("base64 -d > \"$DIR/%s\" <<'B64'" % fn)
        out.append(base64.b64encode(data).decode("ascii"))
        out.append("B64")
    out.append("}")
    return "\n".join(out) + "\n"

class Local:
    """Run checks on this machine (the stick itself)."""
    def __init__(self, a):
        self.a = a; self.base = []; self.target = "localhost"

    def run_kiosk(self, cmd, timeout):
        # As root on the stick, run as the SSH user so sudo/permission checks mean the same as over SSH.
        pre = []
        user = getattr(self.a, "as_user", "")
        if user and hasattr(os, "geteuid") and os.geteuid() == 0:
            import pwd
            try:
                pwd.getpwnam(user); pre = ["runuser", "-u", user, "--"]
            except KeyError:
                pass
        try:
            p = subprocess.run(pre + ["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout, cwd="/")
            return p.returncode, p.stdout, p.stderr, False
        except subprocess.TimeoutExpired:
            return 124, "", "timeout", True

    run_local = run_kiosk

    def master_alive(self):
        return True, "local"

class SSH:
    def __init__(self, a):
        self.a = a
        self.base = ["ssh", "-o", "BatchMode=yes", "-o", "ControlMaster=no",
                     "-o", "ControlPath=" + os.path.expanduser(a.control_path)]
        if a.known_hosts:
            self.base += ["-o", "UserKnownHostsFile=" + os.path.expanduser(a.known_hosts)]
        self.target = f"{a.user}@{a.host}"

    def run_kiosk(self, cmd, timeout):
        try:
            p = subprocess.run(self.base + [self.target, "bash -c " + shlex.quote(cmd)],
                               capture_output=True, text=True, timeout=timeout)
            return p.returncode, p.stdout, p.stderr, False
        except subprocess.TimeoutExpired as e:
            return 124, (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""), \
                   (e.stderr or b"").decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or ""), True

    def run_local(self, cmd, timeout):
        try:
            p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout)
            return p.returncode, p.stdout, p.stderr, False
        except subprocess.TimeoutExpired:
            return 124, "", "timeout", True

    def master_alive(self):
        rc, o, e, t = self.run_kiosk("echo MASTER_OK", 15)
        return rc == 0 and "MASTER_OK" in o, (e or o).strip()

def run_suite(ssh, a):
    """Pipe patch_suite.sh to the kiosk (bash -s). Returns (rc, stdout, stderr). Nothing is stored remotely."""
    if not os.path.isfile(a.suite):
        return 127, "", "suite file not found: " + a.suite
    with open(a.suite, encoding="utf-8") as f:
        body = f.read()
    if getattr(a, "sign_seed", ""):
        with open(os.path.expanduser(a.sign_seed), "rb") as f:
            seed = f.read()
        if len(seed) != 32:
            return 2, "", "--sign-seed must point at a 32-byte seed file"
        lines_ = body.split("\n")
        body = "\n".join(lines_[:1] + [build_prebuilt(seed)] + lines_[1:])
    try:
        p = subprocess.run(ssh.base + [ssh.target, "bash -s"], input=body, capture_output=True, text=True,
                           timeout=max(180, a.timeout * 8))
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "suite timeout"

def clean(s, limit=400):
    s = re.sub(r"[ \t]+", " ", s).strip()
    return s if len(s) <= limit else s[:limit] + " ...[cut]"

def expected_version(a, here):
    """BOOT-03/04 target: --expect-version, the EXPECTED_VERSION the build baked next to
    this runner, or the repo checkout's overlay stickllm.json."""
    if a.expect_version:
        return a.expect_version.strip().lstrip("v")
    baked = os.path.join(here, "EXPECTED_VERSION")
    if os.path.exists(baked):
        with open(baked, encoding="utf-8") as f:
            v = f.read().strip().lstrip("v")
        if v:
            return v
    repo = os.path.join(here, "..", "..", "overlay", "opt", "stickllm", "ui", "stickllm.json")
    if os.path.exists(repo):
        try:
            with open(repo, encoding="utf-8") as f:
                return str(json.load(f).get("version", "")).lstrip("v")
        except (OSError, ValueError):
            pass
    return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="10.0.0.167")
    ap.add_argument("--user", default="stickllm-test")
    ap.add_argument("--control-path", default="~/.ssh/cm-kiosk-%r@%h")
    ap.add_argument("--known-hosts", default="~/.ssh/known_hosts_kiosk_test2")
    here = os.path.dirname(os.path.abspath(__file__))
    yaml_default = next((p for p in (os.path.join(here, "NEW-STICK-SELFTEST.yaml"),
                                     os.path.join(here, "..", "..", "docs", "NEW-STICK-SELFTEST.yaml"))
                         if os.path.exists(p)), os.path.join(here, "..", "..", "docs", "NEW-STICK-SELFTEST.yaml"))
    ap.add_argument("--yaml", default=os.path.normpath(yaml_default))
    ap.add_argument("--json", default="selftest-report.json")
    ap.add_argument("--timeout", type=float, default=30, help="per-check timeout in seconds")
    ap.add_argument("--destructive", action="store_true",
                    help="also run the destructive checks (SUDO-02, PATCH-01..13): applies and rolls back test patches on the stick")
    ap.add_argument("--suite", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "patch_suite.sh"),
                    help="path of patch_suite.sh (used with --destructive)")
    ap.add_argument("--sign-seed", default="", help="32-byte update signing seed file used to sign the test archives (with --destructive)")
    ap.add_argument("--local", action="store_true", help="run on the stick itself (no SSH); dealcheck checks are skipped")
    ap.add_argument("--as-user", default="stickllm-test", help="with --local as root: run each check as this user (default stickllm-test)")
    ap.add_argument("--only", default="", help="comma list of check ids to run")
    ap.add_argument("--expect-version", default="", help="version BOOT-03/04 must match (default: the build's EXPECTED_VERSION or the repo's stickllm.json)")
    a = ap.parse_args()
    if a.local and a.destructive:
        print("--destructive is not allowed with --local"); sys.exit(2)

    doc = load_yaml(a.yaml)
    checks = doc["checks"]
    ssh = Local(a) if a.local else SSH(a)
    ok, msg = ssh.master_alive()
    if not ok:
        print("SSH master not usable, stopping (no password will be tried):", msg)
        sys.exit(2)

    # version + context from the stick
    rc, o, e, t = ssh.run_kiosk("cat /opt/stickllm/ui/stickllm.json", 15)
    try: info = json.loads(o)
    except Exception: info = {}
    stick_ver = str(info.get("version", "")).lstrip("v")
    ctx = {"version": expected_version(a, here) or stick_ver, "stick_version": stick_ver}

    # extra read-only check not in the YAML: USB link speed of the boot stick
    extra = {"id": "HW-09", "title": "Boot stick USB link speed (USB 3 = >=5000M)", "automated": "yes",
             "cmd": CMD_OVERRIDE["HW-09"], "expect": "speed >= 5000"}

    results = []
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    all_checks = list(checks)
    if not any(c["id"] == "HW-09" for c in all_checks):
        idx = max(i for i, c in enumerate(all_checks) if c["id"].startswith("HW-")) + 1
        all_checks.insert(idx, extra)

    t_start = time.time()
    for c in all_checks:
        cid = c["id"]
        if only and cid not in only: continue
        row = {"id": cid, "title": c.get("title", ""), "severity": c.get("severity", "")}
        why = skip_reason(c, a.destructive)
        if why:
            row.update(result="SKIP", reason=why); results.append(row); continue
        if cid in DESTRUCTIVE_IDS:
            row.update(result="SKIP", reason="runs in the destructive suite"); results.append(row); continue
        cmd = CMD_OVERRIDE.get(cid, strip_comment(c.get("cmd", "")))
        local = "from dealcheck" in str(c.get("automated", "")).lower() or cmd.startswith("From dealcheck")
        if cmd.startswith("From dealcheck:"):
            cmd = cmd[len("From dealcheck:"):].strip()
        if a.local and (local or cid in ("NET-03", "SEC-04")):
            row.update(result="SKIP", reason="needs dealcheck (runs over SSH)"); results.append(row); continue
        if cid == "NET-03":
            local = True
            cmd = " ".join(shlex.quote(x) for x in ssh.base + ["-o", "ConnectTimeout=10"]) + " " + ssh.target + " 'echo SSH_OK'"
        # host substitution: YAML is written for the old lab IP
        cmd = cmd.replace("10.0.0.165", a.host) if local or cid == "SEC-04" else cmd
        tmo = a.timeout * (4 if cid == "LLM-03" else 1)
        t0 = time.time()
        rc, out, err, timed = (ssh.run_local if local else ssh.run_kiosk)(cmd, tmo)
        if rc == 255 and "MASTER_OK" not in out:
            alive, m = ssh.master_alive()
            if not alive:
                print("SSH master died during", cid, "- stopping.", m); break
        res, note = ("SKIP", "timeout after %.0fs" % tmo) if timed else judge(cid, rc, out, err, ctx)
        if timed: res = "FAIL"; note = "timeout after %.0fs" % tmo
        row.update(result=res, rc=rc, seconds=round(time.time() - t0, 2), where="dealcheck" if local else "kiosk",
                   cmd=cmd, observed=clean(out + (("\n[stderr] " + err) if err.strip() else "")), note=note)
        results.append(row)

    if a.destructive:
        suite_rc, suite_out, suite_err = run_suite(ssh, a)
        byid = {r["id"]: r for r in results}
        seen = set()
        for line in suite_out.splitlines():
            m = re.match(r"RESULT (\S+) (PASS|FAIL|BLOCKED|SKIP) ?(.*)", line.strip())
            if not m: continue
            cid, res, note = m.groups(); seen.add(cid)
            row = byid.get(cid)
            if row is None:
                row = {"id": cid, "title": "", "severity": ""}; results.append(row); byid[cid] = row
            row.pop("reason", None)
            row.update(result=res, note=note, where="kiosk (destructive suite)")
        for cid in DESTRUCTIVE_IDS:
            if cid in byid and cid not in seen and byid[cid]["result"] == "SKIP" and byid[cid].get("reason") == "runs in the destructive suite":
                byid[cid]["reason"] = "suite did not report this check (rc=%s) %s" % (suite_rc, clean(suite_err, 120))
    counts = {k: sum(1 for r in results if r["result"] == k) for k in ("PASS", "FAIL", "BLOCKED", "SKIP")}
    report = {
        "tool": "run-selftest.py", "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "host": a.host, "user": a.user, "stick_info": {k: info.get(k) for k in ("version", "commit", "profile", "mode")},
        "counts": counts, "total": len(results), "elapsed_s": round(time.time() - t_start, 1), "results": results,
    }
    with open(a.json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)

    w = max(len(r["id"]) for r in results) + 1
    print(f"{'ID':<{w}} {'RESULT':<6} {'SECS':>6}  NOTE / OBSERVED")
    for r in results:
        txt = r.get("reason") or r.get("note") or ""
        obs = (r.get("observed") or "").replace("\n", " | ")
        if not txt and obs: txt = obs
        elif obs and r["result"] == "FAIL": txt += " :: " + obs
        print(f"{r['id']:<{w}} {r['result']:<6} {r.get('seconds', ''):>6}  {txt[:150]}")
    print(f"\nPASS {counts['PASS']}  FAIL {counts['FAIL']}  BLOCKED {counts['BLOCKED']}  SKIP {counts['SKIP']}  (total {len(results)})  report: {a.json}")

if __name__ == "__main__":
    main()
