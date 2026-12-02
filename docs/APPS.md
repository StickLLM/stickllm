# Companion apps (potential catalog)

**First-pass list. Not shipping. Subject to change.**

Optional companion apps for StickLLM — usable by a human in the browser/UI and by an
agent via each app’s API or tool layer. Installs go to a durable disk, not the live
overlay. `persistent_install_root()` in `overlay/usr/local/lib/stickllm_apps.py` chooses,
in order, the host SSD apps folder beside the models directory, the USB DATA partition
(`/mnt/stickllm-data/apps`, record `/mnt/stickllm-data/apps-installed.json`), then the
unlocked vault (`/var/lib/stickllm/vault/apps`). `/var/lib/stickllm/apps` is RAM on the
live OS and is not used. Nothing here is baked into the current ISO unless noted below.

**Chat voice** is part of the StickLLM UI, not a companion download: whisper.cpp
tiny.en for the mic, KittenTTS mini 0.8 for read-aloud. Pins live in
`overlay/usr/local/lib/stickllm-speech.pin`. Piper is not the on-stick voice.

This catalog is a planning surface for humans and agents, not a commitment to ship any
specific app.

## Installable from the Apps page (ships in v0.8.8)

ONLYOFFICE Docs plus five add-ons (same set since mid-0.5.x) have a working **Install / Open / Remove**
on the Apps page. Each needs the vault unlocked and the host drive used for Agent Zero
(the image is stored there, pulled by digest). Pins: `overlay/usr/local/share/stickllm/addons/<id>.pin`.

- Tasks.md 3.3.0 (`baldissaramatheus/tasks.md`), port 5452. Kanban boards stored as
  Markdown files in `vault/addons/tasks-md`. The web UI is built once, offline, at install.
- Paisa v0.7.8 (`ananthakumaran/paisa`), port 5453. Budgets on a plain-text ledger.
- Trilium Notes v0.106.1 (`triliumnext/trilium`), port 5454. No Trilium login (the
  gateway pairing and the vault are the lock); the first start sets up the database
  automatically, so it opens straight into notes.
- Node-RED 5.0.9 (`nodered/node-red`), port 5455. See the risk note below.
- ComfyUI (`yanwk/comfyui-boot`, CUDA 12.6 slim), port 5456. Uses the NVIDIA GPU when
  one is present and has free VRAM, otherwise runs on the CPU (slow). The card warns
  when free VRAM is under 6 GB instead of refusing the install.

0.5.4 removed Radicale, Vikunja and Actual Budget (replaced by Tasks.md and Paisa).
Their old data folders under `vault/addons/` are left alone; nothing migrates them.

Each app card shows the real app name with its short tile name (for example
**ONLYOFFICE** · Office, **Trilium** · Notes) in a bright colour, in the Apps list,
the hidden-apps list and on the desktop. ComfyUI and Node-RED keep their own names.

The same rules hold for all of them (`overlay/usr/local/lib/stickllm_addons.py`, `stickllm-addon`):

- Data lives only in `vault/addons/<id>`. A locked vault means the app is stopped and its
  data is unreadable; locking stops the apps after Docs and before Agent Zero.
- Container: non-root, `--read-only` with small tmpfs, `--cap-drop ALL`, `no-new-privileges`,
  `--log-driver none`, no GPU (except ComfyUI, which gets the NVIDIA GPU when present), no docker socket. Not started at boot (units are not enabled);
  installed apps start when the vault unlocks.
- Network: the app listens on `127.0.0.1` only. Its bridge drops every packet the container
  starts (no internet, no LAN, no host, no other app). A LAN browser reaches it only through
  the gateway on the app's own TLS port, after pairing; **Open** mints a one-time 60 s link
  that sets an HttpOnly cookie for that app only. StickLLM cookies are never forwarded to apps.
- Each app has its own origin (own port), so its pages cannot read StickLLM or another app.
  The browser shows the self-signed certificate warning once per port.
- Open goes to a named tab (`stickllm-<id>`), never a pop-up window.
- Remove deletes the image and keeps `vault/addons/<id>`; delete that folder yourself to erase the data.

Checked on the desktop's Docker (2026-10-27) with the exact flags above (read-only, non-root,
cap-drop ALL, `--log-driver none`, tmpfs, vault binds): all five images pulled by their pinned
digests and answered HTTP 200 on their local port, writing only under `vault/addons/<id>`.
Not yet checked on a stick (ext4 ownership, nft bridge rules, gateway TLS ports).

**Node-RED risk.** Node-RED flows are programs: function and exec nodes run arbitrary code
inside the container, and `http in` nodes serve pages on the Node-RED origin. StickLLM
limits that to the container: no network at all, read-only image, non-root, palette and
npm installs disabled (`node-red-settings.js`), no editor login of its own (the gateway
pairing is the login). Do not import flows you have not read.


