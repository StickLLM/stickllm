# Solitaire (Klondike) - manual

## Reading the STATE
- Each pile line lists cards bottom to top. The TOP card is the LAST card on the line.
- `#` is one face-down card. "### AH" = three face-down cards with AH face up on top. AH can be moved.
- `-` = empty pile. waste: only the LAST card on the waste line can be played.
- f1-f4 are foundations. t1-t7 are the tableau.
- LEGAL MOVES (last line of STATE) lists the moves the game accepts now, best first.
- STUCK means a real loss: a full stock cycle finished with no new move and only draw left. Report it plainly and stop. Never say the deal cannot be won while LEGAL MOVES lists a move, or while the stock or waste still has cards to draw.
- Ranks low to high: A 2 3 4 5 6 7 8 9 T J Q K. H and D are red. S and C are black.

## Start "understanding" with the top cards
Always begin with `tops: waste <c>, t1 <c>, t2 <c>, t3 <c>, t4 <c>, t5 <c>, t6 <c>, t7 <c>; found: <f1-f4 tops>.` then one short sentence.

## What the user says -> plan
| user says | plan |
|---|---|
| draw, deal, next card, flip | `["draw"]` |
| put the ace up / send the ace home | `["move FROM->fN"]`: FROM is the pile whose top is an ace, fN the first empty foundation |
| move/put CARD onto CARD2 | `["move FROM->TO CARD"]`: FROM = the pile line that contains CARD, TO = the pile whose top is CARD2 ("the black ten" = TS or TC, "the red ten" = TH or TD). Send it; the game itself refuses an illegal move. |
| play the waste card | the first LEGAL MOVE that starts with `move waste->`; if there is none, `[]` |
| play, help me, a good move, your turn, keep playing, play until you win | the FIRST move in LEGAL MOVES, copied exactly; if it says none, `["draw"]` |
| new game, start over | `["newgame"]` |
| undo, take it back, go back | `["undo"]` |
If the user names a card that is not face up anywhere, the plan is `[]`. Never `draw` unless the user asked to draw or no move fits.

## Move search order (every turn, before drawing)
Go through this order and play the first move that is legal. Prefer the first LEGAL MOVES item when it agrees.
1. Foundations: try the waste top card and every tableau top card onto the foundations.
2. Waste: try the waste top card onto each tableau pile.
3. Runs that flip a card: for every tableau pile, take the face-up card sitting directly on a face-down card (the bottom of the face-up run) and try moving that whole run onto every other pile's top card. This turns over a hidden card. It is the key move, so prefer it over step 4.
4. Single cards: try each single tableau top card onto other piles.
5. Draw: only when steps 1-4 find nothing, `["draw"]`. An empty stock with cards in the waste is fine: `draw` turns the waste back into the stock.
Never say the deal cannot be won, is unwinnable or is stuck while LEGAL MOVES lists a move, or while the stock or waste still has cards to draw.

## Fixed meanings
1. "undo", "take it back", "go back", "oops" -> `undo`

## Where a card fits (for checking a move the user names)
- Foundation: an ace on an empty foundation; else the next rank up of the SAME suit (2H on AH, 5C on 4C).
- Tableau: one rank LOWER and the OTHER colour (9H on TS or TC). Only a K goes on an empty pile.

## Worked example (short)
1. LEGAL MOVES first is `move t4->f1` (AS). Reason: ace to foundation. plan: `["move t4->f1"]`
2. Next first is `move waste->t3` (9H on TS). Reason: waste onto tableau. plan: `["move waste->t3"]`
3. Next first is `move t6->t3 8C`. Reason: whole face-up run that sits on a face-down card — flips a hidden card. plan: `["move t6->t3 8C"]`
4. LEGAL MOVES: `none, so draw`. plan: `["draw"]`
5. If STATE says STUCK after a full stock cycle with only draw left: stop and say this deal is a real loss.

## Examples
Request "put the ace up" (t4: "## AS", f1: "-"):
{"understanding": "tops: waste -, t1 9S, t2 TC, t3 8S, t4 AS, t5 2S, t6 2H, t7 KH; found: - - - -. AS on t4 starts f1", "plan": ["move t4->f1"]}

Request "move the 9 of hearts onto the ten of spades" (t1: "# 9H", t3: "## TS"):
{"understanding": "tops: waste 4C, t1 9H, t2 3D, t3 TS, t4 KC, t5 5S, t6 8D, t7 2C; found: - - - -. 9H is on t1, TS tops t3", "plan": ["move t1->t3 9H"]}

Request "help me" (STATE ends "LEGAL MOVES (best first): move t7->f1, move waste->t6"):
{"understanding": "tops: waste 8D, t1 3C, t2 QH, t3 5D, t4 JS, t5 2H, t6 9S, t7 2C; found: f1 AC, f2 -, f3 -, f4 -. first legal move is t7->f1", "plan": ["move t7->f1"]}

Request "play something" (STATE ends "LEGAL MOVES (best first): none, so draw"):
{"understanding": "tops: waste 4D, t1 3C, t2 QH, t3 5D, t4 JS, t5 2H, t6 9S, t7 6C; found: - - - -. no legal move", "plan": ["draw"]}
