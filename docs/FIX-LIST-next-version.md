# StickLLM fix list for next version (started 2026-12-10, from v0.8.23 testing)

Add items as we find them. No prompt to Cursor until Nink says.

## Dev loop / test mode
1. Test-mode sudo allow-list is for `stickllm`, not the SSH user `stickllm-test`, so `sudo -n stickllm-livepatch` asks for a password.
2. Livepatch can't run: `/home/stickllm/livepatch` isn't writable by `stickllm-test`. Rollback and the sha256 check are untested.

## F10 SSH grant
3. Each F10 press opens another password box on top of the last. Needs a single-instance lock.
4. On the 600 s timeout, the zenity box is left orphaned. Kill the whole process group, and auto-close after 60 s.
5. The prompt should say "Enter vault password" as the visible label. Right now it's unclear which passcode it wants.
6. The result screen is too busy. Show only the password and "Use within 5 minutes" / "SSH stays open 59 minutes".

13. Terminal mode F10 is broken (2026-12-10): it asks for the vault passcode, then "Keep SSH open (y/N)", but every Enter or y after that does nothing and no password is ever shown. Only Ctrl+C gets out, and pressing F10 again does the same thing. It's probably reading or printing on the wrong TTY, or the text path is missing its output. Running `stickllm-ssh-grant` by hand works, which shows the F10 key binding doesn't pass the keyboard through (it hit a KeyboardInterrupt at input(), line 224). Terminal mode also doesn't bring up the network on its own ("LAN IP: waiting for the network"), so the grant shows stickllm-test@127.0.0.1 and SSH from the LAN times out. On a Wi-Fi-only box, terminal mode has no network unless you run stickllm-wifi-setup. Safe mode behaves the same (F10 keyboard bug), tested 2026-12-10.

## Agent Zero
7. Shows an error ("status monitor stopped") while installing or starting. Should show "installing/starting" with progress.

## Apps
8. `stickllm-appagent` is off and nothing is on port 8795. Confirm whether it starts on demand or should be enabled.

## Model / Config UI
9. Health screen tok/s says ~128 (probably prompt fill). Show prompt and generation speed separately (~33 tok/s gen on the RX 570).
10. Remove the Advanced panel. Merge its missing settings, the Ctx slider and the recommended quick-pick boxes into the Model card.
11. Rename "Qwen3.5 defaults" to "Model defaults", using the selected model's own settings.
12. Show the actual loaded context. `--fit on` can drop it to 8192. Reconcile `profile.toml` ctx_size 32768 with the UI default of 65536.

## Accepted / not bugs
- Boot OSD password removed: OK, F10 is the way in.
- USB 2 warning is correct (that Lexar stick linked at 480M).
- Normal boot (2026-12-10): only F9 pair is shown and F10 does nothing. SSH port 22 is closed on both 10.0.0.167 (Ethernet) and 10.0.0.165 (Wi-Fi), and the web UI on 443 is up. PASS.

## Added 2026-12-10 2:53 PM (Nink)
14. Turn stickllm-appagent ON by default (enabled at boot, /health on 8795). Supersedes item 8.
15. Add a hidden GRUB entry (no visible menu line; e.g. hidden hotkey at the GRUB menu) that boots and runs the self-test script (run-selftest.py / NEW-STICK-SELFTEST.yaml) once, shows PASS/FAIL, then returns. Baked into the new image (GRUB can't change via A/B update).
16. Remove GRUB menu option 4 (Safe mode). It was only a workaround test and is not useful. Also drop it from runbook boot-mode checks.
17. Add the AMD memory unlock kernel parameter `amdgpu.ppfeaturemask=0xfff7ffff` to the GRUB linux line for the Default and Test mode entries. It's ignored on NVIDIA/Intel and only unlocks the overclock controls; nothing changes unless a clock is set.

## Added 2026-12-10 2:56 PM (Nink approved)
18. Add non-destructive kernel parameters to the GRUB Default and Test entries:
    (a) AMD APU unified memory: `ttm.pages_limit` and `ttm.page_pool_size` (plus `amdgpu.gttsize` on older kernels). Compute them at boot from MemTotal, leaving at least 4-8 GB for the OS. Never use a fixed value, because too high a value risks OOM. They only apply on AMD iGPUs.
    (b) `iommu=pt`.
    (c) `transparent_hugepage=madvise`.
    (d) `amd_pstate=active` (falls back to the old driver on CPUs that do not support it).
    (e) `pcie_aspm=off` (costs a few watts and some laptop battery; nothing else changes. Already present in v0.8.23).
    Explicitly NOT adding `mitigations=off`.
    Test: runbook checks KERN-01 (each parameter is in /proc/cmdline; ttm pair only on AMD iGPUs and computed so at least 4 GB stays free), KERN-02 (mitigations=off absent), KERN-03 (boot is clean: 0 failed units, llama_ok) and KERN-04 (repeat on NVIDIA, Intel and RX 570 machines, human). KERN-01 fails on v0.8.23 until items 17 and 18 are baked.

## Livepatch / rollback test findings (2026-12-10 3:00 PM, run on the v0.8.23 stick at 10.0.0.167)
Real tests were blocked by item 1 (no sudo for stickllm-test), so these were found by running the unmodified `stickllm-livepatch` logic in a throwaway sandbox (user namespace, scratch overlay, nothing on the stick changed). Fix them together with items 1 and 2.
19. Rollback cannot undo a patch that only CREATED files. The set has no manifest entries, so `stickllm-livepatch --rollback` says "no recorded files" and the new file stays on the stick. Record created files and delete them on rollback. (Runbook PATCH-10.)
20. A rejected or failed apply leaves an empty backup set that becomes "latest". After that `--rollback` with no id fails ("has no recorded files") until the date-id of the real patch is given. Do not create the backup set until the apply is accepted, or delete it on failure. Also: two applies within the same second collide on the backup folder name and crash with a FileExistsError traceback, and a corrupt gzip gives a raw traceback instead of a message. (PATCH-11.)
21. Apply is not atomic. Members are written one by one: a good file listed before a broken .py is already on the stick when the broken one is rejected, with no rollback metadata. Validate every member first, then write. (PATCH-12.)
22. No integrity check on patches: no sha256 or signature on the tarball, so a tampered but valid archive is accepted (only the path allow-list and py_compile protect it), and `--rollback` does not verify restored files by sha256 even though the commit notes say it does. Add a required or optional `--sha256 <hex>` or a detached Ed25519 signature checked with the existing update public key, and record per-file sha256 in MANIFEST.txt and verify it on rollback. (PATCH-13.) For comparison, the A/B updater's Ed25519 manifest signature and sha256 checks were tested in memory and all rejected tampered, wrong-key, malformed and http:// manifests.
23. `stickllm-updater check` run as a normal user crashes with a PermissionError traceback on /run/stickllm/update.json.tmp. Print "must run as root" instead. (A/B slot rollback could not be tested: it needs root and nothing is staged.)

## Future (not next version)
F1. Test-mode GUI test page launched from the hidden GRUB self-test entry (kernel flag): live per-check PASS/FAIL/SKIP from NEW-STICK-SELFTEST.yaml via run-selftest.py, rerun single check or group, human checks as on-screen prompts with Pass/Fail buttons, separate marked button for destructive tests, save report to settings partition or show QR. Only exists when booted from the hidden entry; normal boot unchanged.
