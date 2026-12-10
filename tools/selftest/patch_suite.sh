#!/bin/bash
# Destructive livepatch/rollback suite. Piped to the kiosk over SSH by run-selftest.py --destructive.
# Prints one line per check:  RESULT <ID> <PASS|FAIL|BLOCKED|SKIP> <short reason>
# Environment overrides (used only to test the suite in a sandbox): SUDO LP LPDIR SKIP_SUDO02
SUDO="${SUDO-sudo -n}"
LP="${LP:-/usr/local/sbin/stickllm-livepatch}"
DIR="${LPDIR:-/home/stickllm/livepatch}"
SHARE=/usr/local/share/stickllm
T=$SHARE/selftest-smoke.txt          # created by patch 1
R=$SHARE/selftest-replace.txt        # created by patch 1 (v1), replaced by patch 2 (v2) and patch 3 (v3)
G=$SHARE/selftest-a-good.txt         # used by the non-atomic test
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
res(){ echo "RESULT $1 $2 $3"; }
all_blocked(){ for i in $ALL; do res $i BLOCKED "$1"; done; exit 0; }
ALL="SUDO-02 PATCH-01 PATCH-02 PATCH-03 PATCH-04 PATCH-05 PATCH-06 PATCH-07 PATCH-08 PATCH-09 PATCH-10 PATCH-11 PATCH-12 PATCH-13"
lp(){ sleep 1.2; $SUDO $LP "$@" 2>&1; }
sha(){ sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }
mkpatch(){ # mkpatch <name> <relpath> <content>
  d=$W/$1; mkdir -p "$d/$(dirname $2)"; printf '%s\n' "$3" > "$d/$2"; tar -C "$d" -czf "$DIR/$1.tgz" "$2"; }

# preflight: can this user run livepatch at all?
pre=$($SUDO $LP --list 2>&1); rc=$?
if [ $rc -ne 0 ]; then
  why=$(echo "$pre" | head -1 | cut -c1-120)
  all_blocked "cannot run livepatch as $(id -un): $why"
