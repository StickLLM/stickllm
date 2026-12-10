# New stick test runbook (full self-test)

| | |
|---|---|
| First version under test | **v0.8.23** (lab/test build, Lexar stick) |
| Created | Thu Dec 10 2026 (America/Toronto) |
| Machine-readable companion | `NEW-STICK-SELFTEST.yaml` (same checks: id, cmd, expect, automated, severity) |
| Repo copy | `docs/` on `cursor/app-patches-dec8-gaps-982b` (PR #26) |
| Sources | `docs/APP-PATCH-ACCEPTANCE.md` (A–H), `docs/BOOT.md`, `docs/HARDWARE.md`, `docs/HW-BOOT-CHECKLIST.md`, `docs/MODELS.md`, `docs/FLASH-USB-RUNBOOK.md`, `docs/NEXT-0.8.23.md`, `overlay/usr/local/sbin/stickllm-livepatch`, `overlay/etc/sudoers.d/*`, `CURSOR-PROMPT-app-patches-restore.txt`, kiosk v0.8.22 gateway snapshot |

**Goal:** test everything on a new stick, written so any AI model or a script can run it end to end. It is a step toward a built-in self-test (see the last section).

**How to amend:** add a new ID at the end of the right section (keep IDs unique, never renumber), and add the same entry to the YAML. Don't delete old checks. Record PASS / FAIL / SKIP; for every FAIL keep the log lines. Items marked **(verify)** aren't confirmed on the stick yet: fix the command or expected value once checked and remove the tag.

**Judging:** each check lists an exact command and an expected result a machine can judge (exit code, grep match, HTTP status or value). `automated: yes` means it can run over SSH with no person; `no` means a person must look, listen or press a key. `blocker` = the stick fails the test; `warning` = record and continue.

**HARD RULE:** never write the SSH password, passcode or any credential in this file, the YAML, a log, a commit or a chat. Use `<PASSWORD>` only, typed at a prompt or held in a shell variable in memory.

**Where commands run:** "on the kiosk" = after `ssh -o ControlPath=~/.ssh/cm-kiosk-%r@%h stickllm@10.0.0.165` from dealcheck (known hosts `~/.ssh/known_hosts_kiosk`), unless it says "from dealcheck" or "Windows".

## 1. Before you start

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| PRE-01 | Image SHA-256 matches the bake report (Windows) | `(Get-FileHash "E:\stickllm-v0820-out\v0.8.23\StickLLM-v0.8.23.img" -Algorithm SHA256).Hash.ToLower()` | a265f69940a523065043eaedb0f14647df56f2045fdaa1b87a3cba73a8c87b7d (ISO: bd50ca71891e995d01752a4456489983164c9d6e3df82b1cc163124502858945). Image folder path for v0.8.23 (verify) | yes (Windows) | blocker |  |
| PRE-02 | Flash readback matched | `Read the flash log: grep -E 'READBACK_SHA256_(DISK\|IMG)\|OK readback sha256 match\|FLASH_EXIT' <flash log>` | Both READBACK_SHA256 lines equal the IMG hash; 'OK readback sha256 match'; FLASH_EXIT=0 | yes (Windows log) | blocker |  |

## 2. Boot and version

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| BOOT-01 | Boot menu: pick '3 Test - SSH Enabled' — Needs someone at the stick's keyboard/screen | `At the StickLLM GRUB menu choose entry 3 (Test - SSH Enabled)` | Boots with kernel flags stickllm.chat stickllm.ssh (verify) for v0.8.23 menu labels | no | blocker | A |
| BOOT-02 | Kernel command line has test-mode SSH flag | `grep -o 'stickllm\.ssh' /proc/cmdline` | exit 0 and prints stickllm.ssh | yes | blocker | A |
| BOOT-03 | Version matches v0.8.23 (gateway health JSON) | `curl -s http://127.0.0.1/api/health \| python3 -c 'import sys,json; print(json.load(sys.stdin)["version"])'` | 0.8.23 (or v0.8.23; format (verify)). Source: gateway stickllm_version() reads /opt/stickllm/ui/stickllm.json | yes | blocker | A |
| BOOT-04 | Version file on disk | `python3 -c 'import json; print(json.load(open("/opt/stickllm/ui/stickllm.json"))["version"])'` | Same value as BOOT-03 | yes | warning |  |
| BOOT-05 | Boot screen shows the v-number — Visual | `Look at the boot / READY screen` | v-number on screen = v0.8.23 | no | warning | A |
| BOOT-06 | No systemd units failed | `systemctl --failed --no-legend \| grep -c . ` | 0 (nvidia-persistenced may be listed as optional; HW-BOOT-CHECKLIST says it must not be fatal) | yes | warning |  |

## 3. Hardware detection

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| HW-01 | CPU has AVX2 | `grep -o -w avx2 /proc/cpuinfo \| sort -u` | prints avx2 (exit 0). AVX-512: grep -o -w avx512f /proc/cpuinfo (optional) | yes | blocker |  |
| HW-02 | RAM at least 16 GB (advertised minimum) | `awk '/MemTotal/ {printf "%.1f GB\n", $2/1048576}' /proc/meminfo` | >= 16 GB | yes | blocker |  |
| HW-03 | GPU detected | `lspci \| grep -iE 'vga\|3d\|display'` | At least one line naming NVIDIA or AMD (Intel if used). Known test boxes: RTX 3090, RX 570, RX 580 | yes | warning | A |
| HW-04 | NVIDIA driver loaded (NVIDIA boxes only) | `nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader` | exit 0 and one line per NVIDIA GPU. Skip on AMD-only boxes | yes | blocker (NVIDIA) / skip (AMD) | A |
| HW-05 | Vulkan works (RX 570 / AMD) | `vulkaninfo --summary 2>/dev/null \| grep -E 'deviceName\|driverName'` | Lists the AMD GPU (RADV) (verify) (use llama-server-vulkan --list-devices if vulkaninfo is missing) | yes | blocker (AMD) / warning (NVIDIA) | A |
| HW-06 | llama.cpp sees a GPU device | `llama-server --list-devices   # AMD/Intel: llama-server-vulkan --list-devices` | Shows CUDA0 or Vulkan0, not only CPU | yes | warning |  |
| HW-07 | Stick partitions present (boot + data) | `lsblk -o NAME,SIZE,LABEL,FSTYPE` | Labels STICKLLM-OSA (slot a) and STICKLLM-DATA present | yes | blocker |  |
| HW-08 | Free space on STICKLLM-DATA | `df -h /mnt/stickllm-data` | Mounted; record free space (no fixed threshold) | yes | warning |  |

## 4. Network and SSH

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| NET-01 | LAN IPv4 address present | `ip -4 -o addr show scope global` | At least one address; lab kiosk is 10.0.0.165 (verify) (DHCP may change it) | yes | blocker |  |
| NET-02 | Network devices up | `nmcli -t -f DEVICE,TYPE,STATE device` | ethernet (or wifi) device in state 'connected' | yes | warning |  |
| NET-03 | SSH reachable from dealcheck | `ssh -o ControlPath=~/.ssh/cm-kiosk-%r@%h stickllm@10.0.0.165 'echo SSH_OK'` | Prints SSH_OK, exit 0 (password from F10 or boot OSD, typed at the prompt, never saved) | yes (needs the password entered) | blocker | A |
| NET-04 | Gateway health from the LAN | `curl -sk -o /dev/null -w '%{http_code}\n' https://10.0.0.165/api/health` | 200 | yes (from dealcheck) | blocker |  |

## 5. Services and health endpoints

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| SVC-01 | List all stickllm services | `systemctl list-units --all 'stickllm-*' --no-pager` | Record the list. Known names: stickllm-agent, stickllm-dockerd, stickllm-llama, stickllm-appagent, stickllm-kokoro, stickllm-filebrowser-quantum, stickllm-filebrowser-sync, stickllm-docs, stickllm-ssh-osd, stickllm-exp-engine (verify) for the full v0.8.23 list | yes | warning |  |
| SVC-02 | Agent Zero service active | `systemctl is-active stickllm-agent` | active | yes | blocker | B |
| SVC-03 | Agent Zero health endpoint | `curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 http://127.0.0.1:5099/api/health` | 200 (ready = HTTP 200 only, not a TCP accept) | yes | blocker | B |
| SVC-04 | Docker daemon for A0 | `systemctl is-active stickllm-dockerd` | active | yes | blocker | B |
| SVC-05 | llama.cpp model server service | `systemctl is-active stickllm-llama` | active (only after a model is activated; docs/BOOT.md: no auto-load at boot) (verify) | yes | warning |  |
| SVC-06 | llama.cpp health endpoint | `curl -s --max-time 5 http://127.0.0.1:8080/health` | JSON with "status":"ok" (verify) | yes | blocker | C |
| SVC-07 | Gateway health (loopback) | `curl -s --max-time 5 http://127.0.0.1/api/health \| python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["gateway"], d["llama_ok"], d["backend"])'` | First field 'ok'; llama_ok True once a model is loaded; backend one of cuda, vulkan, cpu | yes | blocker |  |
| SVC-08 | App agent service (on demand; FIX 13) | `systemctl is-enabled stickllm-appagent; sudo -n systemctl restart stickllm-appagent; sleep 3; systemctl is-active stickllm-appagent` | disabled (on demand by design, not a FAIL), then active after the start | yes | warning | D |
| SVC-09 | App agent loopback port | `curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 http://127.0.0.1:8795/health` | 200 after SVC-08 started it (bare / is 404 even when up) | yes | warning | D |
| SVC-10 | Kokoro TTS service | `systemctl is-active stickllm-kokoro; ss -lnt \| grep -c ':8179 '` | active and port 8179 listening (verify) | yes | warning | F |
| SVC-11 | Files app (filebrowser) service | `systemctl is-active stickllm-filebrowser-quantum; ss -lnt \| grep -c ':8088 '` | active and 8088 listening (verify) | yes | warning | D |
| SVC-12 | ONLYOFFICE docs backend | `ss -lnt \| grep -c ':8083 '; curl -s http://127.0.0.1/api/docs/status` | 8083 listening; /api/docs/status returns JSON (verify) | yes | warning | E |
| SVC-13 | Node-RED add-on | `ss -lnt \| grep -E ':(1880\|8105) '` | Node-RED port listening if the add-on is installed (1880 or 8105) (verify) | yes | warning | D |

## 6. Model loading and inference

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| LLM-01 | Default model loaded (Spark X2.6 4B Q8_0) | `curl -s http://127.0.0.1:8080/v1/models` | JSON listing the loaded model (verify) | yes | blocker | C |
| LLM-02 | Backend in use | `grep -hE '^(STICKLLM_)?[Bb][Aa][Cc][Kk][Ee][Nn][Dd]=' /run/stickllm/llama-runtime.env /run/stickllm/cuda.env 2>/dev/null` | backend=cuda or vulkan on GPU boxes; cpu only if no GPU | yes | warning | A |
| LLM-03 | Short inference on the GPU backend | `curl -s http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' -d '{"messages":[{"role":"user","content":"Reply with the single word: pong"}],"max_tokens":16}'` | JSON with choices[0].message.content non-empty; record seconds taken | yes | blocker | C |
| LLM-04 | GPU actually used for inference | `nvidia-smi --query-gpu=memory.used --format=csv,noheader   # AMD: check llama log for Vulkan device` | Memory used > 0 MiB on the GPU (docs/BOOT.md: 0 MiB means CUDA never attached) | yes | warning | A |
| LLM-05 | Short inference on CPU backend | `Restart llama on CPU only (how to force CPU: (verify)), then repeat LLM-03` | Non-empty reply; slower than GPU is expected | partly (needs a way to force CPU) | warning |  |
| LLM-06 | Qwen3.5-9B 64K config card — UI action | `In Models, select the saved Qwen3.5-9B 64K card (q8_0 cache, flash-attn, mmproj on CPU) and Activate` | Loads with no "won't run in 64K" error; then LLM-03 returns a reply | no | warning | C |

## 7. Agent Zero and kiosk UI

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| KIOSK-01 | Kiosk UI page served | `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/` | 200 | yes | blocker |  |
| KIOSK-02 | UI boot ready marker | `curl -s http://127.0.0.1/api/ui-boot` | Reports ready (ui-boot.ready) (verify) | yes | warning |  |
| KIOSK-03 | Kiosk browser on the stick's screen — Visual | `Look at the stick's monitor` | Kiosk UI visible, keyboard works | no | blocker |  |
| KIOSK-04 | Agent Zero reachable through the gateway | `curl -s http://127.0.0.1/api/agent/status` | JSON status healthy/running, no hang (verify) | yes | warning | B |
| KIOSK-05 | Agent Zero simple task + app_act — Chat interaction | `In the Agent Zero chat: a simple question, then an app action (e.g. open Solitaire)` | Answer returned; app opens | no | blocker | B |

## 8. Apps, Office, Vision, Audio

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| APP-01 | Solitaire via App agent — UI | `Open Solitaire; App agent 'play'; legal/illegal move` | STATE contains "LEGAL MOVES"; first legal move copied; legal accepted, illegal refused | no | warning | D |
| APP-02 | Files delete via App agent — UI | `Create a.txt; ask 'delete a.txt'` | a.txt gone | no | warning | D |
| APP-03 | Notepad save as — UI | `Notepad: 'write eggs' then 'save as groceries.txt'` | ~/groceries.txt exists, no alert dialog | no | warning | D |
| APP-04 | Calculator — UI | `'12 times 7' twice` | 84 both times | no | warning | D |
| APP-05 | Node-RED / Slides / Browser — UI | `One basic action each from the shipped manual` | Action succeeds | no | warning | D |
| APP-06 | Office docs and slides — UI | `Open a doc, type, save; open slides` | Saved; no slides restart loop | no | warning | E |
| APP-07 | Vision — UI | `Ask one question about an image` | Answer returned | no | warning | F |
| APP-08 | Audio: Kokoro TTS — Listen | `Have TTS speak a short sentence` | Audio plays | no | warning | F |

## 9. Test-mode sudo allow-list

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| SUDO-01 | Test-mode sudoers file present (test mode ON) | `ls -l /etc/sudoers.d/stickllm-testmode` | Exists, mode 0440, root root (verify) (listing may need root) | yes | blocker | G |
| SUDO-02 | Allowed: restart a stickllm service | `sudo -n systemctl restart stickllm-appagent; echo rc=$?` | rc=0 | yes | blocker | G |
| SUDO-03 | Allowed: status of stickllm services | `sudo -n systemctl status stickllm-agent --no-pager >/dev/null; echo rc=$?` | rc=0 (or 3 if inactive, but not a sudo refusal) | yes | warning | G |
| SUDO-04 | Refused: shell | `sudo -n bash -c true; echo rc=$?` | rc != 0 and 'a password is required' / 'not allowed' | yes | blocker | G |
| SUDO-05 | Refused: read /etc/shadow | `sudo -n cat /etc/shadow >/dev/null; echo rc=$?` | rc != 0 | yes | blocker | G |
| SUDO-06 | List what sudo allows | `sudo -n -l` | Only: systemctl restart stickllm-*, systemctl status stickllm-*, /usr/local/sbin/stickllm-livepatch (plus any pre-existing helper alias from /etc/sudoers.d/stickllm, e.g. stickllm-status (verify)) | yes | blocker | G |
| SUDO-07 | Test mode OFF removes the allow-list | `Turn test mode off, reboot, then: sudo -n -l` | /etc/sudoers.d/stickllm-testmode gone; sudo -n -l lists nothing | partly (reboot + mode change by human) | blocker | G |

## 10. Livepatch apply and rollback

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| PATCH-01 | Build a harmless smoke-test archive | `mkdir -p /home/stickllm-test/livepatch/stage/usr/local/share/stickllm && echo 'selftest' > /home/stickllm-test/livepatch/stage/usr/local/share/stickllm/selftest-smoke.txt && tar -C /home/stickllm-test/livepatch/stage -czf /home/stickllm-test/livepatch/selftest-smoke.tgz usr/local/share/stickllm/selftest-smoke.txt` | Archive created; members are relative paths under an allowed dir (as the livepatch source requires). Note: if the target is new, rollback has no original to restore (verify) | yes | warning |  |
| PATCH-02 | Apply | `sudo -n stickllm-livepatch /home/stickllm-test/livepatch/selftest-smoke.tgz` | exit 0; prints 'ok: patched N file(s); backup <date-id>' | yes | blocker | G |
| PATCH-03 | List backup sets | `sudo -n stickllm-livepatch --list` | Shows the <date-id> from PATCH-02 and its files | yes | warning | G |
| PATCH-04 | Patched file content | `cat /usr/local/share/stickllm/selftest-smoke.txt` | selftest | yes | warning |  |
| PATCH-05 | Rollback | `sudo -n stickllm-livepatch --rollback <date-id>` | exit 0; prints 'ok: restored N file(s) from <date-id>' | yes | blocker | G |
| PATCH-06 | Rollback restored originals (sha256) | `For a replaced existing file: sha256sum <target> compared with the pre-patch hash recorded before PATCH-02` | Hashes equal. For a newly created file, rollback behaviour (verify) | yes | blocker | G |
| PATCH-07 | Rejects a target outside allowed dirs | `Archive containing etc/hostname in /home/stickllm-test/livepatch/: sudo -n stickllm-livepatch /home/stickllm-test/livepatch/bad-outside.tgz` | Non-zero exit; 'target outside allowed dirs' | yes | blocker | G |
| PATCH-08 | Rejects '..' path | `sudo -n stickllm-livepatch /home/stickllm-test/livepatch/../livepatch/selftest-smoke.tgz` | Non-zero exit; "rejected path with '..'" | yes | blocker | G |
| PATCH-09 | Clean up smoke file | `Remove /usr/local/share/stickllm/selftest-smoke.txt if rollback left it (verify)` | Gone | yes | warning |  |

Notes: livepatch only takes archives under `/home/stickllm-test/livepatch/`; allowed targets are `/usr/local/lib/stickllm_appagent/`, `/usr/local/share/stickllm/` and `/opt/stickllm/ui/apps/`. Backups go to `/root/stickllm-patch-backup-<date-id>/` and changes are logged to `/var/log/stickllm-livepatch.log`. After apply or rollback, restart the affected service (`sudo -n systemctl restart stickllm-appagent`). Copy an archive from dealcheck with `scp` to `~/livepatch/`.

## 11. Security

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| SEC-01 | Boot OSD shows the test-mode password — Visual | `Watch the boot screen (~8 s into boot)` | SSH user + password shown (kept on purpose as fallback) | no | blocker | H |
| SEC-02 | F10 shows the password above the kiosk — Visual | `Press F10 on the stick's own keyboard` | Full-screen SSH user + password above the kiosk browser, same as boot OSD; hides after 60 s or Esc | no | blocker | H |
| SEC-03 | F10 with test mode OFF — Visual | `Test mode off: press F10` | 'Test mode is off' | no | warning | H |
| SEC-04 | F10/secrets endpoint refused from the LAN | `From dealcheck: curl -sk -o /dev/null -w '%{http_code}\n' https://10.0.0.165/<f10-endpoint>` | Refused (403 or 404). Exact endpoint path (verify) | yes (from dealcheck) | blocker | H |
| SEC-05 | Password absent from logs and journal | `Type the password into a hidden shell variable (read -rs PW), then: journalctl -b 2>/dev/null \| grep -cF -- "$PW"; grep -rcF -- "$PW" /var/log 2>/dev/null; unset PW` | All counts 0. Some logs are root-only; without root this is partial (verify) | yes (password supplied in memory) | blocker | H |
| SEC-06 | Password absent from gateway / API responses on the LAN | `From dealcheck: curl -sk https://10.0.0.165/api/health and curl -sk https://10.0.0.165/ ; grep for the password in memory` | 0 matches (HARD RULE v0.8.21: no credentials in /api/health) | yes (from dealcheck) | blocker | H |
| SEC-07 | Root has no usable password | `passwd -S root` | Second field L (locked) or NP (no password) (verify); may need root to run | yes | blocker |  |
| SEC-08 | Release images have no maintenance SSH / test-mode sudo | `Only for release builds: check /etc/stickllm/release-no-maintenance-ssh and absence of /etc/sudoers.d/stickllm-testmode` | Release marker present; sudoers file absent. Skip for v0.8.23 lab build | yes | warning |  |

For SEC-05/SEC-06, never echo the password or put it on a command line that is saved to history. Use `read -rs PW` (hidden input), grep with `"$PW"`, then `unset PW`. The kiosk v0.8.22 snapshot predates FIX 8, so the F10 endpoint path is unknown here (verify).

## 12. Persistence across reboot

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| PERS-01 | Livepatch is lost on cold boot (expected) | `Before reboot record livepatch state; cold boot; sudo -n stickllm-livepatch --list` | Backup sets under /root may be gone because the live root is reset on cold boot (verify). Fixes must be baked | partly (reboot) | warning |  |
| PERS-02 | DATA partition content survives | `Before reboot: ls -la /mnt/stickllm-data > /home/stickllm/persist-before.txt (home is on DATA (verify)). After reboot: diff /home/stickllm/persist-before.txt <(ls -la /mnt/stickllm-data)` | diff exit 0 (same entries: vault, models, addons on DATA) | partly (reboot) | warning |  |
| PERS-03 | SSH password changes on reboot — Visual | `Compare F10 user after reboot with before (visually)` | New password; old one no longer works | no | warning |  |
| PERS-04 | Services come back after reboot | `Re-run SVC-02, SVC-03, SVC-07, KIOSK-01 after reboot` | Same results as before | yes after reboot | blocker |  |
| PERS-05 | Test-mode sudo still present if test mode is still on | `After reboot in test mode: sudo -n -l` | Allow-list present | yes after reboot | warning | G |

## 13. Acceptance A–H mapped to check IDs

| Acceptance | Item | Check IDs | Result |
|---|---|---|---|
| A | Boot: v-number matches; NVIDIA driver on NVIDIA boxes; Vulkan on RX 570; test-mode SSH works | BOOT-01, BOOT-02, BOOT-03, BOOT-05, HW-03, HW-04, HW-05, LLM-02, LLM-04, NET-03 | |
| B | Agent Zero: starts with no hang; simple task; app_act works | SVC-02, SVC-03, SVC-04, KIOSK-04, KIOSK-05 | |
| C | Models: Qwen3.5-9B 64K config card loads; Spark default still loads | SVC-06, LLM-01, LLM-03, LLM-06 | |
| D | Apps: Solitaire LEGAL MOVES + play; Files delete; Notepad save as; Calculator; Node-RED/Slides/Browser | SVC-08, SVC-09, SVC-11, SVC-13, APP-01, APP-02, APP-03, APP-04, APP-05 | |
| E | Office: open doc, type, save; slides no restart loop | SVC-12, APP-06 | |
| F | Vision: one image; Audio: Kokoro TTS | SVC-10, APP-07, APP-08 | |
| G | Test-mode sudo (FIX 7) works as specified, gone after test mode off | SUDO-01, SUDO-02, SUDO-03, SUDO-04, SUDO-05, SUDO-06, SUDO-07, PATCH-02, PATCH-03, PATCH-05, PATCH-06, PATCH-07, PATCH-08, PERS-05 | |
| H | F10 (FIX 8) shows password on top of kiosk browser, matching boot OSD, in no log or remote response | SEC-01, SEC-02, SEC-03, SEC-04, SEC-05, SEC-06 | |

Output file for the acceptance record: `E:\stickllm-manuals\ACCEPTANCE-<version>.md` (PASS/FAIL table, log for each FAIL).

## 14. Results

| Date | Version | Build kind | Image SHA-256 (short) | Tester | Blockers failed | Warnings failed | Overall | Notes |
|------|---------|------------|-----------------------|--------|-----------------|-----------------|---------|-------|
| 2026-12-10 | v0.8.23 | lab/test | img `a265f699…7b7d` | | | | | |
| | | | | | | | | |

Per-check results:

| ID | Result (PASS/FAIL/SKIP) | Observed | Log / notes |
|----|-------------------------|----------|-------------|
| PRE-01 | | | |
| PRE-02 | | | |
| BOOT-01 | | | |
| BOOT-02 | | | |
| BOOT-03 | | | |
| BOOT-04 | | | |
| BOOT-05 | | | |
| BOOT-06 | | | |
| HW-01 | | | |
| HW-02 | | | |
| HW-03 | | | |
| HW-04 | | | |
| HW-05 | | | |
| HW-06 | | | |
| HW-07 | | | |
| HW-08 | | | |
| NET-01 | | | |
| NET-02 | | | |
| NET-03 | | | |
| NET-04 | | | |
| SVC-01 | | | |
| SVC-02 | | | |
| SVC-03 | | | |
| SVC-04 | | | |
| SVC-05 | | | |
| SVC-06 | | | |
| SVC-07 | | | |
| SVC-08 | | | |
| SVC-09 | | | |
| SVC-10 | | | |
| SVC-11 | | | |
| SVC-12 | | | |
| SVC-13 | | | |
| LLM-01 | | | |
| LLM-02 | | | |
| LLM-03 | | | |
| LLM-04 | | | |
| LLM-05 | | | |
| LLM-06 | | | |
| KIOSK-01 | | | |
| KIOSK-02 | | | |
| KIOSK-03 | | | |
| KIOSK-04 | | | |
| KIOSK-05 | | | |
| APP-01 | | | |
| APP-02 | | | |
| APP-03 | | | |
| APP-04 | | | |
| APP-05 | | | |
| APP-06 | | | |
| APP-07 | | | |
| APP-08 | | | |
| SUDO-01 | | | |
| SUDO-02 | | | |
| SUDO-03 | | | |
| SUDO-04 | | | |
| SUDO-05 | | | |
| SUDO-06 | | | |
| SUDO-07 | | | |
| PATCH-01 | | | |
| PATCH-02 | | | |
| PATCH-03 | | | |
| PATCH-04 | | | |
| PATCH-05 | | | |
| PATCH-06 | | | |
| PATCH-07 | | | |
| PATCH-08 | | | |
| PATCH-09 | | | |
| SEC-01 | | | |
| SEC-02 | | | |
| SEC-03 | | | |
| SEC-04 | | | |
| SEC-05 | | | |
| SEC-06 | | | |
| SEC-07 | | | |
| SEC-08 | | | |
| PERS-01 | | | |
| PERS-02 | | | |
| PERS-03 | | | |
| PERS-04 | | | |
| PERS-05 | | | |

## 15. Findings (append; don't delete)

- 2026-12-10: runbook created for v0.8.23, then widened to a full new-stick self-test with IDs and a YAML companion.
- Known issue carried over: on v0.8.22 a second GPU caused a lockup and a white screen (parked). Boot with one GPU.

## 16. Future: built-in self-test (IDEA ONLY — not implemented, needs a bake)

- Add a hidden GRUB menu entry **"Self-test"**, shown by holding **Shift** or pressing **Esc** at boot.
- It boots normally, with the kernel flag `stickllm.selftest=1` added.
- A small service checks for that flag and runs the **automated** checks from `NEW-STICK-SELFTEST.yaml` (skipping the human-only ones, or listing them as "needs human").
- It shows a full-screen pass/fail summary on the kiosk and saves a report to the stick, e.g. `/var/log/stickllm-selftest/<date>.json`.
- The report contains no secrets (HARD RULE): check IDs, PASS/FAIL, and non-secret observed values only.
- No second machine is needed.
- Status: idea only. Not implemented. Needs a bake.
