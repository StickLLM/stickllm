#!/bin/bash
# Destructive livepatch/rollback suite. Piped to the kiosk over SSH by run-selftest.py --destructive.
# Prints one line per check:  RESULT <ID> <PASS|FAIL|BLOCKED|SKIP> <short reason>
# Environment overrides (used only to test the suite in a sandbox): SUDO LP LPDIR SKIP_SUDO02
# The test archives and their .sig files are built and signed on the PC by run-selftest.py
# (--sign-seed) and arrive as the `prebuilt` function prepended to this script; the stick
# never sees a signing key.
SUDO="${SUDO-sudo -n}"
LP="${LP:-/usr/local/sbin/stickllm-livepatch}"
DIR="${LPDIR:-/home/stickllm-test/livepatch}"
SHARE=/usr/local/share/stickllm
T=$SHARE/selftest-smoke.txt          # created by patch 1
R=$SHARE/selftest-replace.txt        # created by patch 1 (v1), replaced by patch 2 (v2) and patch 3 (v3)
G=$SHARE/selftest-a-good.txt         # used by the non-atomic test
I=$SHARE/selftest-integrity.txt      # must never be written (tampered / unsigned archives)
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
res(){ echo "RESULT $1 $2 $3"; }
all_blocked(){ for i in $ALL; do res $i BLOCKED "$1"; done; exit 0; }
PATCHES="PATCH-01 PATCH-02 PATCH-03 PATCH-04 PATCH-05 PATCH-06 PATCH-07 PATCH-08 PATCH-09 PATCH-10 PATCH-11 PATCH-12 PATCH-13"
ALL="SUDO-02 $PATCHES"
lp(){ sleep 1.2; $SUDO $LP "$@" 2>&1; }
sha(){ sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }
ap(){ lp --sha256 "$(sha "$DIR/$1.tgz")" "$DIR/$1.tgz"; }   # apply a signed test archive by name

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
if ! touch "$DIR/.w" 2>/dev/null; then for i in $PATCHES; do res $i BLOCKED "$DIR not writable by $(id -un)"; done; exit 0; fi
rm -f "$DIR/.w"
if ! type prebuilt >/dev/null 2>&1; then
  for i in $PATCHES; do res $i BLOCKED "no signed test archives: run run-selftest.py --destructive --sign-seed <seed file>"; done; exit 0
fi
prebuilt
NAMES="p1 p2 p3 badout dotdot broken mixed tampered badsig nosig"
miss=""; for n in $NAMES; do [ -f "$DIR/$n.tgz" ] || miss="$miss $n"; done
[ -z "$miss" ] && res PATCH-01 PASS "signed archives staged in $DIR" || res PATCH-01 FAIL "archives missing:$miss"
# PATCH-02 apply p1
o=$(ap p1); rc=$?; id1=$(echo "$o" | sed -n 's/.*backup \([0-9-]*\).*/\1/p' | head -1)
[ $rc -eq 0 ] && echo "$o" | grep -q "^ok: patched 2 file" && res PATCH-02 PASS "applied, backup $id1" || res PATCH-02 FAIL "rc=$rc $(echo $o | cut -c1-100)"
# PATCH-03 list
l=$(lp --list); echo "$l" | grep -q "^$id1" && res PATCH-03 PASS "--list shows $id1" || res PATCH-03 FAIL "set $id1 not listed"
# PATCH-04 content
[ "$(cat $T 2>/dev/null)" = "selftest" ] && res PATCH-04 PASS "content selftest" || res PATCH-04 FAIL "content wrong or missing"
H1=$(sha $R)
# apply p2 (replace), then roll back by explicit id
o=$(ap p2); id2=$(echo "$o" | sed -n 's/.*backup \([0-9-]*\).*/\1/p' | head -1)
[ "$(cat $R)" = "v2" ] || res PATCH-02 FAIL "replace patch did not change the file"
o=$(lp --rollback "$id2"); rc=$?
[ $rc -eq 0 ] && echo "$o" | grep -q "^ok: restored" && res PATCH-05 PASS "rolled back $id2" || res PATCH-05 FAIL "rc=$rc $(echo $o | cut -c1-100)"
[ "$(sha $R)" = "$H1" ] && res PATCH-06 PASS "sha256 of replaced file equals the pre-patch value" || res PATCH-06 FAIL "sha256 differs after rollback"
# PATCH-07 target outside allowed dirs + archive outside TAR_ROOT
o=$(ap badout); rc=$?
cp "$DIR/p1.tgz" "$DIR/p1.tgz.sig" "$W/" 2>/dev/null
o2=$(lp --sha256 "$(sha "$W/p1.tgz")" "$W/p1.tgz"); rc2=$?
if [ $rc -ne 0 ] && echo "$o" | grep -q "outside allowed" && [ $rc2 -ne 0 ] && echo "$o2" | grep -q "must live under"; then
  res PATCH-07 PASS "rejected outside dir and archive outside $DIR"
