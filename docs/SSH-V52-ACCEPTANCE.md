# SSH-ACCESS-PLAN v5.2 acceptance (1–30)

Image under test: **pending bake** — record exact ISO/IMG SHA-256 when baked.
Unit/behavioural coverage now: `tests/test_ssh_v52_grant.py` (+ related). Stick items: pending-on-stick.

| # | Result | Notes |
|---|--------|-------|
| 1 | pending-on-stick | Normal boot: no sshd |
| 2 | pending-on-stick | Maintenance, no F10: refused |
| 3 | unit-partial | Passcode throttle in `test_passcode_throttle`; stick UI throttle pending-on-stick |
| 4 | pending-on-stick | Correct passcode + host fingerprint + client pin |
| 5 | pending-on-stick | Grep password/passcode absent |
| 6 | pending-on-stick | Unused 5 min expiry |
| 7 | unit-partial | `test_single_use_atomic_consume` |
| 8 | pending-on-stick | Logout locks |
| 9 | pending-on-stick | sudo timestamp_timeout=0 + F10 rotate |
| 10 | unit-partial | `test_full_lock_revokes`; stick paths pending |
| 11 | unit-partial | keep_open hard cap unit; countdown stick pending |
| 12 | pending-on-stick | Corrupt grant fail closed |
| 13 | unit-partial | fresh confirm + missing deny |
| 14 | pending-on-stick | Cold reboot shadow locked |
| 15 | pending-on-stick | sshd -T / hybrid KEX (mlkem when OpenSSH supports) |
| 16 | pending-on-stick | Per-source limits (Max* now; PerSource* needs OpenSSH≥9.8) |
| 17 | unit-partial | production_ignores / release marker |
| 18 | pending-on-stick | Upgrade clears `__stickllmKioskSsh` (source removed) |
| 19 | unit | simultaneous consume |
| 20 | pending-on-stick | F10 replaces session |
| 21 | pending-on-stick | 1h session cap |
| 22 | pending-on-stick | ControlPersist (client runbook) |
| 23 | pending-on-stick | Remote desktop / StickApp cannot trigger |
| 24 | pending | Sign-off vs image SHA |
| 25 | pending-on-stick | Logout stops listener |
| 26 | pending-on-stick | Terminal/safe console grant |
| 27 | unit | `test_local_console_refuses_ssh_and_pipe` |
| 28 | pending-on-stick | Lock vault then F10; vault stays locked |
| 29 | unit | EFF 5-word password |
| 30 | pending-on-stick | No boot-screen password |

## Conflicts / ambiguities (file wins; flagged)

1. **GRUB 4 Safe boot** previously lacked `stickllm.ssh` (had `stickllm.chat` only). Plan requires SSH on option 4 → added `stickllm.ssh`, dropped chat-only for safe recovery. *(Summary sometimes implied Safe stayed chat-only; plan wins.)*
2. **OpenSSH on bookworm (~9.2)** may not support `mlkem768x25519-sha256` or `PerSourcePenalties`. Bootstrap probes mlkem into a drop-in if `sshd -t` accepts; PerSource* deferred with MaxAuthTries/MaxStartups/LoginGraceTime. *(Summary/plan both want hybrid KEX; runtime probe is the ship compromise.)*
3. **Test account name**: dedicated `stickllm-test` (not kiosk `stickllm`). AllowUsers stickllm-test only; ships locked (`!`).
4. **Production "no test sshd"**: release bake writes `/etc/stickllm/release-no-maintenance-ssh` + `build-kind=release`; units ConditionPathExists and grant refuse.
5. **/etc/shadow persistence**: plan prefers RAM-backed shadow or PAM tmpfs verifier. Live image keeps Debian `/etc/shadow` on the overlay; bootstrap locks at boot and grant writes via `chpasswd`. Cold-reboot lock is still required on-stick (acceptance 14).
6. **KEX / PerSource**: Prefer `sshd -Q kex`; Debian 12 OpenSSH 9.2 `sshd` lacks `-Q`, so bake/boot falls back to `ssh -Q kex` (same package). Order: mlkem if listed, else sntrup761@openssh.com first. PerSourceMaxStartups + PerSourceNetBlockSize always; PerSourcePenalties only if `sshd -t` accepts.
