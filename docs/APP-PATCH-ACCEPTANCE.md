# App-patch / test-mode acceptance (ISS-270)

Run on the kiosk after the **one** bake that includes ISS-270. Record the image sha256. Only an image that passes all items is signed/uploaded, and only on Nink's go.

Output: `E:\stickllm-manuals\ACCEPTANCE-<version>.md` (PASS/FAIL table; log for each FAIL).

| ID | Check | Result |
|----|-------|--------|
| A | Boot: v-number matches; NVIDIA driver on NVIDIA boxes; Vulkan on RX 570; test-mode SSH works | |
| B | Agent Zero: starts with no hang (ISS-261–268); simple task; app_act works | |
| C | Models: Qwen3.5-9B 64K config card loads; Spark default still loads (ISS-269) | |
| D | Apps (the app agent runs from boot since v0.8.24, item 14: `curl 127.0.0.1:8795/health` → 200 first; chat "App agent: on" for routing): Solitaire LEGAL MOVES + play; Files delete; Notepad save as; Calculator; Node-RED/Slides/Browser one action each | |
| E | Office: open doc, type, save; slides no restart loop | |
| F | Vision: one image; Audio: Kokoro TTS | |
| G | Test-mode sudo (FIX 7): `sudo -n systemctl restart stickllm-appagent` works; `sudo -n bash` / `cat /etc/shadow` refused; livepatch rejects outside/`..`; apply then `--rollback` restores sha256; test mode off + reboot → sudoers gone | |
| H | F10 (FIX 8): shows test-mode password on top of kiosk browser matching boot OSD; absent from logs/journal/gateway/remote responses; test mode off → "Test mode is off" | |
| I | Test-mode sudo for the SSH user (FIX 9, re-run G as `stickllm-test`): SUDO-01 `/etc/sudoers.d/stickllm-testmode` 0440 root (no `90-stickllm-testmode`); SUDO-02/03 `sudo -n systemctl restart\|status stickllm-…` rc 0 without a password; SUDO-04/05 `sudo -n bash` / `sudo -n cat /etc/shadow` refused; SUDO-06 `sudo -n -l` lists only the explicit test-mode list (see item 1 below); SUDO-08 `sudo -n systemctl restart stickllm-docs sshd` refused; SUDO-09 no passwordless `stickllm-hotfix` for anyone; kiosk `stickllm` has no livepatch/systemctl NOPASSWD; PATCH-01..09 with archives in `/home/stickllm-test/livepatch/` (0700, owner stickllm-test); symlinked or sub-folder archive refused; test mode off + reboot → file gone | |
| J | F10 single instance (FIX 10): press F10 three times quickly → exactly one dialog (`pgrep -u stickllm -fc 'zenity .*StickLLM SSH'` = 1); leave it → gone after ~60 s with no zenity left; Cancel → none left; reload the desktop with a dialog open → none left | |
| K | F10 wording (FIX 11): field label reads exactly "Enter vault password" (typing hidden); result screen shows only the password, "Use within 5 minutes", "SSH stays open 59 minutes"; password absent from journal, `/var/log`, `/run/stickllm`, LAN `/api/*` (SEC-05/06 as root) | |
| L | A0 progress (FIX 12): from a cold boot (or Retry), poll `/api/agent/status` every 2 s until running: state goes installing → starting → running with `step`/`progress` set and never `error` / "status monitor stopped"; kiosk shows "Agent Zero installing…/starting… (step N of 6: … NN%)"; `sudo systemctl stop stickllm-agent-ready` (password sudo; not in the NOPASSWD list) at step 6 (while A0 is not answering) → error appears within ~15 s | |
| M | App agent on at boot (item 14, supersedes FIX 13 / item 8): after boot `systemctl is-enabled stickllm-appagent` = enabled, `is-active` = active, `curl 127.0.0.1:8795/health` → 200; chat "App agent: off" → stopped, "on" → active again; the chat model stays loaded both ways | |
| N | Measured speed (FIX 14): before any chat, `/api/health` `llama_load.caption` has no tok/s number; after one reply in the StickLLM chat (through the gateway; direct calls to :8080 are not seen) it ends "Prompt: ~X tok/s · Generation: ~Y tok/s" and Y matches the speed the chat shows under that reply; load another model → number cleared until its first reply | |
| O | Model defaults (ISS-278): Config card button reads "Model defaults"; on a Qwen3.5 model it fills temp 0.7 / top_p 0.8 / top_k 20 / presence 1.5 / thinking off (or the file's own `general.sampling.*` values if present); on a model with no sampling metadata it says so and changes nothing; nothing saved until Save | |

## v0.8.24 fix list (items 1–23)

Check IDs are in `NEW-STICK-SELFTEST.yaml` / `NEW-STICK-TEST-RUNBOOK.md`. Automated = `run-selftest.py` (add `--destructive --sign-seed <seed>` for PATCH).

**A. Test-mode access and F10**

| Item | Acceptance | Checks |
|---|---|---|
| 1 | `stickllm-test` NOPASSWD only on stickllm.ssh boots, explicit list, no `*`: `systemctl restart\|status` of the 12 StickLLM units, `/usr/local/sbin/stickllm-livepatch`, `stickllm-updater check\|install\|commit\|status`. Everything else (`bash`, `cat /etc/shadow`, `restart stickllm-docs sshd`, `stickllm-ssh`, `updater check --evil`, `stickllm-hotfix`) refused. Kiosk user `stickllm` keeps its baked helper NOPASSWD (wifi, vault, status…) minus `stickllm-hotfix`. | SUDO-01..09 |
| 3, 4 | One F10 dialog at a time; nothing left after timeout, Cancel or desktop reload | SEC-09, SEC-10, J |
| 5, 6 | Prompt "Enter vault password"; result = password + "Use within 5 minutes" + "SSH stays open 59 minutes" | SEC-11, K |
| 13 | Terminal mode (GRUB 2): F10 on tty1 asks for the vault password on the console, finishes, shows the single-use password, then `ssh stickllm-test@<LAN IP>` (never 127.0.0.1); the prompt never hangs. Wired comes up by itself; Wi-Fi already live this boot is tried; saved Wi-Fi is in the encrypted vault, so it connects after `stickllm-vault unlock` | MODE-GT-01..04 |

**B. Livepatch and updater**

| Item | Acceptance | Checks |
|---|---|---|
| 2 | Archives only from `/home/stickllm-test/livepatch/` (0700, stickllm-test); archive outside it or via `..` refused | PATCH-07, PATCH-08 |
| 19 | Rollback of a set that only created files deletes them (create-only MANIFEST) | PATCH-10 |
| 20 | Rejected apply leaves no backup set; `--rollback` (latest) still works; backup ids unique (µs + suffix); corrupt gzip → one clean line | PATCH-11 |
| 21 | All members validated (paths, links, `.py` compile) before the first write; atomic writes | PATCH-12 |
| 22 | `--sha256 <hex>` required AND `<archive>.sig` (Ed25519 over the archive sha256, baked update public key, updater's verifier); tampered / wrong key / missing sig / wrong or missing sha refused; rollback checks sha256 before and after | PATCH-13, PATCH-06 |
| 23 | `stickllm-updater check` as a normal user → one line "must run as root", no traceback | `tests/test_livepatch_integrity.py` |
| — | A/B slot rollback | Not testable without a staged update (root, real slot); untested |

**C. Boot (GRUB)**

| Item | Acceptance | Checks |
|---|---|---|
| 15 | Hidden self-test: no menu line; GRUB `c` → `selftest` → Enter boots, runs the non-destructive self-test once, shows PASS/FAIL, saves the report, returns to the menu | MODE-SELFTEST-01 |
| 16 | No Safe mode in GRUB, A/B GRUB or isolinux (and not in the runbooks) | MODE-NOSAFE-01 |
| 17 | `amdgpu.ppfeaturemask=0xfff7ffff` on Default and Test | KERN-01 |
| 18 | `iommu=pt transparent_hugepage=madvise amd_pstate=active` on Default and Test; `pcie_aspm=off` once; no `mitigations=off`; on AMD APUs ttm `pages_limit`/`page_pool_size` (and `amdgpu.gttsize` < 6.10) computed at boot from MemTotal leaving ≥ 4 GB (8 GB from 32 GB); nothing elsewhere | KERN-01..04 |

**D. Agent Zero and app agent**

| Item | Acceptance | Checks |
|---|---|---|
| 7 | Install/start shows "step N of 6: … NN%"; never "stopped"/"monitor stopped" while a unit is activating | KIOSK-06, L |
| 14 (8 superseded) | `stickllm-appagent` enabled and active after boot; toggle off/on works; chat model stays loaded | SVC-08, M |

**E. Models UI**

| Item | Acceptance | Checks |
|---|---|---|
| 9 | Health caption shows measured "Prompt: ~X tok/s · Generation: ~Y tok/s" after a real chat reply | N |
| 10 | Settings → Advanced and the Models-page "Advanced" panel are gone; every setting still reachable: Models page Model card (context quick pick, Ctx slider + VRAM bar, KV type, temperature, top-p, top-k, repeat penalty, max reply tokens); Models page GPUs card (allowed GPUs + power presets, pin to one GPU, default model, override flags, app agent toggle); Config card per model (context, GPU layers, K/V cache, parallel slots, override tensor, GPU for this model, mmap, mlock, vision, mmproj, speculative, threads, sampling) | UI walk-through; `tests/test_v0824_model_card_merge.py` |
| 11 | "Model defaults" button (not Qwen3.5 for every model) | O |
| 12 | Config card says "Context loaded: NK" from llama `/props`; when `--fit` loaded less than asked it says both numbers; `profile.toml` `ctx_size` = 65536 = UI default | UI on the loaded model; `tests/test_v0824_model_card_merge.py` |

## Conflict note (test-mode vs SSH v5.2)

- **v5.2** F10 = `stickllm-ssh-grant` (vault passcode → mint password into `/run/stickllm/ssh-password.txt`).
- **FIX 8** F10 = re-show that file via `stickllm-ssh-osd` above Chromium for 60 s when the file exists; if missing, still calls grant (v5.2 not weakened).
- Boot OSD oneshot is **kept** (ConditionPathExists on the password file).
- Release images still get no maintenance SSH / no `stickllm-testmode` (or legacy `90-stickllm-testmode`).
- FIX 9 (v0.8.24): the narrow NOPASSWD moved from kiosk `stickllm` to `stickllm-test`, in a file that sorts after `stickllm-ssh` (sudo: last match wins).