### Blocked in v0.5.3

v0.5.3 lists only apps that install, open in their own reused tab, survive a
reboot with the vault, and can be installed by Agent Zero (after the user's
click). As of 0.5.4: Agent Zero, ONLYOFFICE (Office), Tasks.md, Paisa, Trilium,
Node-RED and ComfyUI. Each one is hash pinned; see [VERIFIED.md](VERIFIED.md).

The planned apps below are **hard blocked** on the server, not just hidden:

- They never appear in any list: the kiosk and LAN Apps page, `GET /api/apps`
  (no `hidden` list either), and the Agent Zero `install_app` / `open_app` ids.
- Every install path refuses them, whatever flags the request carries
  (`verified_version`, `accept_unverified`):
  - `POST /api/apps/install` returns `403 {"error":"blocked_app"}`.
  - `POST /api/ui/install-request`, `/api/ui/open-app` and `/api/ui/open-app-seen`
    (Agent Zero, through the gateway) also return 403.
  - The Agent Zero control bridge (`172.30.0.1:8082/install`) returns 403.
  - `stickllm_apps.install_app()` and `stickllm_addons.app()` (the add-on CLI)
    refuse them too.
- Aliases count as well, for example `code-server`, `jupyter`, `searx`,
  `paperless` and `n8n_io`.
- The list lives in `overlay/usr/local/share/stickllm/blocked-apps.list`, next
  to `verified.json`. `scripts/pins.py manifest` copies it into `verified.json`
  (`"blocked_apps"`). `stickllm_verify.BLOCKED_APPS` holds the same ids as a
  built-in fallback: a missing or edited `verified.json` can add ids but never
  unblock one. If the list cannot be loaded at all, the gateway refuses every
  app. `pins.py verify` (run by the ISO build) fails if the three copies differ,
  or if a blocked id is pinned, offered to Agent Zero or defined as an add-on.
- Agent Zero's own built-in private search (its bundled SearXNG, bound to
  127.0.0.1 inside the agent container) is part of Agent Zero, not this
  catalog app, and is not affected.

The planning tables below still describe these apps.

| App | id | Why it is blocked |
| --- | --- | --- |
| Paperless-ngx | `paperless-ngx` | Needs Redis plus OCR worker containers; StickLLM add-ons are one locked-down container each. |
| SnappyMail | `snappymail` | Webmail needs outbound IMAP/SMTP, and add-on containers have no network by design. |
| Immich | `immich` | Needs Postgres, Redis and a machine-learning container (four containers) plus a GPU for search. |
| SearXNG | `searxng` | Already built into Agent Zero (its own private search); a second copy adds nothing. |
| Matrix (Conduit + Element) | `matrix` | Federation and bridges need internet and LAN access; add-on containers have no network. |
| SimpleX Chat | `simplex` | Relay servers only, used from phone and desktop apps; nothing to open in a browser tab. |
| Jitsi Meet | `jitsi` | Four containers including the Java video bridge, and calls need LAN/internet UDP. |
| OnionShare | `onionshare` | Command line plus Tor, which needs internet; no web app to open. |
| Postiz | `postiz` | Node, Postgres and Redis, and posting needs internet access to the social networks. |
| OpenTimestamps + a signing tool | `opentimestamps` | Command-line tools with no web app; timestamping needs internet calendars. |
| code-server and Jupyter | `code-server-jupyter` | Not packaged and security-reviewed for the stick yet (a full terminal and package installs). |
| n8n | `n8n` | Fair-code licence (not OSI open source) and it duplicates Node-RED, which ships. |

---

## Core (starter apps)

| App | License | Role |
|---|---|---|
| **ONLYOFFICE** | AGPL | Documents, spreadsheets, and slides (ONLYOFFICE). The bot can edit open files live. |
| **Paperless-ngx** | GPL | Scans and files receipts and documents, with text recognition and tagging, through a REST API. |
| **SnappyMail** | AGPL | Webmail over IMAP and SMTP, so the bot can triage and draft. Sending is the user’s click. |
| **Trilium** | AGPL | Notes and a knowledge base with an API. |

## Productivity

| App | License | Role |
|---|---|---|
| **Tasks.md** | MIT | Task boards (kanban) saved as plain Markdown files in the vault. |
| **Paisa** | AGPL | Personal finance and budgets on a plain-text ledger, with bank CSV import. |
| **Immich** | AGPL | Photos, with search that runs on your local GPU. |
| **SearXNG** | AGPL | Private web search for the agent, which can run over Tor. |

## Communications