fi
# SUDO-02
if [ -n "${SKIP_SUDO02:-}" ]; then res SUDO-02 SKIP "skipped in sandbox"
else $SUDO systemctl restart stickllm-appagent >/dev/null 2>&1 && res SUDO-02 PASS "restart allowed" || res SUDO-02 FAIL "restart refused"; fi
# PATCH-01: archives
if ! touch "$DIR/.w" 2>/dev/null; then for i in PATCH-01 PATCH-02 PATCH-03 PATCH-04 PATCH-05 PATCH-06 PATCH-07 PATCH-08 PATCH-09 PATCH-10 PATCH-11 PATCH-12 PATCH-13; do res $i BLOCKED "$DIR not writable by $(id -un)"; done; exit 0; fi
rm -f "$DIR/.w"
mkpatch p1 usr/local/share/stickllm/selftest-smoke.txt "selftest"
d=$W/p1; printf '%s\n' "v1" > "$d/usr/local/share/stickllm/selftest-replace.txt"; tar -C "$d" -czf "$DIR/p1.tgz" usr/local/share/stickllm/selftest-smoke.txt usr/local/share/stickllm/selftest-replace.txt
mkpatch p2 usr/local/share/stickllm/selftest-replace.txt "v2"
mkpatch p3 usr/local/share/stickllm/selftest-replace.txt "v3"
mkpatch badout etc/hostname "x"
mkdir -p "$W/broken/usr/local/share/stickllm"; echo 'def (' > "$W/broken/usr/local/share/stickllm/zz-broken.py"; tar -C "$W/broken" -czf "$DIR/broken.tgz" usr/local/share/stickllm/zz-broken.py
mkdir -p "$W/mixed/usr/local/share/stickllm"; echo partial > "$W/mixed/usr/local/share/stickllm/selftest-a-good.txt"; echo 'def (' > "$W/mixed/usr/local/share/stickllm/zz-broken.py"
tar -C "$W/mixed" -czf "$DIR/mixed.tgz" usr/local/share/stickllm/selftest-a-good.txt usr/local/share/stickllm/zz-broken.py
ls "$DIR"/p1.tgz "$DIR"/p2.tgz "$DIR"/badout.tgz >/dev/null 2>&1 && res PATCH-01 PASS "archives built in $DIR" || res PATCH-01 FAIL "archive build failed"
# PATCH-02 apply p1
o=$(lp "$DIR/p1.tgz"); rc=$?; id1=$(echo "$o" | sed -n 's/.*backup \([0-9-]*\).*/\1/p' | head -1)
[ $rc -eq 0 ] && echo "$o" | grep -q "^ok: patched 2 file" && res PATCH-02 PASS "applied, backup $id1" || res PATCH-02 FAIL "rc=$rc $(echo $o | cut -c1-100)"
# PATCH-03 list
l=$(lp --list); echo "$l" | grep -q "^$id1" && res PATCH-03 PASS "--list shows $id1" || res PATCH-03 FAIL "set $id1 not listed"
# PATCH-04 content
[ "$(cat $T 2>/dev/null)" = "selftest" ] && res PATCH-04 PASS "content selftest" || res PATCH-04 FAIL "content wrong or missing"
H1=$(sha $R)
# apply p2 (replace), then roll back by explicit id
o=$(lp "$DIR/p2.tgz"); id2=$(echo "$o" | sed -n 's/.*backup \([0-9-]*\).*/\1/p' | head -1)
[ "$(cat $R)" = "v2" ] || res PATCH-02 FAIL "replace patch did not change the file"
o=$(lp --rollback "$id2"); rc=$?
[ $rc -eq 0 ] && echo "$o" | grep -q "^ok: restored" && res PATCH-05 PASS "rolled back $id2" || res PATCH-05 FAIL "rc=$rc $(echo $o | cut -c1-100)"
[ "$(sha $R)" = "$H1" ] && res PATCH-06 PASS "sha256 of replaced file equals the pre-patch value" || res PATCH-06 FAIL "sha256 differs after rollback"
# PATCH-07 / 08 rejections
o=$(lp "$DIR/badout.tgz"); rc=$?; [ $rc -ne 0 ] && echo "$o" | grep -q "outside allowed" && res PATCH-07 PASS "rejected outside dir" || res PATCH-07 FAIL "rc=$rc $(echo $o | cut -c1-100)"
o=$(lp "$DIR/../$(basename $DIR)/p1.tgz"); rc=$?; [ $rc -ne 0 ] && echo "$o" | grep -q "'\.\.'" && res PATCH-08 PASS "rejected .. path" || res PATCH-08 FAIL "rc=$rc $(echo $o | cut -c1-100)"
# PATCH-10 rollback of a set that CREATED files must remove them
o=$(lp --rollback "$id1"); rc=$?
if [ $rc -eq 0 ] && [ ! -e "$T" ]; then res PATCH-10 PASS "files created by patch 1 removed"; else res PATCH-10 FAIL "rollback rc=$rc; $(echo $o | cut -c1-70); smoke file left: $([ -e $T ] && echo yes || echo no)"; fi
# PATCH-11 failed apply must not break 'rollback latest'
lp "$DIR/p1.tgz" >/dev/null; H0=$(sha $R)
o=$(lp "$DIR/p3.tgz"); [ "$(cat $R)" = "v3" ] || true
lp "$DIR/broken.tgz" >/dev/null           # rejected apply
o=$(lp --rollback); rc=$?
if [ $rc -eq 0 ] && [ "$(cat $R)" != "v3" ]; then res PATCH-11 PASS "rollback after a rejected apply works"; else res PATCH-11 FAIL "rollback of latest failed after a rejected apply: rc=$rc $(echo $o | cut -c1-80)"; fi
# PATCH-12 apply must be all-or-nothing
lp "$DIR/mixed.tgz" >/dev/null
if [ -e "$G" ]; then res PATCH-12 FAIL "good member written although the archive was rejected (partial apply)"; else res PATCH-12 PASS "nothing written from a rejected archive"; fi
# PATCH-13 integrity: tool must offer a sha256/signature check
if $SUDO $LP --help 2>&1 | grep -qiE 'sha256|signature|--verify'; then res PATCH-13 PASS "tool documents a sha256/signature check"; else res PATCH-13 FAIL "no sha256/signature option: a tampered archive is accepted"; fi
# PATCH-09 cleanup (can only be done through livepatch itself)
left=""; for f in $T $R $G; do [ -e $f ] && left="$left $(basename $f)"; done
[ -z "$left" ] && res PATCH-09 PASS "no test files left" || res PATCH-09 FAIL "test files left behind (cannot delete without root):$left"
rm -f "$DIR"/p1.tgz "$DIR"/p2.tgz "$DIR"/p3.tgz "$DIR"/badout.tgz "$DIR"/broken.tgz "$DIR"/mixed.tgz 2>/dev/null
