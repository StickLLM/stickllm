# New stick test runbook (full self-test)

| | |
|---|---|
| First version under test | **v0.8.23** (lab/test build, Lexar stick); updated for **v0.8.24** |
| Created | Thu Dec 10 2026 (America/Toronto) |
| Machine-readable companion | `NEW-STICK-SELFTEST.yaml` (same checks: id, cmd, expect, automated, severity) |
| Repo copy | `docs/` on `cursor/app-patches-dec8-gaps-982b` (PR #26) |
| Sources | `docs/APP-PATCH-ACCEPTANCE.md` (A–H), `docs/BOOT.md`, `docs/HARDWARE.md`, `docs/HW-BOOT-CHECKLIST.md`, `docs/MODELS.md`, `docs/FLASH-USB-RUNBOOK.md`, `docs/NEXT-0.8.23.md`, `docs/NEXT-0.8.24.md`, `overlay/usr/local/sbin/stickllm-livepatch`, `overlay/etc/sudoers.d/*`, `CURSOR-PROMPT-app-patches-restore.txt`, kiosk v0.8.22 gateway snapshot |

**Goal:** test everything on a new stick, written so any AI model or a script can run it end to end. From v0.8.24 the automated part is also baked in as a hidden GRUB self-test (section 16).

**How to amend:** add a new ID at the end of the right section (keep IDs unique, never renumber), and add the same entry to the YAML. Don't delete old checks. Record PASS / FAIL / SKIP; for every FAIL keep the log lines. Items marked **(verify)** aren't confirmed on the stick yet: fix the command or expected value once checked and remove the tag.

**Judging:** each check lists an exact command and an expected result a machine can judge (exit code, grep match, HTTP status or value). `automated: yes` means it can run over SSH with no person; `no` means a person must look, listen or press a key. `blocker` = the stick fails the test; `warning` = record and continue.

**HARD RULE:** never write the SSH password, passcode or any credential in this file, the YAML, a log, a commit or a chat. Use `<PASSWORD>` only, typed at a prompt or held in a shell variable in memory.

**Where commands run:** "on the kiosk" = after `ssh -o ControlPath=~/.ssh/cm-kiosk-%r@%h -o UserKnownHostsFile=~/.ssh/known_hosts_kiosk_v0823 stickllm-test@10.0.0.165` from dealcheck (known hosts file is per stick: `~/.ssh/known_hosts_kiosk_v0823` for v0.8.23; the SSH user is **`stickllm-test`**, not `stickllm`), unless it says "from dealcheck" or "Windows".

> **Runner:** `tools/selftest/run-selftest.py` (repo; baked on the stick at `/usr/local/share/stickllm/selftest/`) runs the `automated: yes` checks from dealcheck over an existing SSH master: `python3 run-selftest.py --host <kiosk ip> --control-path '~/.ssh/cm-kiosk-%r@%h' --known-hosts <per-stick known_hosts file> --json report.json`. The known-hosts file is per stick (`known_hosts_kiosk_v0823`, `known_hosts_kiosk_test2`). It skips human, reboot, destructive and password-needing checks, and never prompts for a password. `--destructive --sign-seed <seed file>` adds SUDO-02 and PATCH-01..13: the runner builds the test archives on the PC, signs them with the update key seed (never sent to the stick or printed) and copies only archives + `.sig` files. `--local` runs on the stick itself (as root it runs each check as `stickllm-test`); `--destructive` is refused with `--local`.

## 1. Before you start

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| PRE-01 | Image SHA-256 matches the bake report (Windows) | `(Get-FileHash "E:\stickllm-v0820-out\v0.8.24\StickLLM-v0.8.24.img" -Algorithm SHA256).Hash.ToLower()` | Equals the IMG SHA-256 in the v0.8.24 bake report (checksums/v0.8.24.sha256); ISO likewise | yes (Windows) | blocker |  |
| PRE-02 | Flash readback matched | `Read the flash log: grep -E 'READBACK_SHA256_(DISK\|IMG)\|OK readback sha256 match\|FLASH_EXIT' E:\stickllm-v0820-out\flash-v0824-elev.log` | Both READBACK_SHA256 lines equal the IMG hash; 'OK readback sha256 match'; FLASH_EXIT=0 | yes (Windows log) | blocker |  |

## 2. Boot and version

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| BOOT-01 | Boot menu: pick '3 Test - SSH Enabled' — Needs someone at the stick's keyboard/screen | `At the StickLLM GRUB menu choose entry 3 (Test - SSH Enabled)` | Boots with kernel flags stickllm.chat stickllm.ssh (confirmed on v0.8.23 via /proc/cmdline; exact menu label text not seen) | no | blocker | A |
| BOOT-02 | Kernel command line has test-mode SSH flag | `grep -o 'stickllm\.ssh' /proc/cmdline` | exit 0 and prints stickllm.ssh | yes | blocker | A |
| BOOT-03 | Version matches v0.8.23 (gateway health JSON) | `curl -s http://127.0.0.1/api/health \| python3 -c 'import sys,json; print(json.load(sys.stdin)["version"])'` | 0.8.23 (no 'v' prefix; confirmed). Source: gateway stickllm_version() reads /opt/stickllm/ui/stickllm.json | yes | blocker | A |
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
| HW-05 | Vulkan works (RX 570 / AMD) | `vulkaninfo --summary 2>/dev/null \| grep -E 'deviceName\|driverName'` | llama_load.devices contains Vulkan0 (confirmed on RX 570). Plain `vulkaninfo` as the SSH user only shows llvmpipe because stickllm-test is not in the render group (by design) | yes | blocker (AMD) / warning (NVIDIA) | A |
| HW-06 | llama.cpp sees a GPU device | `ps -eo args | grep -o -E 'llama-server(-vulkan|-cpu)? .*--device [A-Za-z0-9]+' | head -1   # binaries live in /opt/stickllm/bin and are not on PATH for the SSH user` | Shows CUDA0 or Vulkan0, not only CPU | yes | warning |  |
| HW-07 | Stick partitions present (boot + data) | `lsblk -o NAME,SIZE,LABEL,FSTYPE` | Labels STICKLLM-OSA (slot a) and STICKLLM-DATA present | yes | blocker |  |
| HW-08 | Free space on STICKLLM-DATA | `df -h /mnt/stickllm-data` | Mounted; record free space (no fixed threshold) | yes | warning |  |
| HW-09 | Boot stick USB link speed (USB 3 = 5000M or more) | `d=$(readlink -f /sys/block/sda); u=$(echo "$d" | sed -E 's#(.*/usb[0-9]+/[0-9]+-[0-9]+).*#\1#'); echo "stick_dev=$(basename $u) speed=$(cat $u/speed)"` | speed >= 5000 (USB 3). 480 = USB 2 link: port, cable or stick fault, not a detection bug | yes | warning |  |

## 4. Network and SSH

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| NET-01 | LAN IPv4 address present | `ip -4 -o addr show scope global` | At least one address; lab kiosk: 10.0.0.165 on Wi-Fi (first run), 10.0.0.167 on Ethernet (second run); DHCP decides. The runner takes --host | yes | blocker |  |
| NET-02 | Network devices up | `nmcli -t -f DEVICE,TYPE,STATE device` | ethernet (or wifi) device in state 'connected' | yes | warning |  |
| NET-03 | SSH reachable from dealcheck | `ssh -o ControlPath=~/.ssh/cm-kiosk-%r@%h -o UserKnownHostsFile=~/.ssh/known_hosts_kiosk_v0823 stickllm-test@10.0.0.165 'echo SSH_OK'` | Prints SSH_OK, exit 0 (password from F10 or boot OSD, typed at the prompt, never saved) | yes (needs the password entered) | blocker | A |
| NET-04 | Gateway health from the LAN | `curl -sk -o /dev/null -w '%{http_code}\n' https://10.0.0.165/api/health` | 200 | yes (from dealcheck) | blocker |  |

## 5. Services and health endpoints

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| SVC-01 | List all stickllm services | `systemctl list-units --all 'stickllm-*' --no-pager` | Record the list. Units seen on v0.8.23: stickllm-agent, -agent-install, -appagent, -console-setup, -control, -dockerd, -exp-engine, -experimental-host, -filebrowser-quantum, -filebrowser-sync, -files, -firstboot, -gpu-skip, -journal-persist, -kiosk, -kokoro, -llama, -local, -methodc-peer, -nvidia, -os-commit, -pipewire, -ssh, -ssh-hotkey, -ssh-prep, -ssh-sessiond, -sticklink-ensure-identity, -strata-openai, -ui (gateway on :80), -usb, -web-mode (no stickllm-docs or stickllm-ssh-osd unit) | yes | warning |  |
| SVC-02 | Agent Zero service active | `systemctl is-active stickllm-agent` | active | yes | blocker | B |
| SVC-03 | Agent Zero health endpoint | `curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 http://127.0.0.1:5099/api/health` | 200 (ready = HTTP 200 only, not a TCP accept) | yes | blocker | B |
| SVC-04 | Docker daemon for A0 | `systemctl is-active stickllm-dockerd` | active | yes | blocker | B |
| SVC-05 | llama.cpp model server service | `systemctl is-active stickllm-llama` | active only after the startup model has finished copying USB->RAM (slower on a USB 2 link); inactive before that | yes | warning |  |
| SVC-06 | llama.cpp health endpoint | `curl -s --max-time 5 http://127.0.0.1:8080/health` | JSON {"status":"ok"} (confirmed; refused while the model is still staging) | yes | blocker | C |
| SVC-07 | Gateway health (loopback) | `curl -s --max-time 5 http://127.0.0.1/api/health \| python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["gateway"], d["llama_ok"], d["backend"])'` | First field 'ok'; llama_ok True once a model is loaded; backend one of cuda, vulkan, cpu | yes | blocker |  |
| SVC-08 | App agent service | `systemctl is-active stickllm-appagent` | active (item 14: the app agent is enabled at boot; stickllm-appagent-llm stays on demand) | yes | blocker | D |
| SVC-09 | App agent loopback port | `curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 http://127.0.0.1:8795/health` | 200 from /health (the bare / path is 404 even when the app agent is up). Use /health | yes | warning | D |
| SVC-10 | Kokoro TTS service | `systemctl is-active stickllm-kokoro; ss -lnt \| grep -c ':8179 '` | active and port 8179 listening (confirmed) | yes | warning | F |
| SVC-11 | Files app (filebrowser) service | `systemctl is-active stickllm-filebrowser-quantum; ss -lnt \| grep -c ':8088 '` | active and 8088 listening (confirmed) | yes | warning | D |
| SVC-12 | ONLYOFFICE docs backend | `ss -lnt \| grep -c ':8083 '; curl -s http://127.0.0.1/api/docs/status` | JSON from /api/docs/status (confirmed; state not_installed when the Office add-on is absent). 8083 listens only once installed | yes | warning | E |
| SVC-13 | Node-RED add-on | `ss -lnt \| grep -E ':(1880\|8105) '` | Node-RED port listening if the add-on is installed (1880 or 8105). Skip if not installed (it was not on v0.8.23) | yes | warning | D |

## 6. Model loading and inference

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| LLM-01 | Default model loaded (Spark X2.6 4B Q8_0) | `curl -s http://127.0.0.1:8080/v1/models` | JSON {"models":[{"name":"<path of staged model>",...}]} (confirmed) | yes | blocker | C |
| LLM-02 | Backend in use | `grep -h 'STICKLLM_BACKEND=' /run/stickllm/cuda.env` | STICKLLM_BACKEND=cuda or vulkan on GPU boxes; cpu only if no GPU (vulkan on RX 570; /run/stickllm/llama-runtime.env does not exist) | yes | warning | A |
| LLM-03 | Short inference on the GPU backend | `curl -s http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' -d '{"messages":[{"role":"user","content":"Reply with the single word: pong"}],"max_tokens":256}'` | JSON with choices[0].message.content non-empty (use max_tokens 256: at 16 the model spends its tokens on reasoning and content is empty); record seconds taken | yes | blocker | C |
| LLM-04 | GPU actually used for inference | `nvidia-smi --query-gpu=memory.used --format=csv,noheader   # AMD: check llama log for Vulkan device` | Memory used > 0 MiB on the GPU (docs/BOOT.md: 0 MiB means CUDA never attached) | yes | warning | A |
| LLM-05 | Short inference on CPU backend | `Restart llama on CPU only (how to force CPU: (verify)), then repeat LLM-03` | Non-empty reply; slower than GPU is expected | partly (needs a way to force CPU) | warning |  |
| LLM-06 | Qwen3.5-9B 64K config card — UI action | `In Models, select the saved Qwen3.5-9B 64K card (q8_0 cache, flash-attn, mmproj on CPU) and Activate` | Loads with no "won't run in 64K" error; then LLM-03 returns a reply | no | warning | C |

## 7. Agent Zero and kiosk UI

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| KIOSK-01 | Kiosk UI page served | `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1/` | 200 | yes | blocker |  |
| KIOSK-02 | UI boot ready marker | `test -f /run/stickllm/ui-boot.ready && cat /run/stickllm/ui-boot.ready` | File exists and holds a UTC timestamp (/api/ui-boot does not exist: 404) | yes | warning |  |
| KIOSK-03 | Kiosk browser on the stick's screen — Visual | `Look at the stick's monitor` | Kiosk UI visible, keyboard works | no | blocker |  |
| KIOSK-04 | Agent Zero reachable through the gateway | `curl -s http://127.0.0.1/api/agent/status` | JSON ok:true; state running once Agent Zero is installed (state=installing while the image unpacks) | yes | warning | B |
| KIOSK-05 | Agent Zero simple task + app_act — Chat interaction | `In the Agent Zero chat: a simple question, then an app action (e.g. open Solitaire)` | Answer returned; app opens | no | blocker | B |
| KIOSK-06 | While Agent Zero installs/starts the kiosk shows progress, not an error | `curl -s http://127.0.0.1/api/agent/status | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["state"], d.get("message"))'` | state is installing or starting with a progress message at every moment, never 'error' or 'monitor stopped'. v0.8.23 FAILS: state flipped to error 'Agent Zero status monitor stopped' during startup and Nink got an error starting it | yes | warning | B |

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

> **v0.8.24:** `stickllm-ssh-bootstrap` writes `/etc/sudoers.d/stickllm-testmode` on `stickllm.ssh` boots only: NOPASSWD for `stickllm-test` on an explicit list (no wildcards): `/usr/bin/systemctl restart <unit>` and `status <unit>` for appagent, appagent-llm, control, ui, llama, kiosk, agent, files, filebrowser-quantum, kokoro, whisper, docs; `/usr/local/sbin/stickllm-livepatch`; `stickllm-updater check|install|commit|status`. Nothing else. The kiosk user `stickllm` keeps its baked helper list (wifi, vault, status, …) but no longer `stickllm-hotfix`.

> **v0.8.23 run (2026-12-10): FAILED.** The NOPASSWD rule in `stickllm-ssh-bootstrap` is for user `stickllm` (kiosk), but SSH logs in as `stickllm-test`, which only has `ALL` with a password each time. SUDO-02/03/06 fail and section 10 cannot run. Until fixed, these checks need the kiosk user or a password (never record it).

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| SUDO-01 | Test-mode sudoers file present (stickllm.ssh boot) | `ls -l /etc/sudoers.d/stickllm-testmode` | Exists, mode 0440, root root. Grants NOPASSWD to the SSH user stickllm-test only, as an explicit list (no wildcards) | yes | blocker | G |
| SUDO-02 | Allowed: restart a stickllm service | `sudo -n systemctl restart stickllm-appagent; echo rc=$?` | rc=0 | yes | blocker | G |
| SUDO-03 | Allowed: status of stickllm services | `sudo -n systemctl status stickllm-agent >/dev/null; echo rc=$?` | rc=0 (or 3 if inactive, but not a sudo refusal). Extra arguments such as --no-pager are refused by design | yes | warning | G |
| SUDO-04 | Refused: shell | `sudo -n bash -c true; echo rc=$?` | rc != 0 and 'a password is required' / 'not allowed' | yes | blocker | G |
| SUDO-05 | Refused: read /etc/shadow | `sudo -n cat /etc/shadow >/dev/null; echo rc=$?` | rc != 0 | yes | blocker | G |
| SUDO-06 | List what sudo allows | `sudo -n -l` | Only: /usr/bin/systemctl restart <unit> and status <unit> for the listed StickLLM units (appagent, appagent-llm, control, ui, llama, kiosk, agent, files, filebrowser-quantum, kokoro, whisper, docs), /usr/local/sbin/stickllm-livepatch, stickllm-updater check / install / commit / status. No '*' anywhere; no stickllm-hotfix | yes | blocker | G |
| SUDO-07 | Test mode OFF removes the allow-list | `Turn test mode off, reboot, then: sudo -n -l` | /etc/sudoers.d/stickllm-testmode gone (stickllm-ssh-bootstrap removes it on non-test boots); sudo -n -l as stickllm-test lists nothing | partly (reboot + mode change by human) | blocker | G |
| SUDO-08 | Refused: extra unit names after an allowed one | `sudo -n systemctl restart stickllm-docs sshd; echo rc=$?` | rc != 0 (security review A: no wildcard can match 'stickllm-x sshd') | yes | blocker | G |
| SUDO-09 | stickllm-hotfix is not passwordless for anyone | `grep -c stickllm-hotfix /etc/sudoers.d/stickllm; sudo -n /usr/local/bin/stickllm-hotfix --help >/dev/null 2>&1; echo rc=$?` | first line 0 (not in the kiosk user's baked sudoers) and rc != 0 (security review B) | yes | blocker | G |

## 10. Livepatch apply and rollback

> **Running these:** `python3 run-selftest.py --destructive ...` runs SUDO-02 and PATCH-01..13 through `patch_suite.sh` (harmless files under /usr/local/share/stickllm; SUDO-02 restarts stickllm-appagent). A check that cannot run because of permissions is reported BLOCKED with the reason. Needs `sudo -n` for the SSH user (fix-list item 1) and the update key seed (`--sign-seed`); without the seed the PATCH checks are BLOCKED.

> **v0.8.23 run: blocked.** `/home/stickllm/livepatch` is not writable by `stickllm-test` and `sudo -n stickllm-livepatch` asks for a password. Rollback and the sha256 check were NOT validated.

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| PATCH-01 | Build a harmless smoke-test archive | `Built and signed on the PC by run-selftest.py --sign-seed (patch_suite.sh): selftest-smoke.tgz + .sig copied to /home/stickllm-test/livepatch/` | Archive + detached Ed25519 signature present; members are relative paths under an allowed dir | yes | warning |  |
| PATCH-02 | Apply | `sudo -n stickllm-livepatch --sha256 <hex> /home/stickllm-test/livepatch/selftest-smoke.tgz` | exit 0; prints 'ok: patched N file(s); backup <date-id>' | yes | blocker | G |
| PATCH-03 | List backup sets | `sudo -n stickllm-livepatch --list` | Shows the <date-id> from PATCH-02 and its files | yes | warning | G |
| PATCH-04 | Patched file content | `cat /usr/local/share/stickllm/selftest-smoke.txt` | selftest | yes | warning |  |
| PATCH-05 | Rollback | `sudo -n stickllm-livepatch --rollback <date-id>` | exit 0; prints 'ok: restored N file(s) from <date-id>' | yes | blocker | G |
| PATCH-06 | Rollback restored originals (sha256) | `For a replaced existing file: sha256sum <target> compared with the pre-patch hash recorded before PATCH-02` | Hashes equal; rollback checks every recorded sha256 before and after restoring | yes | blocker | G |
| PATCH-07 | Rejects a target outside allowed dirs | `Signed archive containing etc/hostname in /home/stickllm-test/livepatch/, and an archive outside /home/stickllm-test/livepatch/: both refused` | Non-zero exit; 'target outside allowed dirs' / archive must be in the livepatch dir | yes | blocker | G |
| PATCH-08 | Rejects '..' path | `sudo -n stickllm-livepatch --sha256 <hex> /home/stickllm-test/livepatch/../livepatch/selftest-smoke.tgz; and a member path with '..'` | Non-zero exit; "rejected path with '..'" | yes | blocker | G |
| PATCH-09 | Clean up smoke file | `After the suite rolls back its sets: ls /usr/local/share/stickllm/selftest-*` | Nothing left behind | yes | warning |  |
| PATCH-10 | Rollback of a set that CREATED a file removes it | `Run by run-selftest.py --destructive (patch_suite.sh): apply an archive that creates a file, then sudo -n stickllm-livepatch --rollback <date-id>` | rollback rc 0 and the created file is gone (create-only sets are recorded in MANIFEST) | yes (--destructive) | blocker | G |
| PATCH-11 | Rollback-latest still works after a rejected apply | `--destructive suite: apply good patch, apply a broken one (rejected), then --rollback with no id` | The good patch is rolled back; a rejected apply leaves no backup set | yes (--destructive) | blocker | G |
| PATCH-12 | Apply is all-or-nothing | `--destructive suite: archive with a good file then a broken .py` | Nothing is written when any member is rejected (all members validated before the first write) | yes (--destructive) | blocker | G |
| PATCH-13 | Archive integrity: sha256 / signature | `--destructive suite: tampered archive, wrong-key signature, missing .sig, wrong --sha256, no --sha256` | All five refused with a one-line error; only an archive whose sha256 matches --sha256 AND whose .sig verifies with the baked update public key is applied | yes (--destructive) | blocker | G |

Notes (v0.8.24): livepatch only takes archives under `/home/stickllm-test/livepatch/` (owned by `stickllm-test`), and only with `--sha256 <hex>` plus `<archive>.sig` (detached Ed25519 over `{"kind":"stickllm-livepatch-v1","sha256":…,"archive":…}`, verified with the baked update public key). Sign on the PC with `scripts/sign-livepatch.py --seed-file <seed> <archive>`. Apply validates every member before the first write and writes atomically; rollback restores replaced files and deletes created ones, checking sha256 before and after. Before v0.8.24 the folder was `/home/stickllm/livepatch/`; allowed targets are `/usr/local/lib/stickllm_appagent/`, `/usr/local/share/stickllm/` and `/opt/stickllm/ui/apps/`. Backups go to `/root/stickllm-patch-backup-<date-id>/` and changes are logged to `/var/log/stickllm-livepatch.log`. After apply or rollback, restart the affected service (`sudo -n systemctl restart stickllm-appagent`). Copy an archive from dealcheck with `scp` to `~/livepatch/`.

## 11. Security

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| SEC-01 | Boot OSD shows the test-mode password — Visual | `Watch the boot screen (~8 s into boot)` | ACCEPTED CHANGE (Nink, 2026-12-10): boot OSD password REMOVED in v0.8.23. Expect the text 'No password at boot - press F10 or run stickllm-ssh-grant'. F10 is the way in | no | blocker | H |
| SEC-02 | F10 shows the password above the kiosk — Visual | `Press F10 on the stick's own keyboard` | Press F10: dialog 'Enter vault password' (v0.8.23 still says 'Vault passcode (does not unlock the vault)'), then ONE result window showing only the single-use password plus 'Use within 5 minutes' and 'SSH stays open 59 minutes'; Cancel/Esc closes it (works on v0.8.23); pressing F10 again must not stack a second dialog (v0.8.23 FAILS, see SEC-09/SEC-10) | no | blocker | H |
| SEC-03 | F10 with test mode OFF — Visual | `Test mode off: press F10` | 'Test mode is off' | no | warning | H |
| SEC-04 | F10/secrets endpoint refused from the LAN | `From dealcheck: for p in /api/secrets /api/ssh /api/ssh/password /api/f10 /api/ssh-grant; do curl -sk -o /dev/null -w "$p %{http_code}\n" https://10.0.0.165$p; done` | No network endpoint exists: F10 is a local X11 hotkey. Probed /api/secrets, /api/ssh, /api/ssh/password, /api/f10, /api/ssh-grant: all 404 (confirmed) | yes (from dealcheck) | blocker | H |
| SEC-05 | Password absent from logs and journal | `Type the password into a hidden shell variable (read -rs PW), then: journalctl -b 2>/dev/null \| grep -cF -- "$PW"; grep -rcF -- "$PW" /var/log 2>/dev/null; unset PW` | All counts 0. As stickllm-test the journal is mostly unreadable (6 lines) and some logs are root-only, so this is partial; re-run as root when possible | yes (password supplied in memory) | blocker | H |
| SEC-06 | Password absent from gateway / API responses on the LAN | `From dealcheck: curl -sk https://10.0.0.165/api/health and curl -sk https://10.0.0.165/ ; grep for the password in memory` | 0 matches (HARD RULE v0.8.21: no credentials in /api/health) | yes (from dealcheck) | blocker | H |
| SEC-07 | Root has no usable password | `passwd -S root` | Second field L (locked) or NP (no password); needs root (stickllm-test gets 'You may not view' -> SKIP) | yes | blocker |  |
| SEC-08 | Release images have no maintenance SSH / test-mode sudo | `Only for release builds: check /etc/stickllm/release-no-maintenance-ssh and absence of /etc/sudoers.d/stickllm-testmode` | Release marker present; sudoers file absent. Skip for v0.8.23 lab build | yes | warning |  |
| SEC-09 | F10 pressed twice does not stack dialogs | `Press F10 three times, then: ps -eo pid,user,etimes,args | grep -c '[z]enity --password'` | Exactly 1 password dialog (single instance, lock/flock); pressing again focuses the existing one. v0.8.23 FAILS: each press opens another zenity dialog and old ones stay open | partly (needs F10 keypress, then SSH) | blocker | H |
| SEC-10 | F10 leaves no orphaned dialogs after the timeout | `Leave an F10 password prompt untouched for 11 minutes, then: ps -eo pid,etimes,args | grep '[z]enity'` | No zenity process older than the timeout (about 60-600 s). v0.8.23 FAILS: subprocess timeout=600 kills only runuser, the zenity child is orphaned and stays open (PID 18110 was still open after 638 s). Cancel itself closes the dialog correctly | partly | blocker | H |
| SEC-11 | F10 prompt wording | `Look at the F10 prompt` | Prompt reads 'Enter vault password' (v0.8.23 says 'Vault passcode (does not unlock the vault)'); result screen shows only the password and the two times (use within 5 minutes; SSH open 59 minutes) | no | warning | H |

For SEC-05/SEC-06, never echo the password or put it on a command line that is saved to history. Use `read -rs PW` (hidden input), grep with `"$PW"`, then `unset PW`. The kiosk v0.8.22 snapshot predates FIX 8, so the F10 endpoint path is unknown here (verify).

## 11b. Boot modes (GRUB Terminal / Test, hidden self-test) — human checks

Safe mode (old menu 4) is removed in v0.8.24 (fix-list item 16); the menu is 1 Server / Local, 2 Terminal, 3 Test - SSH Enabled. The hidden self-test has no menu line: at the GRUB menu press `c`, type `selftest`, Enter (upstream GRUB 2.06 has no hidden-entry hotkey). Nink runs these on the stick.

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| MODE-GT-01 | GRUB Terminal mode boots — Needs a person at the stick (pending: Nink to run) | `At the StickLLM GRUB menu pick the {name} entry (or the Terminal option from GRUB's own menu for GRUB Terminal) and boot` | Boots without a kernel panic or hang within 3 minutes; wired network (and Wi-Fi already live this boot) comes up without the UI | no | blocker |  |
| MODE-GT-02 | GRUB Terminal mode: what it lands on — Needs a person at the stick (pending: Nink to run) | `Look at the stick's screen after boot` | Record what appears and the READY text. GRUB Terminal lands on the tty1 root console with the LAN IP banner; Test lands on the kiosk | no | warning |  |
| MODE-GT-03 | GRUB Terminal mode: F10 works — Needs a person at the stick (pending: Nink to run) | `Press F10 on the stick's own keyboard` | Test: password dialog then single-use password. Terminal: F10 asks for the vault password on the console, shows the single-use password, then 'ssh stickllm-test@<LAN IP>' (never 127.0.0.1). No hang | no | blocker |  |
| MODE-GT-04 | GRUB Terminal mode: SSH works or is refused as expected — Needs a person at the stick (pending: Nink to run) | `From dealcheck: ssh -o ConnectTimeout=8 stickllm-test@10.0.0.165 'echo SSH_OK' (use the F10 single-use password only after F10 succeeded; never write it down)` | SSH_OK after F10 in both Test and Terminal. Never log the password | no | blocker |  |
| MODE-TEST-01 | Test mode boots — Needs a person at the stick (pending: Nink to run) | `At the StickLLM GRUB menu pick the {name} entry (or the Terminal option from GRUB's own menu for GRUB Terminal) and boot` | Boots without a kernel panic or hang within 3 minutes. Record the exact menu label and kernel flags (verify: label and flags not yet confirmed for Test) | no | blocker |  |
| MODE-TEST-02 | Test mode: what it lands on — Needs a person at the stick (pending: Nink to run) | `Look at the stick's screen after boot` | Record what appears and the READY text. GRUB Terminal lands on the tty1 root console with the LAN IP banner; Test lands on the kiosk | no | warning |  |
| MODE-TEST-03 | Test mode: F10 works — Needs a person at the stick (pending: Nink to run) | `Press F10 on the stick's own keyboard` | Test: password dialog then single-use password. Terminal: F10 asks for the vault password on the console, shows the single-use password, then 'ssh stickllm-test@<LAN IP>' (never 127.0.0.1). No hang | no | blocker |  |
| MODE-TEST-04 | Test mode: SSH works or is refused as expected — Needs a person at the stick (pending: Nink to run) | `From dealcheck: ssh -o ConnectTimeout=8 stickllm-test@10.0.0.165 'echo SSH_OK' (use the F10 single-use password only after F10 succeeded; never write it down)` | SSH_OK after F10 in both Test and Terminal. Never log the password | no | blocker |  |
| MODE-SELFTEST-01 | Hidden GRUB self-test — Needs a person at the stick | `At the StickLLM GRUB menu press c, type selftest, Enter (no menu line shows it)` | Boots like Test, runs run-selftest.py --local once (non-destructive), shows SELF-TEST PASS or FAIL with the counts on screen, saves the JSON report on the Data partition (stickllm/selftest/), then any key reboots to the GRUB menu | no | warning |  |
| MODE-NOSAFE-01 | Safe mode is gone — Visual | `Look at the GRUB menu` | Entries 1 Server / Local, 2 Terminal, 3 Test - SSH Enabled only; no Safe boot | no | warning |  |

## 11c. Kernel parameters (fix-list items 17 and 18)

GRUB Default and Test entries get non-destructive parameters: `iommu=pt`, `transparent_hugepage=madvise`, `amd_pstate=active`, `pcie_aspm=off`, `amdgpu.ppfeaturemask=0xfff7ffff`, and on AMD APUs `ttm.pages_limit` / `ttm.page_pool_size` (plus `amdgpu.gttsize` on kernels before 6.10) computed at boot from MemTotal by `stickllm-ttm-opts` (modprobe install hook, also in the initramfs), leaving 8 GB for the OS from 32 GB RAM up and 4 GB below that; machines under 12 GB, Intel, and discrete-only Radeon get nothing. They are module options, so KERN-01 reads `/sys/module/ttm/parameters/`, not `/proc/cmdline`. Opt out with `stickllm.nottm`. `mitigations=off` is explicitly NOT added.

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| KERN-01 | Boot parameters (Default and Test) and boot-time ttm sizing | `for p in iommu=pt transparent_hugepage=madvise amd_pstate=active pcie_aspm=off amdgpu.ppfeaturemask=0xfff7ffff; do n=$(tr ' ' '\n' </proc/cmdline \| grep -cx -- "$p"); [ "$n" = 1 ] && echo present:$p \|\| echo absent:$p-count-$n; done; if grep -q AuthenticAMD /proc/cpuinfo && grep -m1 '^model name' /proc/cpuinfo \| grep -qi radeon; then pl=$(cat /sys/module/ttm/parameters/pages_limit 2>/dev/null); pp=$(cat /sys/module/ttm/parameters/page_pool_size 2>/dev/null); mem=$(awk '/MemTotal/{print $2*1024}' /proc/meminfo); [ "${pl:-0}" -gt 0 ] && echo present:ttm.pages_limit=$pl \|\| echo absent:ttm.pages_limit; [ "${pp:-0}" -gt 0 ] && echo present:ttm.page_pool_size=$pp \|\| echo absent:ttm.page_pool_size; [ "${pl:-0}" -gt 0 ] && [ $((pl*4096)) -gt $((mem-4*1073741824)) ] && echo absent:ttm-leaves-4GiB-for-OS; dmesg 2>/dev/null \| grep -m1 'stickllm-ttm:' \|\| true; else echo na:not-an-AMD-APU-so-no-ttm-change; fi` | present exactly once: iommu=pt, transparent_hugepage=madvise, amd_pstate=active, pcie_aspm=off, amdgpu.ppfeaturemask=0xfff7ffff. On an AMD APU (AMD CPU with Radeon graphics) /sys/module/ttm/parameters/pages_limit and page_pool_size are set by stickllm-ttm-opts at boot from MemTotal, leaving at least 4 GB (8 GB from 32 GB RAM up); never on the kernel command line. Other boxes report 'na' | yes | warning |  |
| KERN-02 | mitigations=off is NOT used | `grep -qw mitigations=off /proc/cmdline && echo BAD:mitigations=off-present \|\| echo OK:mitigations-not-disabled` | OK: mitigations-not-disabled | yes | blocker |  |
| KERN-03 | Boot is clean with the new parameters | `echo $(systemctl --failed --no-legend \| grep -c .); curl -s --max-time 5 http://127.0.0.1/api/health \| python3 -c 'import sys,json; print("llama_ok=%s" % json.load(sys.stdin)["llama_ok"])'` | first line 0 failed units and llama_ok=True | yes | blocker |  |
| KERN-04 | Repeat KERN-01..03 on an NVIDIA box, an Intel box and the RX 570 box — Needs a person (boot on each machine type) | `Boot the stick on each machine, run run-selftest.py, record the three results per machine` | Every box boots clean (no hang, no OOM, no kernel panic, models load); ttm sizing only happens on AMD APUs; amd_pstate=active falls back silently on CPUs without it | no | blocker |  |

## 12. Persistence across reboot

| ID | Check | Command | Expected (machine-judgeable) | Automated | Severity | Accept. |
|----|-------|---------|------------------------------|-----------|----------|---------|
| PERS-01 | Livepatch is lost on cold boot (expected) | `Before reboot record livepatch state; cold boot; sudo -n stickllm-livepatch --list` | Backup sets under /root may be gone because the live root is reset on cold boot. Fixes must be baked | partly (reboot) | warning |  |
| PERS-02 | DATA partition content survives | `Before reboot: ls -la /mnt/stickllm-data > /home/stickllm-test/persist-before.txt (home is on the live overlay, NOT confirmed on DATA). After reboot: diff /home/stickllm-test/persist-before.txt <(ls -la /mnt/stickllm-data)` | diff exit 0 (same entries: vault, models, addons on DATA) | partly (reboot) | warning |  |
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
| H | F10 (FIX 8) shows password on top of kiosk browser, matching boot OSD, in no log or remote response | SEC-01, SEC-02, SEC-03, SEC-04, SEC-05, SEC-06, SEC-09, SEC-10, SEC-11 | |

Output file for the acceptance record: `E:\stickllm-manuals\ACCEPTANCE-<version>.md` (PASS/FAIL table, log for each FAIL).

## 14. Results

| Date | Version | Build kind | Image SHA-256 (short) | Tester | Blockers failed | Warnings failed | Overall | Notes |
|------|---------|------------|-----------------------|--------|-----------------|-----------------|---------|-------|
| 2026-12-10 | v0.8.23 (3953456, amd-rtx3090, ephemeral) | lab/test | img `a265f699…7b7d` | Grok Bot (SSH as stickllm-test) | 12 FAIL total (see results file) | see results file | NOT READY (sudo/livepatch, F10 dialog, Agent Zero) | 41 pass / 12 fail / 18 skip / 26 human. Full report: TEST-RESULTS-v0.8.23-2026-12-10.md |
| | | | | | | | | |

Per-check results:

| ID | Result (PASS/FAIL/SKIP) | Observed | Log / notes |
|----|-------------------------|----------|-------------|
| PRE-01 | PASS | sha256 = a265f699…7b7d (equals the bake report) | hashed on the desktop |
| PRE-02 | PASS | READBACK_SHA256_DISK = READBACK_SHA256_IMG = a265f699…7b7d; 'OK readback sha256 match'; FLASH_EXIT=0 | E:\stickllm-v0820-out\flash-v0823-elev.log and flash-lexar-v0823.out |
| BOOT-01 | human/skipped | Not run by me. Kernel cmdline shows `stickllm.chat stickllm.ssh` (test entry booted) | human/skipped; Nink booted it |
| BOOT-02 | PASS | prints stickllm.ssh, rc=0 |  |
| BOOT-03 | PASS | 0.8.23 (no 'v' prefix) | stickllm.json: mode=ephemeral, profile=amd-rtx3090, commit=3953456, build 2026-12-10T17:13:33Z |
| BOOT-04 | PASS | 0.8.23 | same file |
| BOOT-05 | human/skipped | Nink's photo showed v0.8.23 | human/skipped (reported by Nink) |
| BOOT-06 | PASS | 0 failed units | stickllm-agent-install is still 'activating' (not failed); stickllm-nvidia-prep.service not-found (harmless) |
| HW-01 | PASS | avx2 present; avx512f absent |  |
| HW-02 | PASS | 62.7 GB |  |
| HW-03 | PASS | AMD Radeon RX 570 (Ellesmere 1002:67df) only | Box has NO NVIDIA GPU even though the build profile is amd-rtx3090 |
| HW-04 | SKIP | nvidia-smi: cannot talk to driver; /dev/nvidia* absent | skipped: AMD-only box (expected) |
| HW-05 | PASS | llama_load.devices = Vulkan0 (RX 570), via /api/health | `vulkaninfo` as stickllm-test shows only llvmpipe: that user is not in render/video (by design, bootstrap removes it). Command changed to the health JSON. |
| HW-06 | PASS | llama-server-vulkan running with --device Vulkan0, 1 GPU, 37 layers, full offload | `llama-server` is not on PATH for the SSH user (binaries in /opt/stickllm/bin and need their lib dir). Command changed. |
| HW-07 | PASS | STICKLLM-BT/OSA/OSB/SETTINGS(LUKS)/DATA on sda (usb); STICKVAULT loop mounted |  |
| HW-08 | PASS | 45G total, 13G used, 32G free (28%) | models still being staged |
| HW-09 | not in first run | added for the script run (2026-12-10 14:50): stick link 5000M, PASS |  |
| NET-01 | PASS | 10.0.0.165/24 on wlp41s0 (Wi-Fi) | LAN is Wi-Fi: ethernet enp42s0 is 'unavailable' (no cable) |
| NET-02 | PASS | wlp41s0 wifi connected; enp42s0 ethernet unavailable |  |
| NET-03 | PASS | SSH_OK as stickllm-test over the ControlMaster |  |
| NET-04 | PASS | HTTP 200 |  |
| SVC-01 | PASS | 34 units listed (see runbook list) |  |
| SVC-02 | PASS | inactive at 13:55-14:00 (install unpacking, 55%); active at 14:03 after install finished 14:01:59 | slow start: USB 2 link, see findings (UX bug: error shown while starting) |
| SVC-03 | PASS | HTTP 000 until 14:03:37, then 200 at 14:03:52 (retry passed) | slow start: USB 2 link, see findings (UX bug: error shown while starting) |
| SVC-04 | PASS | active |  |
| SVC-05 | PASS | inactive at 13:55 while the model copied USB->RAM; active at 13:57 after the copy reached 100% | retry succeeded; no auto-load until staging finishes |
| SVC-06 | PASS | {"status":"ok"} (first try: connection refused while staging) |  |
| SVC-07 | PASS | ok True vulkan |  |
| SVC-08 | **FAIL** | inactive; UnitFileState=disabled; ConditionResult=no | warning. Never started. Unknown if it is meant to start on demand. |
| SVC-09 | **FAIL** | HTTP 000 on 127.0.0.1:8795 (nothing listening) | same root cause as SVC-08 |
| SVC-10 | PASS | active; 8179 listening |  |
| SVC-11 | PASS | active; 8088 listening |  |
| SVC-12 | SKIP | 8083 not listening; /api/docs/status = {"ok":true,"state":"not_installed"} | Office add-on not installed on this stick |
| SVC-13 | SKIP | 1880/8105 not listening | Node-RED add-on not installed |
| LLM-01 | PASS | model /dev/shm/stickllm-model-stage/Spark-X2.6-4B-Q8_0.gguf (staged from USB to RAM) |  |
| LLM-02 | PASS | STICKLLM_BACKEND=vulkan in /run/stickllm/cuda.env | llama-runtime.env does not exist; command changed |
| LLM-03 | PASS | 'pong' with max_tokens=256, finish=stop, ~1-3 s, ~33 tok/s | With max_tokens=16 the reply is EMPTY: the model spends the tokens on reasoning first. Command changed to 256. |
| LLM-04 | PASS | llama-server-vulkan --device Vulkan0, n_gpu_layers 37, 'full' fit | no nvidia-smi on AMD. Health caption says 'about 128 tok/s' but measured ~33 tok/s (caption is an estimate). |
| LLM-05 | SKIP | not run | would stop llama, which the kiosk needs |
| LLM-06 | human/skipped | not run | human/skipped |
| KIOSK-01 | PASS | HTTP 200 |  |
| KIOSK-02 | PASS | marker file /run/stickllm/ui-boot.ready exists (2026-12-10T18:45:17Z) | /api/ui-boot does not exist (404); command changed to the file |
| KIOSK-03 | human/skipped | Nink saw the kiosk screen and F10 | human/skipped |
| KIOSK-04 | PASS | /api/agent/status: installing -> error 'status monitor stopped' -> starting -> running:true at 14:03:52; /agent-zero/ 200 | slow start: USB 2 link, see findings (UX bug: error shown while starting) |
| KIOSK-05 | human/skipped | not run | human/skipped |
| KIOSK-06 | **FAIL** | state=error 'Agent Zero status monitor stopped' while stickllm-agent was starting (14:03) | state=error 'Agent Zero status monitor stopped' while stickllm-agent was starting (14:03) |
| APP-01 | human/skipped | not run | human/skipped |
| APP-02 | human/skipped | not run | human/skipped |
| APP-03 | human/skipped | not run | human/skipped |
| APP-04 | human/skipped | not run | human/skipped |
| APP-05 | human/skipped | not run | human/skipped |
| APP-06 | human/skipped | not run | human/skipped |
| APP-07 | human/skipped | not run | human/skipped |
| APP-08 | human/skipped | not run | human/skipped |
| SUDO-01 | PASS | /etc/sudoers.d/90-stickllm-testmode: -r--r----- root root (0440) | BUT it grants NOPASSWD to user `stickllm`, not to the SSH login `stickllm-test` (see SUDO-06) |
| SUDO-02 | BLOCKED | sudo: a password is required (stickllm-test has no NOPASSWD rule) | real run 15:00; fix-list item 1 |
| SUDO-03 | **FAIL** | sudo: a password is required, rc=1 |  |
| SUDO-04 | PASS | refused: a password is required | passes for the wrong reason: stickllm-test has no NOPASSWD rules at all |
| SUDO-05 | PASS | refused: a password is required | same caveat |
| SUDO-06 | **FAIL** | sudo -n -l: a password is required (no allow-list for stickllm-test) | root cause: NOPASSWD rule is `stickllm ALL=(root) NOPASSWD: ...` in stickllm-ssh-bootstrap; stickllm-test only has `ALL=(ALL:ALL) ALL` with a password every time |
| SUDO-07 | SKIP | not run | needs a reboot and a human |
| PATCH-01 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): archive building works (sandbox) |
| PATCH-02 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): PASS in sandbox |
| PATCH-03 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): PASS in sandbox |
| PATCH-04 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): PASS in sandbox |
| PATCH-05 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): PASS in sandbox (replaced file restored) |
| PATCH-06 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): PASS in sandbox (sha256 of replaced file equal to original) |
| PATCH-07 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): PASS in sandbox |
| PATCH-08 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): PASS in sandbox |
| PATCH-09 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): FAIL in sandbox: test files cannot be removed, rollback leaves created files |
| PATCH-10 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): FAIL in sandbox (fix-list 19) |
| PATCH-11 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): FAIL in sandbox (fix-list 20) |
| PATCH-12 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): FAIL in sandbox (fix-list 21) |
| PATCH-13 | BLOCKED | real run: sudo -n stickllm-livepatch -> a password is required; running it directly -> 'must run as root' | BLOCKED by fix-list items 1 and 2. Sandbox (unmodified logic, scratch dirs): FAIL in sandbox (fix-list 22) |
| SEC-01 | PASS | Boot OSD no longer shows a password: 'No password at boot - press F10 or run stickllm-ssh-grant' | ACCEPTED CHANGE (Nink 2026-12-10): boot OSD password removed in v0.8.23; F10 is the way in. Not a FAIL. |
| SEC-02 | PASS | F10 shows a dialog asking for a password, then the user, host key and a single-use password | human-observed by Nink. UI changes wanted and a no-lock bug: see SEC-09 and SEC-10. |
| SEC-03 | human/skipped | not run | human/skipped |
| SEC-04 | PASS | F10 is a local X11 hotkey (stickllm-ssh-hotkey), no network endpoint. LAN probes of /api/secrets, /api/ssh, /api/ssh/password, /api/f10, /api/ssh-grant all 404 |  |
| SEC-05 | PASS | counts for two words taken from the live password (not written here) = 0 in: journal, /var/log, /run/stickllm, /home/stickllm-test | PARTIAL: stickllm-test cannot read the full journal (6 lines) or root-only logs; a root re-check is still needed |
| SEC-06 | PASS | counts for two words taken from the live password (not written here) = 0 in LAN /api/health and /; ssh_password is null | from dealcheck |
| SEC-07 | SKIP | passwd -S root: not permitted for this user | needs root |
| SEC-08 | SKIP | lab build: release marker absent, test sudoers present (as expected) | skipped for lab build |
| SEC-09 | **FAIL** | each F10 press opens another zenity dialog (no lock); orphaned zenity (e.g. PID 18110) stays open after the 600 s timeout | each F10 press opens another zenity dialog (no lock); orphaned zenity (e.g. PID 18110) stays open after the 600 s timeout |
| SEC-10 | **FAIL** | subprocess timeout=600 kills runuser, not the zenity child; no start_new_session/killpg; no zenity --timeout; reload desktop does not clear stray dialogs | subprocess timeout=600 kills runuser, not the zenity child; no start_new_session/killpg; no zenity --timeout; reload desktop does not clear stray dialogs |
| SEC-11 | **FAIL** | UI change requested by Nink; not yet done | UI change requested by Nink; not yet done |
| PERS-01 | SKIP | not run | reboot |
| PERS-02 | SKIP | not run | reboot |
| PERS-03 | SKIP | not run | reboot |
| PERS-04 | SKIP | not run | reboot |
| PERS-05 | SKIP | not run | reboot |
| MODE-GT-01 | human/skipped | not run | human/pending: Nink to run |
| MODE-GT-02 | human/skipped | not run | human/pending: Nink to run |
| MODE-GT-03 | human/skipped | not run | human/pending: Nink to run |
| MODE-GT-04 | human/skipped | not run | human/pending: Nink to run |
| MODE-TEST-01 | human/skipped | not run | human/pending: Nink to run |
| MODE-TEST-02 | human/skipped | not run | human/pending: Nink to run |
| MODE-TEST-03 | human/skipped | not run | human/pending: Nink to run |
| MODE-TEST-04 | human/skipped | not run | human/pending: Nink to run |
| MODE-SAFE-01 | human/skipped | not run | human/pending: Nink to run |
| MODE-SAFE-02 | human/skipped | not run | human/pending: Nink to run |
| MODE-SAFE-03 | human/skipped | not run | human/pending: Nink to run |
| MODE-SAFE-04 | human/skipped | not run | human/pending: Nink to run |
| KERN-01 | **FAIL** | absent: iommu=pt, transparent_hugepage=madvise, amd_pstate=active, amdgpu.ppfeaturemask=0xfff7ffff; present: pcie_aspm=off; ttm pair not required (RX 570 is not an iGPU) | expected until fix-list items 17/18 are baked |
| KERN-02 | PASS | mitigations=off not present |  |
| KERN-03 | PASS | 0 failed units, llama_ok=True |  |
| KERN-04 | human/skipped | not run | needs NVIDIA, Intel and RX 570 boots |

