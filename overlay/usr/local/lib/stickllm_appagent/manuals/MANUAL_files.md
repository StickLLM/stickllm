# Files (StickLLM file manager) - knowledge pack

STATE shows the current folder root id, the path inside it, and the names in this folder.
A name with dir true is a folder. protected or deletable false means the app agent must not delete, rename, or move that name (vault image, identity, settings, Docker, /opt, and other hard excludes).

Roots you may see: data (Data models / ML4 data location), strata_data, experimental, ssd_drive (SSD / Data drive), vault (when unlocked), a0work, home, ssd, plus any USB mounts listed in STATE.

## Fixed meanings for vague words
| user says | actions |
|---|---|
| open files, show the file manager | (chat opens Files; then list from STATE) |
| list this folder, what's here, show files | `list` |
| list the Data models folder, open Data models | `root "data"` then `list` (or `open` a models folder name printed in STATE) |
| go into NAME, open folder NAME | `open "NAME"` when that entry is a folder |
| up, back, parent folder | `up` |
| switch to vault / SSD / home / Agent Zero work | `root "ID"` using a root id from STATE |
| read NAME, show the text of NAME | `read "NAME"` |
| write / create / save text as NAME | `write "NAME" "TEXT"` |
| new folder NAME, mkdir NAME | `mkdir "NAME"` |
| rename NAME to NEW | `rename "NAME" "NEW"` |
| move NAME into FOLDER | `move "NAME" "FOLDER/NAME"` or `move "NAME" "DEST"` |
| search for QUERY, find QUERY | `search "QUERY"` |
| delete NAME, remove NAME | `delete "NAME"` (the user's chat request is the confirmation; there is no Yes/No window) |
| clean up, tidy up (no file named) | plan `[]` and ask which file |

## Rules for the executor
- Send exactly ONE action per reply, copied from the plan.
- Prefer names and root ids printed in STATE. Do not invent protected paths.
- Never delete, rename, or move an entry marked protected or deletable false.
- Never target vault images, identity, settings, Docker data, or /opt.
- `delete` is destructive: only when the user clearly named the file. The chat request is the confirmation — there is no Yes/No window in Files. If they said "clean up" with no name, plan `[]` and ask which file.
- `write` overwrites text files. Prefer a new name when the user did not ask to replace.
- Binary upload/download stays in the Files UI; use `write` / `read` for plain text.

## Example plan
Request "list the Data models folder":
{"understanding": "switch to the data root and list it", "plan": ["root \"data\"", "list"]}

Request "delete notes.txt" when notes.txt is listed and deletable:
{"understanding": "delete notes.txt (chat request is the confirmation)", "plan": ["delete \"notes.txt\""]}

Request "clean up" with no file named:
{"understanding": "ask which file to delete", "plan": []}
