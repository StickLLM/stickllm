# StickLLM maintenance-mode SSH access plan (v5, design signed off by security review; for Cursor implementation)

Author: Nink + Grok Bot, 2026-12-09. Status: v5.2 (v5.1 + recovery-mode scope, password format, locked-vault flow; Nink 2026-12-09), design direction signed off by the security review; not implemented, not baked. Target: v0.8.22.
v4 = v3 plus the security bot's second review (single-use password, unified lock, sudo recheck,
shadow persistence, SSH rate limits, fresh-stick confirmation, root-trust boundary).
v5 = v4 plus the third review: hard session cap, overlap-safe grants, per-source throttling without
grant burn, proven console boundary, host-key pinning. Sign-off requires Cursor to record every
acceptance test on the exact image SHA-256.
Rejected: F10 public-key request flow (needs a LAN listener; no sudo means no hot fixes; small gain).
The only v0.8.21 item is removing the password from the kiosk page.

## Scope
SSH exists **only in maintenance boots**, chosen at GRUB:
- option 2 **terminal mode**, option 3 **test**, option 4 **safe mode** (all already in the code and already
  show the password today; Cursor to confirm which boot flag each sets).
- Options 2 and 4 are recovery paths for when the kiosk won't load (example: a missing NVIDIA driver),
  so SSH must work there **without the kiosk**.
- A normal boot (option 1) has no sshd, no test-account password and no sudo grant.
Production images contain no test sshd and ignore the flag.

## Goal
SSH into a stick only with the vault owner's consent, given at the physical screen.
No back doors, no baked keys, and no credentials in any API, log, file, or web page.

