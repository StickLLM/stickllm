#!/usr/bin/env python3
"""Bake/CI gate: manuals and A0 prompts must only name actions/fields the adapters provide.

Stdlib only (bake chroot may lack pytest). Exit 1 on mismatch.

Usage:
  check_manual_refs.py --root <repo> [--appagent <dir>] [--apps <ui/apps>] [--manifest <json>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path


COMMON = {"undo", "done", "none"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _verbs_of(cls) -> set[str]:
    v = set(getattr(cls, "verbs", []) or [])
    for line in (getattr(cls, "ACTIONS", "") or "").splitlines():
        m = re.match(r"\s{2,}([a-z_]+)\b", line)
        if m:
            v.add(m.group(1))
    return v | COMMON


def _load_apps(appagent: Path):
    sys.path.insert(0, str(appagent))
    import adapters.browser as b  # noqa: WPS433

    apps = {
        c.name: c
        for n, c in vars(b).items()
        if isinstance(c, type) and getattr(c, "name", "") and n.endswith("App") and n != "ClientApp"
    }
    try:
        import adapters.nodered as nr  # noqa: WPS433

        apps["nodered"] = type(
            "NR",
            (),
            {
                "verbs": [l.split()[0] for l in nr.ACTIONS.splitlines()[1:] if l.strip()],
                "ACTIONS": nr.ACTIONS,
            },
        )
    except Exception:
        pass
    src = (appagent / "adapters" / "browser.py").read_text(encoding="utf-8")
    return apps, src, b


def check_manual_actions(appagent: Path) -> list[str]:
    apps, src, _ = _load_apps(appagent)
    bad: list[str] = []
    manuals = sorted((appagent / "manuals").glob("MANUAL_*.md"))
    for mf in manuals:
        app = mf.name[len("MANUAL_") : -len(".md")]
        text = mf.read_text(encoding="utf-8")
        cls = apps.get(app)
        if not cls:
            print("WARN  %-12s no adapter class found (manual-only app)" % app)
            continue
        verbs = _verbs_of(cls)
        acts: set[str] = set()
        for m in re.finditer(r'\|\s*`\[?"?([a-z]+)[ "`]', text):
            acts.add(m.group(1))
        for m in re.finditer(r'"plan":\s*\[\s*"([a-z]+)', text):
            acts.add(m.group(1))
        miss = sorted(a for a in acts if a not in verbs)
        marks = set(re.findall(r"\b([A-Z]{3,}(?: [A-Z]{3,})+)\b", text))
        # Single-token STATE markers manuals call out by name.
        for tok in ("STUCK", "HERE", "NOTE", "WON"):
            if re.search(r"\b" + tok + r"\b", text) and tok in (
                "STUCK",
                "HERE",
                "NOTE",
                "WON",
            ):
                # Only require if the manual treats it as a STATE signal (line starts / "STATE says").
                if re.search(r"(STATE|says|means).{0,40}\b" + tok + r"\b|\b" + tok + r"\b means", text, re.I):
                    marks.add(tok)
        for mk in sorted(marks):
            if mk in ("STATE", "CURRENT STATE"):
                continue
            if mk not in src and mk.lower() not in src.lower():
                bad.append("%s: STATE marker %r not produced by adapters/browser.py" % (app, mk))
                print("FAIL  %-12s manual references STATE marker %r, not produced by adapters/browser.py" % (app, mk))
        for a in miss:
            bad.append("%s: action %r missing from adapter verbs=%s" % (app, a, sorted(verbs)))
            print("FAIL  %-12s manual uses action %r, adapter verbs=%s" % (app, a, sorted(verbs)))
        if not miss:
            print("ok    %-12s actions %s" % (app, sorted(acts)))
    return bad


def check_manifest(root: Path, manifest_path: Path) -> list[str]:
    bad: list[str] = []
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = data.get("files") or []
    if not files:
        return ["manifest has no files"]
    for entry in files:
        rel = entry.get("path") or ""
        expect = (entry.get("sha256") or "").lower()
        path = root / rel
        if not path.is_file():
            bad.append("manifest missing file: %s" % rel)
            print("FAIL  manifest missing %s" % rel)
            continue
        got = _sha256(path)
        if got != expect:
            bad.append("manifest sha256 mismatch for %s: got %s want %s" % (rel, got, expect))
            print("FAIL  manifest %s sha256 mismatch\n       got  %s\n       want %s" % (rel, got, expect))
        else:
            print("ok    manifest %s" % rel)
    return bad


# A0 JSON / prose fields that must appear in the matching JS adapter source
# when the A0 corpus names them (SKILL / app_act / agent-zero-manuals).
A0_APP_FIELDS = {
    "solitaire": {
        "legal_moves",
        "new_game",
        "draw",
        "move",
        "undo",
        "stuck",
        "click",
    },
    "notepad": {"set_text", "save_as", "append", "replace"},
    "files": {
        "list",
        "up",
        "root",
        "mkdir",
        "write",
        "read",
        "search",
        "delete",
        "confirm",
        "rename",
        "move",
        "open",
    },
    "calculator": {"expr"},
    "tetris": {"new_game", "place", "suggest"},
    "minesweeper": {"reveal", "flag"},
}


def _a0_names_field(blob: str, field: str) -> bool:
    if re.search(r'["\']' + re.escape(field) + r'["\']', blob):
        return True
    # Prose / backticks: `legal_moves`, save_as NAME, confirm:true
    if re.search(r"`" + re.escape(field) + r"`", blob):
        return True
    if re.search(r"\b" + re.escape(field) + r"\b", blob):
        return True
    return False


def check_a0_fields(root: Path, apps_dir: Path) -> list[str]:
    bad: list[str] = []
    skill = root / "overlay/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/SKILL.md"
    app_act = (
        root
        / "overlay/usr/local/share/stickllm/agent-zero-skills/stickllm-apps/prompts/agent.system.tool.app_act.md"
    )
    manuals_dir = root / "overlay/usr/local/share/stickllm/agent-zero-manuals"
    corpus = []
    for p in (skill, app_act):
        if p.is_file():
            corpus.append(p.read_text(encoding="utf-8"))
    if manuals_dir.is_dir():
        for p in manuals_dir.glob("MANUAL_*.md"):
            corpus.append(p.read_text(encoding="utf-8"))
    blob = "\n".join(corpus)
    for app, fields in A0_APP_FIELDS.items():
        adapter = apps_dir / app / "stickllm-adapter.js"
        if not adapter.is_file():
            bad.append("missing JS adapter for %s at %s" % (app, adapter))
            print("FAIL  missing adapter %s" % adapter)
            continue
        src = adapter.read_text(encoding="utf-8")
        for field in sorted(fields):
            if not _a0_names_field(blob, field):
                continue
            if field not in src:
                bad.append("%s: A0 field/action %r not in %s" % (app, field, adapter.name))
                print("FAIL  %-12s A0 field %r missing from %s" % (app, field, adapter))
            else:
                print("ok    %-12s A0 field %r" % (app, field))
    return bad


def check_argument_fixtures(appagent: Path) -> list[str]:
    """Run representative manual actions through real Python adapter do()."""
    _, _, b = _load_apps(appagent)
    bad: list[str] = []

    def need(ok: bool, msg: str, actions, expect) -> None:
        if not ok:
            bad.append(msg)
            print("FAIL ", msg)
            return
        if expect is not None and actions != expect and (not actions or actions[-1] != expect):
            bad.append("%s (got actions %r)" % (msg, actions))
            print("FAIL ", msg, "got", actions)
        else:
            print("ok   ", msg)

    # Files delete must include confirm:true (FIX 1).
    files = b.FilesApp({"root": "home", "path": "", "entries": [{"name": "a.txt", "dir": False}]})
    files.begin_request("delete a.txt")
    ok, msg = files.do('delete "a.txt"')
    need(ok and files.actions == [{"delete": "a.txt", "confirm": True}], "files delete confirm:true", files.actions, None)
    files.begin_request("prot")
    files.client_state = {
        "root": "home",
        "path": "",
        "entries": [{"name": "vault.img", "dir": False, "protected": True}],
    }
    ok, _ = files.do('delete "vault.img"')
    need((not ok) and files.actions == [], "files protected delete refused", files.actions, [])

    # Notepad saveas must be a string name (FIX 2).
    np = b.NotepadApp({"text": "eggs"})
    np.begin_request("save")
    ok, _ = np.do("saveas")
    need(ok and np.actions == [{"save_as": "notes.txt"}], "notepad saveas default notes.txt", np.actions, None)
    np.begin_request("s2")
    ok, _ = np.do('saveas "groceries.txt"')
    need(ok and np.actions[-1] == {"save_as": "groceries.txt"}, "notepad saveas named", np.actions, None)
    np.begin_request("bad")
    ok, _ = np.do('saveas "../x"')
    need((not ok) and np.actions == [], "notepad saveas rejects ..", np.actions, [])

    # Solitaire draw / newgame / move shape.
    sol = b.SolitaireApp(
        {
            "piles": {"waste": "-", "f1": "-", "t1": "AS", "t2": "-", "t3": "2H", "t4": "-", "t5": "-", "t6": "-", "t7": "-"},
            "stock_count": 5,
            "score": "0",
            "legal_moves": [{"draw": True}],
        }
    )
    sol.begin_request("d")
    ok, _ = sol.do("draw")
    need(ok and sol.actions == [{"draw": True}], "solitaire draw", sol.actions, None)
    sol.begin_request("n")
    ok, _ = sol.do("newgame")
    need(ok and sol.actions == [{"new_game": True}], "solitaire newgame", sol.actions, None)

    calc = b.CalculatorApp({"display": "0"})
    calc.begin_request("k")
    ok, _ = calc.do('keys "12*7="')
    need(ok and calc.actions and "expr" in calc.actions[-1], "calculator keys", calc.actions, None)
    return bad


def check_state_fields(appagent: Path) -> list[str]:
    _, _, b = _load_apps(appagent)
    bad: list[str] = []
    sol = b.SolitaireApp(
        {
            "piles": {"waste": "4D", "f1": "-", "t1": "3C", "t2": "-", "t3": "-", "t4": "-", "t5": "-", "t6": "-", "t7": "-"},
            "stock_count": 0,
            "score": "0",
            "legal_moves": [{"draw": True}],
            "stuck": True,
        }
    )
    text = sol.state()
    for needle in ("LEGAL MOVES", "STUCK", "none, so draw"):
        if needle not in text:
            bad.append("solitaire state missing %r" % needle)
            print("FAIL  solitaire state missing %r" % needle)
        else:
            print("ok    solitaire state has %r" % needle)

    files = b.FilesApp(
        {
            "root": "home",
            "path": "",
            "entries": [{"name": "a.txt", "dir": False, "protected": True}],
            "message": "hi",
        }
    )
    ft = files.state()
    for needle in ("FILES", "HERE", "protected", "a.txt"):
        if needle not in ft:
            bad.append("files state missing %r" % needle)
            print("FAIL  files state missing %r" % needle)
        else:
            print("ok    files state has %r" % needle)

    np = b.NotepadApp({"text": "hello\nworld"})
    nt = np.state()
    if "NOTEPAD" not in nt:
        bad.append("notepad state missing NOTEPAD")
        print("FAIL  notepad state missing NOTEPAD")
    else:
        print("ok    notepad state has NOTEPAD")

    calc = b.CalculatorApp({"display": "84"})
    ct = calc.state()
    if "display" not in ct.lower() and "84" not in ct:
        bad.append("calculator state missing display")
        print("FAIL  calculator state missing display")
    else:
        print("ok    calculator state has display")
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".", help="repo root")
    ap.add_argument("--appagent", default="", help="stickllm_appagent dir")
    ap.add_argument("--apps", default="", help="ui/apps dir")
    ap.add_argument("--manifest", default="", help="APP-PATCH-MANIFEST.json")
    ap.add_argument("--skip-a0", action="store_true")
    ap.add_argument("--skip-args", action="store_true")
    ap.add_argument("--skip-state", action="store_true")
    ap.add_argument("--skip-manifest", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    appagent = Path(args.appagent).resolve() if args.appagent else (root / "overlay/usr/local/lib/stickllm_appagent")
    apps_dir = Path(args.apps).resolve() if args.apps else (root / "ui/apps")
    manifest = Path(args.manifest).resolve() if args.manifest else (root / "docs/APP-PATCH-MANIFEST.json")

    bad: list[str] = []
    bad.extend(check_manual_actions(appagent))
    if not args.skip_args:
        bad.extend(check_argument_fixtures(appagent))
    if not args.skip_state:
        bad.extend(check_state_fields(appagent))
    if not args.skip_a0:
        bad.extend(check_a0_fields(root, apps_dir))
    if not args.skip_manifest:
        if not manifest.is_file():
            bad.append("missing manifest %s" % manifest)
            print("FAIL  missing manifest %s" % manifest)
        else:
            bad.extend(check_manifest(root, manifest))

    print("RESULT:", "FAIL (%d)" % len(bad) if bad else "PASS")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
