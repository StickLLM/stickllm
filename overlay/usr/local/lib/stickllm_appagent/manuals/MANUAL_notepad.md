# Notepad (StickLLM text editor app) - knowledge pack

STATE shows the whole document text (long documents are shortened in the middle).

## Fixed meanings for vague words
| user says | actions |
|---|---|
| write / type / put "T" (empty document) | `settext "T"` |
| write a list / poem / note about X | `settext "..."` with the text you write; use \n between lines |
| add / append / also write T, add a line T | `append "T"` |
| replace / change A to B, fix the spelling of A | `replace "A" "B"` |
| replace every comma / dash / symbol with another | `replace "," ";"` (each text in its own quotes, even one character) |
| clear it, start over, delete everything | `clear` |
| save, save as, save it to a file | `saveas` (writes Home as notes.txt — never a dialog) |
| save as NAME, save as NAME.txt | `saveas "NAME.txt"` |
| number / sort / reorder the lines, add a heading at the top, remove blank lines, reformat | ONE `settext "..."` with the whole new document (copy every other line from STATE unchanged) |
| delete / remove a line or item | `replace "LINE\n" ""` with the exact line from STATE, or one `settext` without that line |
| a question about the text (how many, what time, what does it say) | answer it in "understanding"; plan `[]` (do not change the document) |

## Which text? (resolve every reference against STATE)
1. "it", "that line", "the last line": text in STATE; copy it exactly into `replace`.
2. "instead" right after a change: replace the text you wrote last time with the new text. Never add it a second time.
3. "undo that", "never mind", "put it back", "oops", "go back": `undo` (it reverts the whole previous request).

## Rules for the executor
- Send exactly ONE action per reply, copied from the plan.
- `replace` needs OLD text that is in STATE exactly (same case and spaces).
- One action per plan item. Never join actions with ";" in one item.
- Never ask the user to pick the name in a dialog. `saveas` / `saveas "NAME.txt"` writes through Files to Home (or unlocked vault). Default name is notes.txt.

## Example plan
Request "write a shopping list with eggs, milk and bread":
{"understanding": "new document: a three-item shopping list", "plan": ["settext \"Shopping list\\n- eggs\\n- milk\\n- bread\""]}

Request "save as groceries.txt":
{"understanding": "save the document as groceries.txt in Home", "plan": ["saveas \"groceries.txt\""]}
