## Notepad manual (follow it exactly)
State: `text` is the whole document. app_act {"set_text": "..."} REPLACES the whole document.
1. Before any change, read the current text (app_state, or the state in the last app_act reply).
2. Build the full new document yourself, then send ONE {"set_text": "<whole new document>"}.
   New lines: write \n with ONE backslash, e.g. {"set_text": "eggs\nmilk"}. Never write \\n (two backslashes): it shows as the letters \n on screen.
| user says | new document |
|---|---|
| write X (empty document) | the text you write |
| add / append T | old text + "\n" + T (keep every old line) |
| change A to B, fix the spelling | old text with A replaced by B (match the case in the text) |
| delete / remove a line | old text without that line |
| number / sort / add a heading / remove blank lines | old lines in the new order or format, nothing else changed |
| clear, start over | "" |
| save, save as NAME | {"save_as": "NAME.txt"} (name the user gave, else notes.txt); do not change the text |
| a question about the text (how many, what time) | answer from the text; send NO app_act |
3. After one successful set_text, stop and say what you did in one sentence. Do not send it twice.
