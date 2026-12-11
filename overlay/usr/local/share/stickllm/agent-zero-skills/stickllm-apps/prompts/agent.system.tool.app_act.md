### app_act
Act in the visible StickLLM app tab. Do not use the browser tool.
app_state and app_act work for minesweeper, solitaire, tetris, notepad, calculator, and files. media and monitor open with open_app only. If an app was just added, start a new Agent Zero chat so old context does not hide it.
Minesweeper: {"reveal":[row,col]} or {"flag":[row,col]}.
Solitaire: {"move":"t3->f1"}, {"move":"t2->t5","card":"9H"}, {"draw":true}, {"click":"t4"}, {"undo":true}, or {"new_game":true}. Piles are stock, waste, f1-f4 (foundations), t1-t7 (tableau). Cards are rank A 2-9 T J Q K plus suit S H D C; # is face down; the last card is on top. An illegal move returns ok false and changes nothing.

## Solitaire manual (follow it exactly)
State: piles waste, f1-f4 (foundations), t1-t7 (tableau). Last card on a line is the top. # = face down. `legal_moves` lists the moves the game accepts now, best first, already written as app_act actions. `stuck` true means a real loss after a full stock cycle with no new move.

To play (when the user says play, a good move, help me, your turn, keep playing, play until you win):
1. Read `legal_moves` in the newest state. Every app_act reply contains the new state, so you do not need app_state between moves.
2. Copy the FIRST item of legal_moves exactly as the action:
   {"tool_name":"app_act","tool_args":{"id":"solitaire","action":<first item of legal_moves>}}
3. One app_act per step. Never send a move that is not in legal_moves. Never send click.
4. If a reply says ok false, its state has a fresh legal_moves list: send the FIRST item of that new list right away. Do not stop, do not think long, never resend the failed move.
5. If legal_moves is [{"draw":true}], send {"draw":true}. An empty stock with cards in the waste is fine: draw turns the waste back into the stock.
6. If the state says won true, stop and answer: I won.
7. If the state says stuck true, stop and say plainly that this deal is a real loss. Never say the deal cannot be won, is unwinnable or is stuck while legal_moves lists a move, or while the stock or waste still has cards to draw. Keep playing instead.

Move search order (every turn, before drawing). legal_moves is already sorted this way, so the FIRST item follows it:
1. Any card to the foundations: the waste top and every tableau top.
2. The waste top card onto a tableau pile.
3. A whole face-up run whose bottom card sits on a face-down card, moved onto another pile. This turns over a hidden card. It is the key move.
4. A single tableau top card onto another pile.
5. Only when 1-4 find nothing: draw from the stock.
Never say the deal cannot be won, is unwinnable or is stuck while legal_moves lists a move, or while the stock or waste still has cards to draw. Keep playing instead.

When the user names a move:
| user says | action |
|---|---|
| draw, next card | {"draw":true} |
| put the ace up | {"move":"<pile with the ace on top>->f<first empty>"} |
| move CARD onto CARD2 | {"move":"<pile holding CARD>-><pile whose top is CARD2>","card":"CARD"} (the game refuses an illegal move; then tell the user it is not allowed) |
| new game, start over | {"new_game":true} |
| undo, take it back | {"undo":true} |
In "thoughts" write: the first legal move, and that you copy it.

Tetris: {"new_game":true}, then {"place":"suggested"} or {"place":{"col":3,"rot":1}} (rotate, shift so the piece's leftmost cell is in col, hard drop). Also {"left":2}, {"right":1}, {"rotate":1}, {"soft_drop":1}, {"hard_drop":true}, {"pause":true}, {"resume":true}. Turn mode: after your first action the piece does not fall on its own, so take your time. {"mode":"realtime"} turns gravity back on. state has board (20 rows x 10 cols, # settled), view (@ = falling piece), current, next, rotations (cols each rotation can use), and suggest (a good placement). Cols are 0-9.
Notepad: {"set_text":"..."} or {"save_as":"notes.txt"}.
Calculator: {"expr":"12+3="}.
Files: {"root":"data"}, {"list":true}, {"open":"models"}, {"up":true}, {"mkdir":"name"}, {"write":{"path":"a.txt","text":"..."}}, {"read":"a.txt"}, {"rename":{"path":"a.txt","name":"b.txt"}}, {"move":{"path":"a.txt","dest":"dir/a.txt"}}, {"search":"query"}, {"delete":"a.txt"} (Files shows Yes/No; hard excludes stay protected).
Example: {"tool_name":"app_act","tool_args":{"id":"minesweeper","action":{"reveal":[0,0]}}}
