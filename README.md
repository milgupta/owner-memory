# owner memory

When an accounting practice is sold, the retiring owner's knowledge about each client usually leaves with him.
Which payments are really loan repayments, whose card is personal, which bill is half personal, who never reads
email. `owner memory` has Claude read what the owner left behind and write that knowledge down for each client,
with proof. Plain code then checks every new month against it.

**This is an independent student project on an invented practice. It is not Numica's system, uses no Numica code
or data, and I am not affiliated with Numica.** The firm, its owner, its clients and every number are made up.

## Why this problem

Numica buys small accounting practices from retiring owners and moves the work onto its own AI platform. In a
December 2026 interview, its CEO said the hardest thing to carry over in an acquisition is client history, client
priorities and the exceptions the owner holds in his head. Their platform already categorizes transactions well.
What a categorizer can't know is what the old owner knew. This project is my attempt at that gap.

## How it works

```
 owner's files per client             Claude (reads only)              plain code
 ------------------------             -------------------              ----------
 emails.txt                    --->   facts, each with:          --->  verify: every quote must be on
 books.csv (Jan 2025-Oct 2026)        - a plain-English summary        the line Claude cited, or the
 return_2025.txt                      - exact quotes + line numbers    fact is shown but never used
                                      - a small rule (which lines,     backtest: run the rule on the
                                        what should be true)           old books ("20 of 20 booked
                                                                       this way")
                                                                              |
 November books, categorized by a                                             v
 generic AI with no memory      ------------------------------------>  check the month: wrong account,
                                                                       an arrangement that ended, an
                                                                       unusual amount, a missing payment,
                                                                       a part-personal bill booked 100%,
                                                                       a new contractor with no W-9
                                                                              |
                                                                              v
                                                               the accountant marks each fact right
                                                               or wrong; a wrong fact stops flagging
```

The model only reads. It never sees the new month and never decides that a line is wrong. Each answer is cached
with a hash of the request, so the demo and tests run with no API calls.

## Results

Tested on the invented practice: 8 small businesses (restaurant, salon, trucking, dental, bakery, auto shop,
landscaper, textile studio), 3,514 lines of old books and 158 November lines. I planted 26 things only the owner
would know. Some are stated in an email, some only show up as a habit in the books, and some ended before the sale.
November has 21 problems that someone who knew the clients would catch.

| | Run 1 (saved) | Run 2 | Run 3 |
|---|---|---|---|
| Planted facts Claude wrote down | 25 / 26 | 25 / 26 | 25 / 26 |
| Facts whose every quote was found on the cited line | 43 / 43 | 42 / 42 | 40 / 40 |
| November problems caught | 20 / 21 | 19 / 21 | 20 / 21 |
| False alarms on lines that were fine | 0 | 0 | 0 |
| Generic categorizer alone | 0 / 21 | | |

It also passed the traps I set:

- A supply company called Henry Schein sits next to a retired partner called Henry Shin.
- A business Amex and a personal Amex come from the same bank.
- Flour orders double every November.
- Quarterly IRS payments aren't due in November.
- Customer cash and the owner's own cash both arrive as cash deposits.

**What it missed:** a utility bill four times its usual size. Claude didn't write down a usual amount for a bill
that nothing in the files called out.

**Claude caught two mistakes in my own test data.** The tax return says the truck's fuel is 60% business, which I
had not put in the answer key. The return's loan balance also didn't match the payments in the books. I fixed both
and re-ran. The scores above use the corrected data.

**Cost and speed:** 10 to 25 seconds per client, about 20,000 tokens in. Each client costs roughly ten to fifteen
cents with `claude-opus-5-5`.

**Limits.** I wrote the invented files myself, so they are cleaner than a real retiring owner's inbox. Eight clients
is small. The rules cover six kinds of facts. A real version would need to read PDFs, scanned returns and years of
email, and would need accountants to judge which facts matter.

## Run it

```
python3.11 -m venv .venv && .venv/bin/pip install -r requirements-ai.txt
.venv/bin/python -m ownermemory serve             # http://127.0.0.1:8767, uses saved readings
.venv/bin/python -m ownermemory evaluate          # the scores above, from saved readings
.venv/bin/python -m unittest discover tests       # 22 tests, no API calls
```

To call Claude yourself: `ant auth login` (or set `ANTHROPIC_API_KEY`), then `python -m ownermemory read`. In the
local app, "Teach Claude something new" sends Claude a note from the owner and rewrites that client's memory.

`python tools/build_static.py` builds the hosted copy in `docs/`.

## Files

- `ownermemory/synth.py`: the invented practice, the planted facts and the November problems (`firm/truth.json`)
- `ownermemory/reader.py`: the instructions to Claude, the output schema, the cache, quote verification and backtests
- `ownermemory/checker.py`: the rules, applied to a month of books, with no model involved
- `ownermemory/evaluate.py`: the scoring
- `ownermemory/web/index.html`: the review app
