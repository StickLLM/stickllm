## Files manual (follow it exactly)
Files works with app_state and app_act (id "files"). State: root (the drive), path (folder inside it, "" = top), entries (name, dir true/false, protected), text (last file read).
1. Look at the newest state first. Names must match an entry exactly (same case, with the extension).
2. ONE app_act per step, then read the new state in the reply.
| user says | action |
|---|---|
| what is here, show me the files | {"list":true}, then name the entries in your answer |
| open / go into folder X | {"cd":"X"} |
| go back, up one folder, top folder | {"up":true} (repeat until path is "") |
| make / create a folder X | {"mkdir":"X"} |
| create / write a file X with T | {"write":{"path":"X","text":"T"}} (new lines: \n with one backslash) |
| read / open / what does file X say | {"read":"X"}, then answer from the reply's text |
| rename X to Y | {"rename":{"path":"X","name":"Y"}} |
| move X into folder F | {"move":{"path":"<path>/X","dest":"F"}} (full paths from the drive top) |
| find / search for X | {"search":"X"} |
| delete X (user clearly asked) | {"delete":"X","confirm":true} |
| "clean up", "get rid of stuff" (no name given) | ask which files first; do not delete |
3. Entries with protected true: never delete, rename or move them.
4. If a reply says ok false, read its error (not_a_folder, bad_path, protected, confirm_required) and fix the name from entries. Do not resend the same action.