## Trust boundary (stated plainly)
Whoever receives the on-screen password photo (Nink's tester: Grok Bot or Cursor) gets **root for that
session** through sudo. Lock now / Vault lock can disconnect them, but cannot undo changes already made
as root. Only hand the photo to a machine and person you trust with root on that stick.

## Why password, not public-key approval
The kiosk is one-way: it shows things on screen; the owner can only type the vault passcode and press
keys. Entering or comparing public keys at the kiosk is impractical. The operator photographs the
on-screen password and passes it to the tester.

## Design

### 1. Password on demand (F10)
- No SSH password exists at boot. The test account starts locked.
- **The boot screen no longer shows an SSH password** (v0.8.21 does). If the kiosk won't load, the
  fallback is terminal mode (GRUB option 2) and the console command, not a boot-time password.
- F10 ("Show SSH password") asks a root-side helper to generate a fresh random password, set it, and draw
  it on the **local screen only**, together with the stick's **SSH host key fingerprint**
  (SHA256, ed25519) so the tester can verify the host before entering the password.
- The password is never in kiosk HTML/JS, an HTTP API, the clipboard, argv/env, the journal, logs, or disk
  (other than the shadow hash, see 5).
- The helper clears it from the screen and wipes its own memory after showing it.
- **One secret for SSH and sudo.** The same password is the test account's sudo password.

### 1a. Console equivalent of F10 (terminal and safe mode, or whenever the kiosk is down)
- A local console command (e.g. `stickllm-ssh-grant`) does exactly what F10 does: same vault passcode
  gate, same password and host-fingerprint display, same grant rules, same "Keep SSH open" option.
- It runs **only on a local physical console/TTY**. It refuses to run from an SSH session, remote desktop,
  StickApp, a pipe or any non-local terminal.
- In terminal mode the owner connects the stick to the network from the console first. The vault stays
  locked, so nothing in it is exposed.

### 1b. Password format
- **5 random words** from a large fixed wordlist (EFF long list, 7,776 words: about 64 bits), lowercase,
  separated by hyphens. Easy to read from a photo and practical to hand-type.
- Generated from the kernel CSPRNG. Strength is enough because each password lives at most 5 minutes for
  login, is single-use, and LAN guesses are throttled per source.

### 2. Vault passcode gate
- If a vault exists, F10 asks for the vault passcode on a trusted local console path, **every time**,
  even if the vault is unlocked.
- **Console boundary:** remote desktop, StickApp and the kiosk browser can neither trigger F10 /
  approval nor see the passcode prompt or the password display. This must be tested, not assumed.
- Checked with `cryptsetup --test-passphrase` on the correct LUKS device, passcode on private stdin only.
  Never stored, hashed, logged, or put in argv/env.
- **Checking the passcode never unlocks the vault.** `--test-passphrase` verifies it against the LUKS
  header only. Supported owner flow: **lock the vault, press F10, enter the vault passcode** to get the SSH
  password; the vault stays locked for the whole maintenance session. (Locking the vault after a grant
  still runs the full lock action, so lock first, then F10.)
- **Vault exists but its drive is missing / state corrupt / swapped / ambiguous:** deny; ask to plug it in.
- **Fresh stick (explicit provisioning state, not just "no vault found"):** no passcode exists, so F10
  shows an explicit on-screen **"Enable maintenance access"** confirmation first.

### 3. Single-use grant (default flow)
- A shown password is valid for **one successful SSH login within 5 minutes**. The first successful
  login consumes the grant; an unused grant expires at 5 minutes. Either way, no further SSH logins
  until a fresh F10.
- Enforced by sshd/PAM against root-owned grant state in tmpfs (not by `usermod -L`, which would also
  break sudo during the session).
- **Fail closed:** helper crash or missing/corrupt grant state refuses new logins.
- The open session stays alive after the grant is consumed. On normal logout the account is locked
  (`usermod -L`), the password stops working for sudo too, and the SSH listener stops unless a newer
  grant or a reconnect window exists. Reconnecting needs F10 + vault passcode.
- **Hard session cap:** a default-flow session lasts at most **1 hour** from login. At the cap, the full
  lock action (section 8) runs. Unused-grant expiry (5 min) also runs the full lock action.
- **Grants are per-connection, not per-username.** Each grant has an id; the connection that consumes it
  is bound to it. Cleanup on logout or expiry acts only on that grant's connection. A confirmed new F10
  **replaces the old session**: it ends the old SSH connection, rotates the password, and opens a new
  5-minute login window. Old-session cleanup must not touch the new grant.
- Consumption is atomic: two simultaneous login attempts on one grant yield exactly one success.
- **Tester note (Cursor runbook):** use one multiplexed connection (`ControlMaster auto`) with a
  **short, finite `ControlPersist`** (e.g. 5m, never `yes`), so scp/rsync/extra commands reuse the single
  login and closing the terminal doesn't leave a root-capable connection open indefinitely.
- **Host-key pinning on the client:** before sending the password, the client pins the host key to the
  fingerprint shown on F10 (`StrictHostKeyChecking yes` with a known_hosts entry built from it) and
  refuses a mismatch. `ssh-keyscan` alone does not verify the host.

### 4. Sudo
- Test account sudoers: password required, `Defaults:<testuser> timestamp_timeout=0`, so sudo asks
  for the password **every time** and no cached approval survives a rotation.
- A new F10 rotates the password for both SSH and sudo and ends the old session (section 3), so no
  session ever holds a stale sudo password. With `timestamp_timeout=0` the old password fails for sudo
  immediately, with no manual `sudo -k`.
- Every sudo use is logged (command only, never the password).

### 5. Where the password hash lives
- `chpasswd` writes a hash to `/etc/shadow`, not plaintext. The test account's shadow entry must be on a
  **RAM-backed layer** (tmpfs overlay) and must not survive a cold reboot. If that can't be guaranteed,
  use a RAM-only verifier (PAM module checking a tmpfs hash) instead of `/etc/shadow`.
- The image ships the test account locked (`!` in shadow); every boot starts locked.

### 6. No SSH keys
- SSH key login is **disabled** in v0.8.22 (`PubkeyAuthentication no`, `AuthorizedKeysFile none`, no
  certificate trust). The password flow doesn't need keys, so there is nothing to persist or clean up.

### 7. Reconnect mode "Keep SSH open" (opt-in)
- Checkbox in the F10 dialog, **unticked by default**, stored in RAM only.
- The **only** mode where reconnects are allowed: the password stays valid for repeat logins
  (flaky Wi-Fi test days). Its deadline replaces the 1-hour default session cap.
- **1 hour by default, 12-hour hard cap**, countdown on screen. Reboot always ends it.
- After it has been shown once the password is hidden; showing it again needs the vault passcode.

### 8. One lock action everywhere
"**Lock now**", **Vault lock**, and the **reconnect deadline** all do exactly the same thing:
1. revoke the grant and lock the account (SSH and sudo),
2. stop the maintenance SSH listener,
3. end all active test-account SSH sessions.
F10 starts the listener again.

### 9. sshd and rate limits
- Dedicated test sshd, listening on the LAN, maintenance mode only. `PermitRootLogin no`; no agent, TCP or
  X11 forwarding or tunnels; `PasswordAuthentication yes` for the test account only.
- **Key exchange:** hybrid post-quantum first (`mlkem768x25519-sha256`, `sntrup761x25519-sha512`), then
  `curve25519-sha256`. File hashes stay SHA-256.
- **SSH rate limit (LAN), per source:** `MaxAuthTries 3`, low `MaxStartups`/`LoginGraceTime`, and the
  shipped sshd's per-source controls (`PerSourcePenalties`, `PerSourceMaxStartups`). No per-account
  lockout (`pam_faillock` counts per account) and **no grant-wide failure cutoff**: a stranger on the
  LAN must not be able to burn the owner's F10 grant without knowing the password.
- **F10 passcode rate limit:** counted centrally (reopening the dialog or restarting the kiosk doesn't
  reset it); 3 tries, then 60 s with escalating backoff. Reboot resets it so the owner can't be locked out.

### 10. Upgrades and unchanged rules
- An upgrade removes the old SSH generator and `window.__stickllmKioskSsh`, and invalidates old passwords.
- All services bind to loopback, **except the temporary maintenance sshd on the LAN**. No default or
  baked credentials (the CRED1 gate stays).
- No "dev mode" or bypass of the vault gate, for any reason.

## Acceptance tests
1. Normal boot (GRUB option 1): no sshd listening; test account can't log in or sudo.
2. Maintenance boot, SSH with no F10: refused.
3. Vault stick, F10: passcode asked; wrong passcode gives nothing; throttled after 3 tries, and still
   throttled after reopening the dialog or restarting the kiosk.
4. Correct passcode: password and host fingerprint shown on screen. The client pins that fingerprint and
   connects; with a deliberately wrong pinned key, the client refuses before sending the password.
5. Grep `/proc/*/cmdline` and environ, clipboard, journal, page HTML/JS, every `/api/*`, DATA,
   settings and rootfs for the throwaway password and passcode: not found.
6. Unused password: fails after 5 minutes.
7. Single use: log in once, then a second login with the same password is refused (also within 5 min).
8. Close the session: account locked; the password fails for SSH and sudo; reconnect needs F10.
9. `sudo true` asks for the password every time. Confirm a new F10 during a session: the old session is
   ended, the old password fails for SSH and sudo, and the new password works for a new login and sudo.
10. Lock now, Vault lock, the reconnect deadline, unused-grant expiry and the 1-hour session cap each run
    the full lock: grant revoked, listener stopped, sessions dropped.
11. Keep SSH open: reconnect works; expires at 1 h, can't exceed 12 h; countdown shown; reboot clears it.
12. Kill the helper / corrupt grant state: new logins refused.
13. Fresh stick: F10 requires "Enable maintenance access" confirmation. Vault drive missing: denied.
14. Cold reboot after a session: the test account's shadow entry is back to locked; no hash persists on
    any partition.
15. `sshd -T`: root login, pubkey auth, forwarding and alternate key sources disabled; KexAlgorithms as
    above; a client negotiates the hybrid algorithm.
16. LAN brute force from one source: that source is penalised/blocked; the owner's grant still works
    from the tester's machine, and the account is not locked.
17. Production image with `stickllm.ssh`: no sshd.
18. Upgrade a test image: old passwords fail and `__stickllmKioskSsh` is gone.
19. Two simultaneous logins on one grant: exactly one succeeds.
20. Confirmed F10 while a session is open: the old connection is ended; its cleanup does not lock or
    affect the new grant; the new 5-minute window works.
25. Normal logout with no newer grant and no reconnect window: no sshd listening afterwards.
21. Default session still open at 1 hour: full lock runs and the session is dropped.
22. Closing the terminal with ControlPersist set: the master connection ends within the ControlPersist time.
23. Remote desktop and StickApp: cannot trigger F10/approval and cannot see the passcode prompt or
    password display (screenshot/capture from those paths shows nothing).
24. Sign-off: Cursor records every result above against the exact image SHA-256 under test.
26. Terminal mode (option 2) and safe mode (option 4), kiosk not running: the console command grants
    access with the same gate and rules; SSH works after connecting the network from the console.
27. The console command refuses to run over SSH, remote desktop, StickApp or a pipe.
28. Lock vault, then F10 + correct passcode: password shown, vault is still locked afterwards
    (`cryptsetup status` / mount check), and SSH works.
29. Password is 5 lowercase words from the EFF long list, hyphen-separated, different on every F10.
30. Every GRUB option: no SSH password on the boot screen or console until F10 / the console command.