| App | License | Role |
|---|---|---|
| **Matrix** | Apache | Encrypted chat and calls, with bridges to other messengers. |
| **SimpleX** | AGPL | Anonymous messaging with no IDs, with self-hosted relays. |
| **Jitsi** | Apache | Browser video calls. |
| **OnionShare** | GPL | Anonymous file sharing and a drop box over Tor. |

## Publishing

| App | License | Role |
|---|---|---|
| **Postiz** | AGPL | Posts to many social networks at once, with an API. |
| **OpenTimestamps** | LGPL or MIT | Proof that a published file hasn’t been changed. |

## Creative and technical

| App | License | Role |
|---|---|---|
| **ComfyUI** | GPL | Node-based image generation. Uses the NVIDIA GPU when free VRAM allows, else the CPU (slow). |
| **whisper.cpp** and **KittenTTS mini 0.8** | MIT and Apache-2.0 | Chat mic and read-aloud. Baked with the image (see `stickllm-speech.pin`), not a companion app. Not Piper. Not Kitten TTS 2. |
| **code-server** and **Jupyter** | MIT and BSD | Coding and data analysis. |
| **n8n** | fair-code (not OSI open source) | Automations. Prefer an OSI-friendly stack unless license posture is explicit. |
| **Node-RED** | Apache | Flow-based automation. Flows can run code; no palette installs, no internet. |

## Agent

### Egress hardening (v0.5.3)

After the Cohere report (Agent Zero uploading via Alibaba OSS, probing cloud
metadata, and running `unshare -Urm`), the Agent Zero container is
**default-deny** for outbound traffic:

| Layer | What it does |
| --- | --- |
| **nftables** (`stickllm_agent` table) | Drops 169.254.0.0/16, 100.100.100.200, all IPv6, and other RFC1918 except the agent bridge and DNS. The only internet path left is TCP to the host egress proxy on `172.30.0.1:18080`. |
| **Egress proxy** | HTTP/HTTPS CONNECT proxy on the bridge. Refuses metadata hosts, `*.aliyuncs.com` / `*.aliyun.com`, and PUT/PATCH/DELETE. When `egress.json` has `"web_fetch": true` (default), GET/HEAD/POST and CONNECT:443 are allowed for SearXNG / web search. |
| **HTTP_PROXY in the container** | Points at that proxy; `NO_PROXY` keeps llama / the control bridge direct. |
| **DNS sinkhole** | `--add-host` maps metadata and the known OSS hosts from the report to `127.0.0.1`. |
| **Pre-exec scanner** | Plugin extension `tool_execute_before/_30_stickllm_egress.py` scans shell/code tool args for metadata URLs, curl/wget to outside hosts, uploads, and `unshare`/`nsenter`. Blocks the call, logs a warning in the Agent chat, and posts `/egress-event` so `/api/agent/status` shows `egress_blocks`. |
| **seccomp** | `agent-zero-seccomp.json` returns EPERM for `unshare` and for `clone` with `CLONE_NEWUSER`. Combined with `--cap-drop ALL` and `no-new-privileges`. |

LAN services (llama relay, apps bridge, open_app / install_app control) stay on
`172.30.0.0/24` and keep working. The built-in SearXNG bound to 127.0.0.1 inside
the container is unchanged; it reaches the web through the proxy when
`web_fetch` is on. Set `"web_fetch": false` in the USB settings file
`agent-zero/egress.json` to turn that off. Uploads, metadata, and Alibaba Cloud
stay blocked either way.

VM checks (from inside the Agent Zero container):

- `curl http://169.254.169.254/` fails
- `curl -X PUT -T /etc/hostname https://example.com/` fails
- `unshare -Urm true` fails
- `install_app` / `open_app` and LAN apps still work
- Web search still works when `web_fetch` is true

## Requirements

Estimates until the next test boot. The card line is `Disk X GB · RAM X GB · GPU: none/optional/X GB`, with minimum RAM and the recommended figure in parentheses when it differs. Each estimate is labelled **approx.** Agent Zero’s disk and the starter-app footprint below are the figures already measured on the stick. Do not record a measurement for a catalog app that is not installed.

