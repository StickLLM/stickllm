# App-patch / test-mode acceptance (ISS-270)

Run on the kiosk after the **one** bake that includes ISS-270. Record the image sha256. Only an image that passes all items is signed/uploaded, and only on Nink's go.

Output: `E:\stickllm-manuals\ACCEPTANCE-<version>.md` (PASS/FAIL table; log for each FAIL).

| ID | Check | Result |
|----|-------|--------|
| A | Boot: v-number matches; NVIDIA driver on NVIDIA boxes; Vulkan on RX 570; test-mode SSH works | |
| B | Agent Zero: starts with no hang (ISS-261–268); simple task; app_act works | |
| C | Models: Qwen3.5-9B 64K config card loads; Spark default still loads (ISS-269) | |
| D | Apps (start the app agent first — it is on demand, disabled at boot by design (FIX 13): chat "App agent: on" or over SSH `sudo -n systemctl restart stickllm-appagent`; then `curl 127.0.0.1:8795/health` → 200): Solitaire LEGAL MOVES + play; Files delete; Notepad save as; Calculator; Node-RED/Slides/Browser one action each | |
| E | Office: open doc, type, save; slides no restart loop | |
| F | Vision: one image; Audio: Kokoro TTS | |
| G | Test-mode sudo (FIX 7): `sudo -n systemctl restart stickllm-appagent` works; `sudo -n bash` / `cat /etc/shadow` refused; livepatch rejects outside/`..`; apply then `--rollback` restores sha256; test mode off + reboot → sudoers gone | |
| H | F10 (FIX 8): shows test-mode password on top of kiosk browser matching boot OSD; absent from logs/journal/gateway/remote responses; test mode off → "Test mode is off" | |
| I | Test-mode sudo for the SSH user (FIX 9, re-run G as `stickllm-test`): SUDO-01 `/etc/sudoers.d/stickllm-testmode` 0440 root (no `90-stickllm-testmode`); SUDO-02/03 `sudo -n systemctl restart\|status stickllm-…` rc 0 without a password; SUDO-04/05 `sudo -n bash` / `sudo -n cat /etc/shadow` refused; SUDO-06 `sudo -n -l` lists only the three entries; kiosk `stickllm` has no livepatch/systemctl NOPASSWD; PATCH-01..09 with archives in `/home/stickllm-test/livepatch/` (0700, owner stickllm-test); symlinked or sub-folder archive refused; test mode off + reboot → file gone | |
| J | F10 single instance (FIX 10): press F10 three times quickly → exactly one dialog (`pgrep -u stickllm -fc 'zenity .*StickLLM SSH'` = 1); leave it → gone after ~60 s with no zenity left; Cancel → none left; reload the desktop with a dialog open → none left | |
| K | F10 wording (FIX 11): field label reads exactly "Enter vault password" (typing hidden); result screen shows only the password, "Use within 5 minutes", "SSH stays open 59 minutes"; password absent from journal, `/var/log`, `/run/stickllm`, LAN `/api/*` (SEC-05/06 as root) | |
| L | A0 progress (FIX 12): from a cold boot (or Retry), poll `/api/agent/status` every 2 s until running: state goes installing → starting → running with `step`/`progress` set and never `error` / "status monitor stopped"; kiosk shows "Agent Zero installing…/starting… (step N of 6: … NN%)"; `sudo systemctl stop stickllm-agent-ready` (password sudo; not in the NOPASSWD list) at step 6 (while A0 is not answering) → error appears within ~15 s | |
| M | App agent on demand (FIX 13): after boot `systemctl is-enabled stickllm-appagent` = disabled and nothing on 8795 (expected); chat "App agent: on" → active + `/health` 200 within ~5 s; "App agent: off" → stopped; the chat model stays loaded both ways | |
| N | Measured speed (FIX 14): before any chat, `/api/health` `llama_load.caption` has no tok/s number; after one reply in the StickLLM chat (through the gateway; direct calls to :8080 are not seen) it ends "Prompt: ~X tok/s · Generation: ~Y tok/s" and Y matches the speed the chat shows under that reply; load another model → number cleared until its first reply | |
| O | Model defaults (ISS-278): Config card button reads "Model defaults"; on a Qwen3.5 model it fills temp 0.7 / top_p 0.8 / top_k 20 / presence 1.5 / thinking off (or the file's own `general.sampling.*` values if present); on a model with no sampling metadata it says so and changes nothing; nothing saved until Save | |

## Conflict note (test-mode vs SSH v5.2)

- **v5.2** F10 = `stickllm-ssh-grant` (vault passcode → mint password into `/run/stickllm/ssh-password.txt`).
- **FIX 8** F10 = re-show that file via `stickllm-ssh-osd` above Chromium for 60 s when the file exists; if missing, still calls grant (v5.2 not weakened).
- Boot OSD oneshot is **kept** (ConditionPathExists on the password file).
- Release images still get no maintenance SSH / no `stickllm-testmode` (or legacy `90-stickllm-testmode`).
- FIX 9 (v0.8.24): the narrow NOPASSWD moved from kiosk `stickllm` to `stickllm-test`, in a file that sorts after `stickllm-ssh` (sudo: last match wins).