## 15. Findings (append; don't delete)

- 2026-12-10: runbook created for v0.8.23, then widened to a full new-stick self-test with IDs and a YAML companion.
- Known issue carried over: on v0.8.22 a second GPU caused a lockup and a white screen (parked). Boot with one GPU.

## 15b. Findings from the v0.8.23 run (2026-12-10)

- **Accepted change:** boot OSD password removed in v0.8.23; F10 is the way in (Nink, 2026-12-10). Not a bug.
- **USB 2 warning is correct.** The Lexar enumerated at 480M (3-1, USB 2.10) while the USB 3 root hubs (usb2/4/6) were idle at 10000M. This is a port/seating/stick hardware issue, not a detection bug. Agent Zero unpacking from the stick is very slow because of it.
- Test-mode sudo (NOPASSWD, FIX 7) is granted to `stickllm`, but SSH logs in as `stickllm-test`: sudo asks for a password and the livepatch directory is not writable. Livepatch/rollback could not be tested.
- F10 has no single-instance lock (each press stacks another zenity password dialog) and the zenity child is orphaned after the 600 s timeout (Cancel works correctly). Prompt wording and result screen need Nink's UI changes.
- **Agent Zero took about 20 minutes to become ready** (up at 14:03:52 on the box clock, stick booted about 13:43) because the image unpack from the USB 2-speed stick was slow; during startup the kiosk/status API showed state=error 'Agent Zero status monitor stopped' and Nink got an error when starting it (UX bug: should show 'installing/starting (progress)').
- `stickllm-appagent` is disabled/inactive and port 8795 is closed.
- LAN is Wi-Fi on this box (ethernet unavailable); box has an RX 570, no NVIDIA GPU, despite profile amd-rtx3090.
- Health caption says 'about 128 tok/s' but measured generation was ~33 tok/s.
- Spark default model is a reasoning model: with max_tokens 16 the reply is empty.