| id | disk_gb (app only) | ram_gb min/rec | vram_gb | gpu | note |
|---|---|---|---|---|---|
| onlyoffice | 3 | 2 / 4 | 0 | none | Heavy for an office suite; 4 GB RAM for smooth editing |
| paperless-ngx | 1.5 | 1 / 2 | 0 | none | + Redis; OCR spikes RAM/CPU; documents stored extra |
| snappymail | 0.1 | 0.1 / 0.25 | 0 | none | Very light |
| trilium | 0.5 | 0.25 / 0.5 | 0 | none | |
| tasks-md | 0.3 | 0.1 / 0.25 | 0 | none | Web UI is built once, offline, at install |
| paisa | 0.1 | 0.1 / 0.25 | 0 | none | Very light |
| immich | 5 | 6 / 8 | 0 or 1-2 | optional | Server + ML + Postgres + Redis; photo library stored extra; GPU ML search uses ~1-2 GB VRAM |
| searxng | 0.2 | 0.25 / 0.5 | 0 | none | + Valkey/Redis; Tor adds ~0.1 GB |
| matrix | 0.2 | 0.25 / 0.5 | 0 | none | Conduit + Element web; bridges add more |
| simplex | 0.1 | 0.1 / 0.25 | 0 | none | SMP/XFTP relay servers; clients are phone/desktop apps |
| jitsi | 2 | 2 / 4 | 0 | none | 4 containers incl. Java video bridge; CPU heavy with many callers |
| onionshare | 0.1 | 0.1 / 0.25 | 0 | none | CLI + Tor |
| postiz | 2.5 | 2 / 4 | 0 | none | Node + Postgres + Redis |
| opentimestamps | 0.05 | 0.05 / 0.05 | 0 | none | Client + minisign; negligible |
| comfyui | 15 | 8 / 16 | 6 / 12-24 | optional | ~7 GB download (PyTorch + CUDA); models extra, put them in the vault (SDXL ~7 GB, Flux 12-24 GB); the local AI model shares the GPU |
| code-server-jupyter | 1.5 | 1 / 2 | 0 | optional | GPU only if notebooks use it |
| n8n | 0.5 | 0.5 / 1 | 0 | none | Pick n8n or Node-RED, not both by default |
| node-red | 0.3 | 0.2 / 0.5 | 0 | none | |
| agent-zero | 4 (measured) | 2 / 4 | 0 | none | Uses llama-server for the model; Kokoro TTS on CPU ~0.5-1 GB RAM; needs a few GB free while unpacking |

Base StickLLM with starter apps: ~25 MB extra, <3 GB RAM with a model loaded (measured on the stick).

After the next test boot, replace these estimates with measured disk (`du` of the app directory) and RAM (`docker stats` or RSS at idle and under use). Leave a figure labelled approx. until that measurement exists. Catalog apps that are not installed stay approx.

Before install, StickLLM checks free host-SSD space and total RAM. Below the minimum it shows a warning and still allows install. GPU required or optional cards show current free VRAM from `nvidia-smi` beside the requirement. If `nvidia-smi` is missing, the card says VRAM is unavailable.

## Notes

- Apps install onto the host SSD apps folder, USB DATA (`/mnt/stickllm-data/apps`), or the unlocked vault. Not `/var/lib/stickllm/apps`.
- Prefer projects with a clear local/API surface so a human UI and an agent can share the same backend.
- License column is for awareness when evaluating ship/bake decisions; third-party terms stay with each upstream project.
- Tracking: [ISSUES.md](../ISSUES.md) **ISS-022**. Roadmap checkboxes: [FEATURES.md](../FEATURES.md).
- **Future — remote App store (ISS-085):** today the Apps page is local only (HTML rows + baked pins). Agreed direction is a signed remote catalog so apps can be added/removed/updated without a new ISO; baked seed and `blocked-apps.list` stay fail-closed offline. Not a v0.8.9 must-bake.

## 0.5.2 behaviour

- **Agent Zero tools:** `install_app` sends a confirm dialog to the screen that is driving the agent (kiosk or a paired LAN browser). Nothing installs until someone clicks Install. `create_spreadsheet` / `open_document` save to and open from `vault/Documents` in ONLYOFFICE; bad paths return `bad_path` and missing files `not_found`. The bridge answers HTTP 409 for every error and the message says why. A loop guard stops after 2 tries.
- **Agent needs USB settings:** Agent Zero starts only when the USB settings partition is mounted. A stick written with no free space (raw ISO size) has no settings partition and no agent.
- **Download policy:** while the vault is unlocked, Chromium downloads go to `vault/Downloads`. When it's locked, downloads are blocked (`DownloadRestrictions=3`). The kiosk applies the policy at start.
- **Context menu:** StickLLM pages have their own right-click menu (cut/copy/paste/select all/link/reload; Shift+right-click gives the native menu). Other pages keep Chromium's native menu.
- **Container DNS:** the Agent Zero container uses the host's resolvers plus 1.1.1.1/9.9.9.9 as fallback. nftables allows port 53 only to those; LAN and the stick's own IP stay blocked from the container.
- **Egress (v0.5.3):** Agent Zero is default-deny. Outbound HTTP(S) goes only through the host proxy on 172.30.0.1:18080; metadata, Alibaba Cloud, uploads, and user namespaces are always blocked. See "Egress hardening" under Agent.
- **Add-on handoff on LAN:** add-ons open on their own gateway TLS port (5451-5455), so a LAN browser must be able to reach those ports.
