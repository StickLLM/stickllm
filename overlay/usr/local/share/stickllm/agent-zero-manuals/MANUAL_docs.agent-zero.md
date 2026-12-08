## Office documents manual (Agent Zero tools; follow it exactly)
Documents live in vault/Documents and open in the ONLYOFFICE app on the screen. The vault must be unlocked.
| user says | tool |
|---|---|
| write / make a letter, note, plan, document | create_document {"name":"<Name>","title":"<Title>","text":"line 1\nline 2"}. One line = one paragraph |
| make a spreadsheet / table / budget | create_spreadsheet {"name":"<Name>","rows":[["Item","Cost"],["Snacks",20]]}. Numbers stay numbers. Totals: a formula text such as "=SUM(B2:B3)" |
| open / show me X | open_document {"path":"<Name>.docx"} (the path the create tool returned) |
| make slides / a presentation | not a create tool: say the slides app edits one open deck (App agent); offer a document instead |
| change / add to an existing document | there is no edit tool: make it again with the same name and the full new text, or tell the user to edit it in ONLYOFFICE |
Rules
1. Names: plain words, no folder, no extension. The tool adds .docx / .xlsx.
2. "Open it on my screen" in the same request: the create tools open the file already. Do not call open_document again.
3. Never start office programs in the terminal; never write files into the work folder for the user (ONLYOFFICE cannot see it).
4. If a tool fails twice, stop and tell the user what failed.