## 15c. Script run (2026-12-10 14:50, `run-selftest.py`, kiosk 10.0.0.167 on Ethernet)

- Runner works end to end: 98 checks listed (97 + HW-09), 41 executed, 57 skipped by policy (human, reboot, destructive, password-needing).
- Result: PASS 39, FAIL 2, SKIP 57. Both FAILs are SUDO-03 and SUDO-06 (known fix-list item 1: NOPASSWD allow-list is for `stickllm`, not `stickllm-test`). The livepatch checks (item 2) were skipped because they write to the stick.
- Runner/YAML bugs fixed, not product bugs: BOOT-06 (`grep -c` exits 1 when the count is 0), HW-09 (new USB speed check; the first command read the interface path, now it reads the USB device), KIOSK-06 (YAML cmd began with the words "While stickllm-agent-install is activating:"; removed), SVC-09 (bare `/` on 8795 is 404; use `/health`).
- USB link: 5000M (USB 3) after the port was cleaned. HW-09 PASS.
- Agent Zero: running (`state: running`), ready within about 6 minutes of boot. App agent (SVC-08/09) now active and answering 200 on /health.
- Nothing new failed.

## 15d. Destructive run (2026-12-10 15:00, `run-selftest.py --destructive`)

- Nink released the stick for breaking. Real livepatch/rollback tests are still **BLOCKED**: `sudo -n` asks `stickllm-test` for a password (fix-list item 1), `stickllm-livepatch` refuses to run as a normal user ("must run as root"), and `/home/stickllm/livepatch` (the only place it accepts archives) is not writable (item 2). No password was tried.
- Because of that the unmodified livepatch logic was run in a throwaway sandbox (user namespace, scratch overlay, `/root` on tmpfs, only TAR_ROOT pointed at scratch). Nothing on the stick changed (before/after hashes of the three patch directories, the livepatch script and the updater are identical; no reboot).
- Sandbox results: apply, `--list`, replaced-file rollback with equal sha256, and every bad-patch rejection (outside dir, `..` in arg, `..` in member, tarball outside the folder, syntax error) PASS. FAIL: rollback of a created file leaves it (item 19), a rejected apply breaks `--rollback` with no id (20), apply is not atomic (21), no sha256/signature on patches and none in rollback (22).
- A/B updater: Ed25519 manifest signature and sha256 checks tested in memory with a throwaway key: valid accepted; tampered, wrong key, garbage/non-base64/missing signature and http:// URL all rejected. A/B slot rollback itself is not reachable (root only, nothing staged).
- New KERN-01..04 check the kernel parameters from fix-list items 17 and 18.

## 16. Built-in self-test (v0.8.24, fix-list item 15)

- No visible menu line. At the GRUB menu press `c`, type `selftest`, press Enter (ISO isolinux: the hidden `selftest` label). It boots like 3 Test plus `stickllm.selftest`.
- `stickllm-selftest-boot.service` (only with that flag) waits up to 10 minutes for the model, runs `run-selftest.py --local` once (non-destructive), shows `SELF-TEST PASS` or `SELF-TEST FAIL` with the counts on tty9, saves the JSON report to `/mnt/stickllm-data/stickllm/selftest/selftest-<date>.json` (or `/run/stickllm/`), then any key (or 5 minutes) reboots to the GRUB menu.
- The report has check IDs, PASS/FAIL and non-secret observed values only (HARD RULE).
- GRUB cannot change through an A/B update, so this ships only in a baked image.

Earlier idea text (kept): hold Shift / Esc for a hidden entry — not possible on upstream GRUB 2.06 (no `hiddenentry`), hence the `selftest` command.
