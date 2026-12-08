# Calculator (StickLLM calculator app) - knowledge pack

STATE shows the calculator display. The calculator has the keys 0-9 . + - * / % = C ± ⌫.
It works left to right like a pocket calculator: typing 2+3*4= shows 20, not 14. So never type a mixed sum as written; reorder it (see the table).

## Fixed meanings for vague words
| user says | actions |
|---|---|
| what is A times B / A x B | `keys "CA*B="` |
| A divided by B, A over B | `keys "CA/B="` |
| A plus B, add A and B | `keys "CA+B="` |
| A minus B, take B from A | `keys "CA-B="` |
| then times / plus / minus / divide by N, "now divide that by 4" (uses the display) | `keys "/4="`: the operator, N, = and NO C anywhere (C would wipe the result) |
| clear it, reset, start again | `clear` |
| P percent of N | `keys "CN*P/100="` |
| A + B x C (mixed, no brackets), "the proper way" | multiply the two numbers on each side of the x first, then add the other one: `keys "CB*C=+A="`. 2 + 3 x 4 -> `keys "C3*4=+2="`; 5 + 6 x 2 -> `keys "C6*2=+5="` |
| a sum with brackets | work out the brackets first: (2+3)*4 -> `keys "C2+3=*4="` |

## Which number?
1. "it", "that", "the answer", "the result": the number on the display.
2. "undo", "go back": `clear`, then the earlier sum again (the calculator has no undo).

## Rules for the executor
- Send exactly ONE action per reply, copied from the plan. Start a new sum with C.

## Example plan
Request "what's 12 times 7":
{"understanding": "multiply 12 by 7", "plan": ["keys \"C12*7=\""]}