else res PATCH-07 FAIL "rc=$rc/$rc2 $(echo $o | cut -c1-60) / $(echo $o2 | cut -c1-60)"; fi
# PATCH-08 '..' in the argument and in a member
o=$(lp --sha256 "$(sha "$DIR/p1.tgz")" "$DIR/../$(basename $DIR)/p1.tgz"); rc=$?
o2=$(ap dotdot); rc2=$?
if [ $rc -ne 0 ] && echo "$o" | grep -q "'\.\.'" && [ $rc2 -ne 0 ] && echo "$o2" | grep -q "'\.\.'"; then
  res PATCH-08 PASS "rejected .. in argument and member"
else res PATCH-08 FAIL "rc=$rc/$rc2 $(echo $o | cut -c1-60) / $(echo $o2 | cut -c1-60)"; fi
# PATCH-10 rollback of a set that CREATED files must remove them
o=$(lp --rollback "$id1"); rc=$?
if [ $rc -eq 0 ] && [ ! -e "$T" ] && [ ! -e "$R" ]; then res PATCH-10 PASS "files created by patch 1 removed"; else res PATCH-10 FAIL "rollback rc=$rc; $(echo $o | cut -c1-70); smoke file left: $([ -e $T ] && echo yes || echo no)"; fi
# PATCH-11 failed apply must not break 'rollback latest'
ap p1 >/dev/null
o=$(ap p3); [ "$(cat $R)" = "v3" ] || true
o=$(ap broken); rcb=$?            # rejected apply (syntax error)
o=$(lp --rollback); rc=$?
if [ $rcb -ne 0 ] && [ $rc -eq 0 ] && [ "$(cat $R)" = "v1" ]; then res PATCH-11 PASS "rollback after a rejected apply works"; else res PATCH-11 FAIL "rollback of latest failed after a rejected apply: rc=$rc $(echo $o | cut -c1-80)"; fi
# PATCH-12 apply must be all-or-nothing
o=$(ap mixed); rc=$?
if [ -e "$G" ]; then res PATCH-12 FAIL "good member written although the archive was rejected (partial apply)"
elif [ $rc -eq 0 ]; then res PATCH-12 FAIL "archive with a broken .py was accepted"
else res PATCH-12 PASS "nothing written from a rejected archive"; fi
# PATCH-13 integrity: tampered, wrong key, missing signature, wrong and missing --sha256
fails=""
o=$(ap tampered); [ $? -ne 0 ] && echo "$o" | grep -qi "signature" || fails="$fails tampered:$(echo $o | cut -c1-40)"
o=$(ap badsig); [ $? -ne 0 ] && echo "$o" | grep -qi "signature check failed" || fails="$fails wrong-key:$(echo $o | cut -c1-40)"
o=$(ap nosig); [ $? -ne 0 ] && echo "$o" | grep -qi "missing or unreadable signature" || fails="$fails no-sig:$(echo $o | cut -c1-40)"
o=$(lp --sha256 0000000000000000000000000000000000000000000000000000000000000000 "$DIR/p2.tgz"); [ $? -ne 0 ] && echo "$o" | grep -q "sha256 mismatch" || fails="$fails wrong-sha:$(echo $o | cut -c1-40)"
o=$(lp "$DIR/p2.tgz"); [ $? -ne 0 ] && echo "$o" | grep -q "missing --sha256" || fails="$fails no-sha:$(echo $o | cut -c1-40)"
[ -e "$I" ] && fails="$fails integrity-file-written"
[ -z "$fails" ] && res PATCH-13 PASS "tampered, wrong-key, unsigned, wrong/missing sha256 all rejected" || res PATCH-13 FAIL "accepted or wrong message:$fails"
# cleanup through livepatch itself: roll back the second patch-1 set
lp --rollback >/dev/null
# PATCH-09 nothing left behind
left=""; for f in $T $R $G $I; do [ -e $f ] && left="$left $(basename $f)"; done
[ -z "$left" ] && res PATCH-09 PASS "no test files left" || res PATCH-09 FAIL "test files left behind (cannot delete without root):$left"
for n in $NAMES; do rm -f "$DIR/$n.tgz" "$DIR/$n.tgz.sig"; done
