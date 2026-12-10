# App-patch / test-mode acceptance (ISS-270)

Run on the kiosk after the **one** bake that includes ISS-270. Record the image sha256. Only an image that passes all items is signed/uploaded, and only on Nink's go.

Output: `E:\stickllm-manuals\ACCEPTANCE-<version>.md` (PASS/FAIL table; log for each FAIL).

| ID | Check | Result |
|----|-------|--------|
| A | Boot: v-number matches; NVIDIA driver on NVIDIA boxes; Vulkan on RX 570; test-mode SSH works | |
| B | Agent Zero: starts with no hang (ISS-261–268); simple task; app_act works | |
| C | Models: Qwen3.5-9B 64K config card loads; Spark default still loads (ISS-269) | |
| D | Apps: Solitaire LEGAL MOVES + play; Files delete; Notepad save as; Calculator; Node-RED/Slides/Browser one action each | |
| E | Office: open doc, type, save; slides no restart loop | |
| F | Vision: one image; Audio: Kokoro TTS | |
| G | Test-mode sudo (FIX 7): `sudo -n systemctl restart stickllm-appagent` works; `sudo -n bash` / `cat /etc/shadow` refused; livepatch rejects outside/`..`; apply then `--rollback` restores sha256; test mode off + reboot → sudoers gone | |
| H | F10 (FIX 8): shows test-mode password on top of kiosk browser matching boot OSD; absent from logs/journal/gateway/remote responses; test mode off → "Test mode is off" | |

## Conflict note (test-mode vs SSH v5.2)

- **v5.2** F10 = `stickllm-ssh-grant` (vault passcode → mint password into `/run/stickllm/ssh-password.txt`).
- **FIX 8** F10 = re-show that file via `stickllm-ssh-osd` above Chromium for 60 s when the file exists; if missing, still calls grant (v5.2 not weakened).
- Boot OSD oneshot is **kept** (ConditionPathExists on the password file).
- Release images still get no maintenance SSH / no `90-stickllm-testmode`.
