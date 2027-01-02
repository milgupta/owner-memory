# owner memory

When an accounting practice is sold, the retiring owner's knowledge about each client usually leaves with him.
Which payments are really loan repayments, whose card is personal, which bill is half personal, who never reads
email.

**Drop in the PDF the owner left for a client, and a Claude agent does the handover.** It reads the packet,
writes down what the owner knew with the page each fact came from, checks the first month after the sale, fixes
the bookings the owner's rules settle, and drafts a question to the client for everything else, the way the owner
used to reach them. The accountant only approves.

**Live demo:** https://milgupta.github.io/owner-memory/ (replays of real runs; upload needs the local version)

**This is an independent student project on an invented practice. It is not Numica's system, uses no Numica code
or data, and I am not affiliated with Numica.** The firm, its owner, its clients and every number are made up.

## Why this problem

Numica buys small accounting practices from retiring owners and moves the work onto its own AI platform. In a
December 2026 interview, its CEO said the hardest thing to carry over in an acquisition is client history, client
priorities and the exceptions the owner holds in his head. Their platform already categorizes transactions well.
What a categorizer can't know is what the old owner knew. This project is my attempt at that gap.

## The handover agent

```
 handover PDF (11-14 pages)          Claude, with tools                     plain code behind each tool
 --------------------------          ------------------                     ---------------------------
 cover page                   --->   search_ledger ("CARD 4417")      --->  ledger rows parsed from the PDF
 email with the client               save_fact (summary, rule,        --->  is the quote on that page? does
 2025 tax return                       page + exact quote)                  the rule fit the old ledger?
 general ledger, 22 months           read_new_month                   --->  November, as the firm's software
                                                                            booked it
                                     check_month                      --->  the checker lists what does not
                                                                            fit the usable facts
                                     resolve (fix / ask the client /  --->  a fix must follow the owner's rule;
                                       leave for the accountant)            a question needs who, how, when
                                     review_sources                   --->  every email and return line, with
                                                                            the facts that cite it
                                     finish                           --->  refused until every problem is
                                                                            settled, the packet was reread, and
                                                                            the month was checked against the
                                                                            final facts
```

Claude decides the order and checks its own work. When code says a quote is not on the page, or refuses a fix
that contradicts the owner's rule, Claude sees that and corrects itself. Nothing is booked or sent; fixes and
message drafts wait for the accountant.

### How the agent did

Same invented practice as below: 8 clients, 26 planted facts, 21 November problems. One PDF per client.

| | First version | With the rereading step | Repeat run |
|---|---|---|---|
| Planted facts written down | 25 / 26 | 26 / 26 | 26 / 26 |
| November problems caught | 17 / 21 | 21 / 21 | 21 / 21 |
| Problems settled (fixed, or a question drafted) | 17 / 17 | 21 / 21 | 21 / 21 |
| False alarms | 0 | 0 | 0 |
| Handovers finished | 8 / 8 | 8 / 8 | 8 / 8 |
| Time per client | 35 s | 52 s | 39 s |
| Cost for all 8 | $2.96 | $3.51 | $2.11 |

The first version missed that the landscaper's tax return puts fuel at 60% business. The fact sits in the same
sentence as the truck loan, which it did record, and missing it hid 4 problem lines. So I added `review_sources`:
before it may finish, the agent rereads every email and tax return line, with the facts that already cite it. Both
runs since have found all 26. The repeat cost less because the PDF and instructions were still in the prompt cache.

The client messages follow what the packet says about each client. Rosa only reads texts, so she gets a text
between lunch and dinner service. Gina gets a Monday-morning call because Monday is her day off. Carol keeps the
books, so she gets the email, not Ben.

**Limits of the agent.** I generated the PDFs, so their text extracts cleanly. A scanned page has no text for code to
check quotes against, so a fact from one would never be usable until OCR is added. The hosted site replays recorded
runs, because a static page can't call Claude.

## The first version: owner memory

Before the agent, I built the reading step on its own: Claude reads the owner's files as text and writes the
facts, and code checks the month. The client pages under "All clients" show that version.

### How it works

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
                                                                       unusual amount, a missing payment
                                                                       or one of the wrong size,
                                                                       a part-personal bill booked 100%,
                                                                       a new contractor with no W-9
                                                                              |
                                                                              v
                                                               the accountant marks each fact right
                                                               or wrong; a wrong fact stops flagging
```

The model only reads. It never sees the new month and never decides that a line is wrong. Each answer is cached
with a hash of the request, so the demo and tests run with no API calls.

### Results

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

**Fixed payments of the wrong size.** For a payment that should arrive every month, Claude also writes down the amount
when it is fixed, such as rent or a loan. Code now checks it. No planted problem tests this, so I changed each such
November payment by 10% down, 10% up and double: all 24 changes to the saved reading's payments are flagged, and none
were before. Run on the 22 old months, the same rules flag only the 12 months before Bella's rent went up.

**Fixed payments made twice.** Some payees are paid twice a month on purpose, so the old books decide what is normal:
a fixed payment is flagged when it arrives more often in a month than it ever did in 22 months of history. I repeated
each of the 8 fixed payments that arrived in November, and all 8 repeats are flagged (none were before). Run on the old
months, each compared only with the months before it, the check raises no false alarms in 168 client-months. It stays
quiet when last month's payment came late, and when there is no history to compare with.

**Limits.** I wrote the invented files myself, so they are cleaner than a real retiring owner's inbox. Eight clients
is small. The rules cover six kinds of facts. A real version would need scanned returns, years of email, and
accountants to judge which facts matter.

## Run it

```
python3.11 -m venv .venv && .venv/bin/pip install -r requirements-ai.txt
.venv/bin/python -m ownermemory serve             # http://127.0.0.1:8767, uses saved readings
.venv/bin/python -m ownermemory evaluate          # the scores above, from saved readings
.venv/bin/python -m unittest discover tests       # 35 tests, no API calls
```

To run the agent live: `ant auth login` (or set `ANTHROPIC_API_KEY`), start `serve`, and drop a PDF on the page or
press Run on a sample. From the command line: `python -m ownermemory agent --client bella` (saves to
`agent_runs/`), or `--pdf any.pdf`. `python -m ownermemory packets` writes the sample PDFs.

To call Claude yourself: `ant auth login` (or set `ANTHROPIC_API_KEY`), then `python -m ownermemory read`. In the
local app, "Teach Claude something new" sends Claude a note from the owner and rewrites that client's memory.

`python tools/build_static.py` builds the hosted copy in `docs/`.

## Files

- `ownermemory/packet.py`: writes each client's handover PDF, and reads text and ledger rows back out of any PDF
- `ownermemory/agent.py`: the agent: instructions, tools, the code behind each tool, and the loop
- `agent_runs/`: the recorded runs the hosted site replays (and the tests score)

- `ownermemory/synth.py`: the invented practice, the planted facts and the November problems (`firm/truth.json`)
- `ownermemory/reader.py`: the instructions to Claude, the output schema, the cache, quote verification and backtests
- `ownermemory/checker.py`: the rules, applied to a month of books, with no model involved
- `ownermemory/evaluate.py`: the scoring
- `ownermemory/web/index.html`: the review app
