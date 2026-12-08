# Third-party notices

StickLLM's own code is under the PolyForm Noncommercial License 1.0.0 (see
`LICENSE`). The components below are bundled in the web UI and keep their own
licences. Each one ships with its full licence text next to its files; this list
is the index. The build copies this file into the image as
`/opt/stickllm/ui/THIRD_PARTY_NOTICES.md`, and the web UI serves it at
`/THIRD_PARTY_NOTICES.md`.

Debian/Linux packages, llama.cpp, Agent Zero, drivers, optional model weights
downloaded from the catalog and the optional companion apps installed from the
Apps catalog are covered by their own packages and are not listed here. The one
model baked into the ISO is listed below.

## Spark X2.6 4B (baked default model, from 0.8.16)

- Used for: the default chat / agent model, file `Spark-X2.6-4B-Q8_0.gguf`
  (`/opt/stickllm/models/appagent/`)
- Upstream: https://huggingface.co/XHToken/Spark-X2.6-4B-GGUF (base model
  https://huggingface.co/XHToken/Spark-X2.6-4B)
- Authors: XHToken / SparkLLM Team
- Copyright: Copyright 2026 XHToken (from the upstream `LICENSE`)
- Licence: Apache License 2.0. The verbatim upstream licence text ships next to
  the model (`/opt/stickllm/models/appagent/LICENSE-Spark-X2.6-4B-GGUF.txt`), in
  the UI (`/opt/stickllm/ui/licenses/`) and in this repo
  (`licenses/Spark-X2.6-4B-GGUF-LICENSE.txt`, SHA-256
  `525c465ab952779d2d360a9ff36f7f49ae018a23d80302ff839a850a77784c36`).
- Modifications: none. The GGUF is the file published upstream, byte for byte
  (SHA-256 `145c2aa606820663f26ad530b8fc141ed885e2e9ca29f9be7c3bfe8931d58b81`,
  checked at build time). The upstream repository has no NOTICE file.
- Source/attribution text shipped with the model: `SOURCE-Spark-X2.6-4B-GGUF.txt`
  (same folder; `licenses/Spark-X2.6-4B-GGUF-SOURCE.txt` in the repo).
- Not endorsed by the authors; "AS IS", no warranty (Apache-2.0 sections 7 and 8).

## FileBrowser Quantum v2.1.0-stable (baked Files app)

- Used for: the Files app at `/apps/files` (pair-gated via StickLLM gateway)
- Upstream: https://github.com/gtsteffaniak/filebrowser release **v2.1.0-stable**
  (commit `487e52a`), asset `linux-amd64-filebrowser`
- Licence: Apache License 2.0 — pin + NOTICE + LICENSE under
  `third_party/filebrowser-quantum/`; baked to
  `/usr/local/lib/stickllm/filebrowser-quantum/`
- Modifications: **none**. Fetched and SHA-256 verified at bake time
  (`live-build/filebrowser-quantum.pin`, sha256
  `d63373fdb96c0b466f28a06a87bf4694c78c59cbe1830f8b36b091c9e367687a`).
  StickLLM policy stays in the gateway / sync helpers.
- Analytics / tip-ware: left **disabled** in generated config.

## Agent Zero logo

The official Agent Zero “A0” mark is used on the StickLLM desktop icon and
related UI with permission from Agent Zero (Jan Tomášek). Approval screenshot
and asset notes: [docs/legal/AGENT-ZERO-LOGO.md](docs/legal/AGENT-ZERO-LOGO.md).

## WinBox.js 0.2.82

- Used for: the desktop (windowed) layout, `ui/desktop.js`
- Files: `ui/vendor/winbox-0.2.82/` (served as `/vendor/winbox-0.2.82/`)
- Upstream: https://github.com/nextapps-de/winbox
  (npm `winbox@0.2.82`, https://registry.npmjs.org/winbox/-/winbox-0.2.82.tgz)
- Copyright: Thomas Wilkerling, Nextapps GmbH
- Licence: Apache License 2.0 — full text in `ui/vendor/winbox-0.2.82/LICENSE`
- Modifications: none. Pinned version, hashes and provenance in
  `ui/vendor/winbox-0.2.82/VENDOR.txt`. Upstream ships no NOTICE file.

## Bundled starter apps

| App | Upstream | Licence | Licence file |
|---|---|---|---|
| Notepad (text-editor) | https://github.com/GoogleChromeLabs/text-editor | Apache-2.0 | `ui/apps/notepad/LICENSE` |
| Minesweeper (JSMinesweeper) | https://github.com/DavidNHill/JSMinesweeper | MIT, (c) 2022 David N Hill | `ui/apps/minesweeper/LICENSE` |
| Solitaire (SolitaireLib) | https://github.com/zzymyn/SolitaireLib | MIT, (c) 2020 zzymyn | `ui/apps/solitaire/LICENSE` |
| Tetris (javascript-tetris) | https://github.com/jakesgordon/javascript-tetris | MIT, (c) 2011-2016 Jake Gordon and contributors | `ui/apps/tetris/LICENSE` |

Pinned commits and the edits StickLLM made are in each app's `SOURCES.txt`.
Files, Calculator, Media and System monitor are StickLLM's own code.

## Xfce desktop (0.5.7, Debian packages, unmodified)

On the stick's own screen the desktop is stock Xfce 4.18 on Xorg, installed
from the Debian bookworm archive exactly as published (recommends off). StickLLM
does not modify, patch, fork or rebuild Xfce or Xorg. It only writes their
settings: xfconf XML defaults (`/etc/stickllm/xfce/xdg`), an Xfce
`/etc/xdg/xfce4/kiosk/kioskrc`, `/etc/X11/Xwrapper.config`, and an Xorg config
file generated at start by `stickllm-kiosk`. Browser windows are moved and
sized by running the stock `wmctrl`, `xdotool` and `xprop` programs from
StickLLM's own `/usr/local/lib/stickllm_wm.py` (separate processes; nothing
linked or copied). StickLLM's apps open in Chromium windows; no StickLLM code is
linked against Xfce or Xorg. Licence texts ship as
`/usr/share/doc/<package>/copyright`.

| Package (Debian bookworm) | Upstream | Licence |
|---|---|---|
| xfwm4, xfce4-panel, xfce4-session, xfce4-settings, xfdesktop4, xfconf, xfce4-terminal (and their libxfce4ui/libxfce4util/garcon/exo/vte libraries) | https://xfce.org | GPL-2+ (programs), LGPL-2+ (libraries) |
| xterm | https://invisible-island.net/xterm/ | MIT-style |
| xserver-xorg-core, xserver-xorg-input-libinput, x11-xserver-utils, x11-utils | https://x.org | MIT/X11 and similar permissive licences |
| wmctrl | https://sites.google.com/site/tstyblo/wmctrl | GPL-2+ |
| xdotool | https://github.com/jordansissel/xdotool | BSD-3-Clause |
| xclip | https://github.com/astrand/xclip | GPL-2+ |
| dbus-x11 | https://www.freedesktop.org/wiki/Software/dbus/ | AFL-2.1 or GPL-2+ |
| adwaita-icon-theme | https://gitlab.gnome.org/GNOME/adwaita-icon-theme | LGPL-3 or CC-BY-SA-3.0 |

These are used as unmodified Debian binaries, with their source available from
the Debian archive (`apt-get source <package>`). Xfce's other recommended packages
(thunar, xfce4-appfinder, ...) are **not** installed. 0.8.3 adds `xfce4-terminal`
and `xterm` for the Apps desk Terminal icon, plus `xclip` so Devices Copy can
bridge the SSH password onto X11 CLIPBOARD/PRIMARY for Terminal paste. 0.5.7 removed sway, swaybg, cage,
weston and wlroots from the image. 0.5.8 adds back `cage` (MIT,
https://github.com/cage-kiosk/cage) with `wlroots` (MIT) and `xwayland` (MIT)
for the fallback browser kiosk only, and `kbd` (GPL-2+) and
`console-setup-linux` (GPL-2+; Terminus font, OFL-1.1) for the console font.
sway stays removed.

`grim` (MIT) was used only to take screenshots in a test VM; it is not in the
image's package list.

