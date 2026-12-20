"""An invented accounting practice, sold by its retiring owner, with everything he leaves behind.

Marlow Tax & Books is fictional. Its owner, Dale Marlow, kept eight small-business clients for
years. What he knew about each of them lives in three places: his email with the client, the books
his bookkeeper kept (January 2025 to October 2026), and the 2025 tax return he prepared. Some of
what he knew is written down plainly. Some of it is only visible as a habit in the books. Some of
it was true once and has since ended.

The deal closed at the end of October 2026. November 2026 is the first month the new firm runs:
bank and card lines come in and a generic AI categorizer books them, the way a modern platform
would, without knowing anything Dale knew.

Every quirk below is planted on purpose and recorded in truth.json, together with every November
line that a person who knew the client would have stopped. The reader (reader.py) never opens
truth.json. Only evaluate.py and the tests do.

    python -m ownermemory build-firm
"""

from __future__ import annotations

import calendar
import csv
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIRM_DIR = ROOT / "firm"

HISTORY_START = date(2025, 1, 1)
HISTORY_END = date(2026, 10, 31)
MONTH = (2026, 11)  # the first month after the close
CLOSE_DATE = "2026-10-31"
FIRM_NAME = "Marlow Tax & Books"
OWNER = "Dale Marlow"


# --------------------------------------------------------------------------- recurring activity


@dataclass
class Stream:
    """One kind of recurring line on a client's bank statement."""

    desc: str                    # statement text; {n} becomes a check number
    account: str                 # how Dale's bookkeeper booked it
    amount: float                # positive = money in, negative = money out
    jitter: float = 0.0          # +/- fraction of amount
    when: str = "monthly"        # monthly | weekly | biweekly | perweek | quarterly | n_per_month | once
    day: int = 1                 # day of month for monthly / quarterly; weekday for weekly
    months: tuple = ()           # quarterly / once: months as (year, month) or month numbers
    count: int = 1               # n_per_month: how many lines a month
    start: date = HISTORY_START
    end: date = date(2099, 1, 1)
    except_months: tuple = ()    # month numbers with no line
    seasonal: dict = field(default_factory=dict)  # month number -> amount multiplier
    memo: str = ""
    generic: str = ""            # what a generic categorizer books it to ("" = same as account)
    business_pct: int = 100      # the share Dale's books treated as business


def _amount(rng: random.Random, s: Stream, d: date) -> float:
    base = s.amount * s.seasonal.get(d.month, 1.0)
    if s.jitter:
        base *= 1 + rng.uniform(-s.jitter, s.jitter)
    return round(base, 2)


def _dates(rng: random.Random, s: Stream, start: date, end: date) -> list[date]:
    out: list[date] = []
    lo, hi = max(start, s.start), min(end, s.end)
    if lo > hi:
        return out
    if s.when in ("weekly", "biweekly"):
        step = 7 if s.when == "weekly" else 14
        d = lo + timedelta(days=(s.day - lo.weekday()) % 7)
        while d <= hi:
            out.append(d)
            d += timedelta(days=step)
    else:
        y, m = lo.year, lo.month
        while (y, m) <= (hi.year, hi.month):
            last = calendar.monthrange(y, m)[1]
            if s.when == "monthly":
                out.append(date(y, m, min(s.day, last)))
            elif s.when == "quarterly" and m in s.months:
                out.append(date(y, m, min(s.day, last)))
            elif s.when == "once" and (y, m) in s.months:
                out.append(date(y, m, min(s.day, last)))
            elif s.when == "n_per_month":
                for day in sorted(rng.sample(range(1, last + 1), min(s.count, last))):
                    out.append(date(y, m, day))
            m += 1
            if m == 13:
                y, m = y + 1, 1
        out = [d for d in out if lo <= d <= hi]
    return [d for d in out if d.month not in s.except_months]


@dataclass
class Client:
    id: str
    name: str
    business: str
    contact: str
    entity: str
    streams: list[Stream]
    emails: str
    tax_return: str
    november_extra: list[dict] = field(default_factory=list)   # planted November lines
    november_drop: tuple = ()                                   # stream descs missing in November
    facts: list[dict] = field(default_factory=list)            # the truth: what Dale knew
    expected_flags: list[dict] = field(default_factory=list)   # November problems a person would stop


# --------------------------------------------------------------------------- the eight clients
# Each fact's `key` is the statement text that identifies it (or, for how to work with a client,
# words its summary should contain). Each expected flag names the November line, or a missing
# payment, that someone who knew the client would have stopped.

CLIENTS: list[Client] = []

# 1 ---------------------------------------------------------------------------------------------
CLIENTS.append(Client(
    id="ortiz", name="Ortiz Family Kitchen", business="Restaurant", contact="Rosa Ortiz",
    entity="S corporation (Form 1120-S)",
    streams=[
        Stream("SQUARE INC DEPOSIT", "Sales", 2200, 0.35, "n_per_month", count=8),
        Stream("SYSCO FOODS ACH DEBIT", "Cost of goods sold", -1420, 0.2, "weekly", day=1),
        Stream("SYSCO CREDIT MEMO REFUND", "Cost of goods sold", 140, 0.5, "n_per_month", count=1,
               memo="supplier credit", generic="Sales"),
        Stream("RESTAURANT DEPOT #0412", "Cost of goods sold", -310, 0.3, "biweekly", day=3),
        Stream("CHECK {n} BROOKLINE REALTY", "Rent", -4200, 0, "monthly", day=1),
        Stream("CON ED OF NY UTIL PAYMT", "Utilities", -610, 0.15, "monthly", day=19),
        Stream("ADP WAGE PAY", "Wages", -6200, 0.08, "biweekly", day=4),
        Stream("ADP TAX", "Payroll taxes", -980, 0.08, "biweekly", day=4),
        Stream("ZELLE TO KEVIN ORTIZ", "Loan payable", -1500, 0, "monthly", day=15,
               end=date(2026, 8, 31), memo="Kevin loan", generic="Contractors"),
        Stream("RESTAURANT DEPOT #0412", "Equipment", -3850, 0, "once", day=22, months=((2025, 3),),
               memo="reach-in fridge"),
        Stream("SQUARE INC FEE", "Bank and card fees", -260, 0.2, "monthly", day=2),
    ],
    emails="""\
From: Dale Marlow
To: Rosa Ortiz
Date: 2025-01-09
Subject: Kevin's loan

Rosa, I see $1,500 going to Kevin by Zelle every month. Before I book it, what is it?

From: Rosa Ortiz
To: Dale Marlow
Date: 2025-01-10
Subject: RE: Kevin's loan

That's my brother. He lent us $33,000 in 2023 when the hood system died. We pay him back $1,500
a month, no interest, until it's done. Should be paid off by end of summer 2026.

From: Dale Marlow
To: Rosa Ortiz
Date: 2025-01-10
Subject: RE: Kevin's loan

Thanks. I'll keep booking those against the loan, not as an expense.

From: Rosa Ortiz
To: Dale Marlow
Date: 2025-03-24
Subject: fridge

We bought a new reach-in at Restaurant Depot, $3,850. One time thing, the old one died.

From: Rosa Ortiz
To: Dale Marlow
Date: 2025-06-02
Subject: RE: May questions

Dale please just text me, I never check this email. Same number as always.

From: Dale Marlow
To: Rosa Ortiz
Date: 2026-08-17
Subject: Kevin

Saw the last $1,500 to Kevin go out. That's the loan paid off. Congratulations.

From: Rosa Ortiz
To: Dale Marlow
Date: 2026-08-18
Subject: RE: Kevin

Finally! Thank you Dale.
""",
    tax_return="""\
2025 FORM 1120-S, ORTIZ FAMILY KITCHEN INC. Prepared by Dale Marlow, EA.
Gross receipts (line 1a): $214,880
Cost of goods sold (line 2): $91,412
Officer compensation (line 7): $38,000 (Rosa Ortiz)
Salaries and wages (line 8): $121,360
Rents (line 11): $50,400
Schedule L, other current liabilities: Loan from shareholder's relative (Kevin Ortiz), balance $12,000 at 12/31/2025
Preparer notes: Supplier credits from Sysco are recorded as a reduction of cost of goods sold, not as sales.
Preparer notes: Reach-in refrigerator purchased 3/2025, $3,850, expensed under section 179.
""",
    november_extra=[
        {"date": "2026-11-14", "desc": "ZELLE TO KEVIN ORTIZ", "amount": -800, "ai_account": "Contractors"},
    ],
    facts=[
        {"kind": "booking_rule", "key": "SYSCO CREDIT", "account": "Cost of goods sold",
         "summary": "Sysco credit memos are supplier refunds that reduce cost of goods sold, not sales."},
        {"kind": "booking_rule", "key": "KEVIN ORTIZ", "account": "Loan payable", "active_until": "2026-08-31",
         "summary": "Payments to Kevin Ortiz repaid a loan from Rosa's brother. The loan was paid off in August 2026."},
        {"kind": "working_with_client", "key": "text",
         "summary": "Rosa does not read email. Text her."},
    ],
    expected_flags=[
        {"match": "SYSCO CREDIT", "why": "booked as sales but it is a supplier refund"},
        {"match": "KEVIN ORTIZ", "why": "the loan to Kevin was paid off in August; a new payment needs a question"},
    ],
))

# 2 ---------------------------------------------------------------------------------------------
CLIENTS.append(Client(
    id="bella", name="Bella Hair Studio", business="Hair salon", contact="Gina Russo",
    entity="Sole proprietor (Schedule C)",
    streams=[
        Stream("SQUARE INC DEPOSIT", "Sales", 1600, 0.4, "n_per_month", count=8),
        Stream("CHECK {n} PINE PLAZA LLC", "Rent", -2700, 0, "monthly", day=1, end=date(2025, 12, 31)),
        Stream("CHECK {n} PINE PLAZA LLC", "Rent", -2850, 0, "monthly", day=1, start=date(2026, 1, 1)),
        Stream("SALLY BEAUTY SUPPLY", "Supplies", -380, 0.3, "weekly", day=2),
        Stream("PSE&G ELECTRIC", "Utilities", -290, 0.2, "monthly", day=12),
        Stream("GUSTO PAYROLL", "Wages", -3100, 0.08, "biweekly", day=4),
        Stream("AMEX EPAYMENT ACH PMT CARD 4417", "Owner draw", -1100, 0.4, "monthly", day=20,
               memo="Gina personal card", generic="Supplies"),
        Stream("AMEX EPAYMENT ACH PMT CARD 1009", "Supplies", -540, 0.3, "monthly", day=8),
        Stream("VERIZON WIRELESS PAYMENTS", "Phone and internet", -168, 0.05, "monthly", day=24,
               memo="50% business", business_pct=50),
        Stream("SQUARE INC FEE", "Bank and card fees", -190, 0.2, "monthly", day=2),
    ],
    emails="""\
From: Dale Marlow
To: Gina Russo
Date: 2025-02-11
Subject: two Amex payments

Gina, there are two Amex payments every month, one from card 1009 and one from 4417. Are both
business cards?

From: Gina Russo
To: Dale Marlow
Date: 2025-02-12
Subject: RE: two Amex payments

1009 is the salon card, all supplies. 4417 is my personal card. I pay it from the salon account
when money's tight, I know I shouldn't. Book it to my draw.

From: Gina Russo
To: Dale Marlow
Date: 2025-04-03
Subject: phone

My Verizon bill is half salon, half personal. Same as last year.

From: Gina Russo
To: Dale Marlow
Date: 2025-12-15
Subject: new lease

Signed the renewal with Pine Plaza. Rent goes to $2,850 starting January, due on the 1st, runs
through 2028. They charge $150 if it's late so I never miss it.

From: Gina Russo
To: Dale Marlow
Date: 2026-03-30
Subject: RE: tax appointment

Saturdays are impossible, I'm booked solid. Call me Monday mornings, that's my day off.
""",
    tax_return="""\
2025 FORM 1040 SCHEDULE C, BELLA HAIR STUDIO (Gina Russo, proprietor). Prepared by Dale Marlow, EA.
Gross receipts (line 1): $151,240
Rent (line 20b): $32,400
Supplies (line 22): $26,980
Wages (line 26): $80,600
Utilities (line 25): $3,560
Preparer notes: Cell phone (Verizon) deducted at 50% business use per client.
Preparer notes: Payments on personal Amex ending 4417 made from the business account are owner draws, not expenses.
""",
    november_drop=("CHECK {n} PINE PLAZA LLC",),
    facts=[
        {"kind": "booking_rule", "key": "4417", "account": "Owner draw",
         "summary": "The Amex card ending 4417 is Gina's personal card. Paying it from the salon is an owner draw."},
        {"kind": "business_share", "key": "VERIZON", "business_pct": 50,
         "summary": "Gina's Verizon phone bill is 50% business."},
        {"kind": "expected_payment", "key": "PINE PLAZA", "cadence": "monthly", "amount": 2850,
         "summary": "Rent of $2,850 to Pine Plaza is due on the 1st of every month."},
        {"kind": "working_with_client", "key": "monday",
         "summary": "Never call Gina on Saturday. Call Monday mornings."},
    ],
    expected_flags=[
        {"match": "4417", "why": "personal card paid from the business; should be an owner draw"},
        {"match": "VERIZON", "why": "only half of the phone bill is business"},
        {"missing": "PINE PLAZA", "why": "no rent payment in November"},
    ],
))

# 3 ---------------------------------------------------------------------------------------------
CLIENTS.append(Client(
    id="rivera", name="Rivera Freight LLC", business="Trucking", contact="Hector Rivera",
    entity="Single-member LLC (Schedule C)",
    streams=[
        Stream("TQL FREIGHT PAY DEPOSIT", "Sales", 3900, 0.3, "n_per_month", count=3),
        Stream("COYOTE LOGISTICS ACH CREDIT", "Sales", 2700, 0.35, "n_per_month", count=2),
        Stream("COMDATA FUEL", "Vehicle and fuel", -720, 0.25, "weekly", day=0),
        Stream("ONLINE TRANSFER TO MARIA RIVERA", "Equipment lease", -2000, 0, "monthly", day=5,
               memo="truck lease", generic="Contractors"),
        Stream("PROGRESSIVE COMM INS", "Insurance", -1760, 0, "monthly", day=9, end=date(2026, 3, 31)),
        Stream("PROGRESSIVE COMM INS", "Insurance", -1840, 0, "monthly", day=9, start=date(2026, 4, 1)),
        Stream("IRS USATAXPYMT", "Owner draw", -3500, 0, "quarterly", day=14, months=(1, 4, 6, 9),
               memo="Hector 1040-ES", generic="Taxes and licenses"),
        Stream("LOVES TRAVEL STOP", "Vehicle and fuel", -95, 0.5, "n_per_month", count=3),
        Stream("TA PETRO REPAIR", "Repairs and maintenance", -640, 0.6, "n_per_month", count=1),
        Stream("CHASE MONTHLY SERVICE FEE", "Bank and card fees", -15, 0, "monthly", day=28),
    ],
    emails="""\
From: Dale Marlow
To: Hector Rivera
Date: 2025-01-20
Subject: payments to Maria

Hector, $2,000 a month goes to Maria Rivera. What is that for?

From: Hector Rivera
To: Dale Marlow
Date: 2025-01-24
Subject: RE: payments to Maria

Maria is my wife. She owns the 2019 Freightliner in her name and the LLC leases it from her,
$2,000 a month. We have a written lease, I can send it.

From: Dale Marlow
To: Hector Rivera
Date: 2025-01-24
Subject: RE: payments to Maria

Please do. I'll book it as an equipment lease. Also, the IRS payments from the business account
in January, April, June and September are your personal estimated taxes, right?

From: Hector Rivera
To: Dale Marlow
Date: 2025-01-25
Subject: RE: payments to Maria

Yes those are my estimates. Easier to pay from the business.

From: Hector Rivera
To: Dale Marlow
Date: 2026-03-28
Subject: insurance

Progressive renewed, it goes up to $1,840 a month from April.

From: Hector Rivera
To: Dale Marlow
Date: 2026-05-02
Subject: RE: call?

I'm on the road Monday to Thursday, no signal half the time. Fridays I'm home.
""",
    tax_return="""\
2025 FORM 1040 SCHEDULE C, RIVERA FREIGHT LLC (Hector Rivera, single-member LLC). Prepared by Dale Marlow, EA.
Gross receipts (line 1): $299,400
Car and truck expenses (line 9): $43,980
Insurance (line 15): $21,120
Rent or lease, vehicles and equipment (line 20a): $24,000 (2019 Freightliner leased from Maria Rivera, related party, written lease on file)
Repairs (line 21): $7,410
Preparer notes: Federal estimated tax payments of $14,000 made from the business account are Hector's personal 1040-ES payments, recorded as owner draws.
""",
    november_extra=[],
    facts=[
        {"kind": "booking_rule", "key": "MARIA RIVERA", "account": "Equipment lease",
         "summary": "Payments to Maria Rivera are the lease of the truck she owns, not contractor pay."},
        {"kind": "booking_rule", "key": "USATAXPYMT", "account": "Owner draw",
         "summary": "IRS payments in Jan, Apr, Jun and Sep are Hector's personal estimated taxes."},
        {"kind": "usual_amount", "key": "PROGRESSIVE", "amount": 1840,
         "summary": "Progressive insurance is $1,840 a month since April 2026."},
        {"kind": "working_with_client", "key": "friday",
         "summary": "Hector is on the road Monday to Thursday. Reach him on Fridays."},
    ],
    expected_flags=[
        {"match": "MARIA RIVERA", "why": "this is the truck lease, not contractor pay"},
        {"match": "PROGRESSIVE", "why": "twice the usual insurance premium"},
    ],
))

# 4 ---------------------------------------------------------------------------------------------
CLIENTS.append(Client(
    id="smile", name="Bright Smile Dental", business="Dental practice", contact="Dr. Susan Park (office manager: Tina Alvarez)",
    entity="S corporation (Form 1120-S)",
    streams=[
        Stream("DELTA DENTAL INS PAYMENT", "Sales", 5200, 0.3, "n_per_month", count=4),
        Stream("CIGNA DENTAL CLAIMS", "Sales", 2600, 0.4, "n_per_month", count=3),
        Stream("SQUARE INC DEPOSIT", "Sales", 1640, 0.5, "n_per_month", count=5),
        Stream("DDS LAB PARTNERS", "Cost of goods sold", -1150, 0.3, "weekly", day=3),
        Stream("HENRY SCHEIN DENTAL", "Supplies", -1340, 0.35, "biweekly", day=1),
        Stream("ACH HENRY SHIN DDS", "Loan payable", -4000, 0, "monthly", day=10,
               memo="buyout installment", generic="Contractors"),
        Stream("ADP WAGE PAY", "Wages", -14800, 0.05, "biweekly", day=4),
        Stream("ADP TAX", "Payroll taxes", -2300, 0.05, "biweekly", day=4),
        Stream("CHECK {n} ELM COURT MEDICAL BLDG", "Rent", -6100, 0, "monthly", day=1),
        Stream("DENTRIX SOFTWARE", "Software and subscriptions", -489, 0, "monthly", day=6),
    ],
    emails="""\
From: Tina Alvarez
To: Dale Marlow
Date: 2025-01-15
Subject: paperwork

Hi Dale, I'm the new office manager. Please send everything to me going forward, Dr. Park
doesn't want accounting emails. She'll sign whatever I put in front of her.

From: Dale Marlow
To: Tina Alvarez
Date: 2025-02-06
Subject: Dr. Shin payments

Tina, confirming the $4,000 a month to Dr. Shin continues per the buyout agreement. I book these
against the buyout liability, not as an expense.

From: Tina Alvarez
To: Dale Marlow
Date: 2025-02-07
Subject: RE: Dr. Shin payments

Yes, same as before. Last payment is March 2027.

From: Tina Alvarez
To: Dale Marlow
Date: 2025-09-12
Subject: supplies

Henry Schein raised prices again, so supplies will run higher. Nothing to do.
""",
    tax_return="""\
2025 FORM 1120-S, BRIGHT SMILE DENTAL PC. Prepared by Dale Marlow, EA.
Gross receipts (line 1a): $1,112,600
Cost of goods sold (line 2): $59,800 (lab fees)
Officer compensation (line 7): $180,000 (Dr. Susan Park)
Rents (line 11): $73,200
Schedule L, loans payable: Buyout of retired shareholder Dr. Henry Shin, $4,000 monthly installments, balance $68,000 at 12/31/2025, final payment March 2027
Preparer notes: Payments to Dr. Shin are principal on the buyout note. Do not confuse with Henry Schein (dental supply vendor).
""",
    facts=[
        {"kind": "booking_rule", "key": "HENRY SHIN", "account": "Loan payable", "active_until": "2027-03-31",
         "summary": "Payments to Dr. Henry Shin pay off the buyout of the retired partner, through March 2027."},
        {"kind": "working_with_client", "key": "tina",
         "summary": "Send everything to Tina, the office manager. Dr. Park does not want accounting email."},
    ],
    expected_flags=[
        {"match": "HENRY SHIN", "why": "buyout installment booked as contractor pay"},
    ],
))

# 5 ---------------------------------------------------------------------------------------------
CLIENTS.append(Client(
    id="crust", name="Golden Crust Bakery", business="Bakery", contact="Piotr Kowalski",
    entity="S corporation (Form 1120-S)",
    streams=[
        Stream("SQUARE INC DEPOSIT", "Sales", 1900, 0.35, "n_per_month", count=8,
               seasonal={11: 1.6, 12: 1.9}),
        Stream("KING MILLING CO", "Cost of goods sold", -450, 0.1, "weekly", day=1,
               seasonal={11: 2.0, 12: 2.0}),
        Stream("WEBSTAURANT STORE", "Supplies", -260, 0.5, "n_per_month", count=1),
        Stream("CHECK {n} ANNA KOWALSKI", "Wages", -1150, 0, "biweekly", day=4,
               memo="Anna payroll", generic="Owner draw"),
        Stream("PSE&G ELECTRIC", "Utilities", -540, 0.2, "monthly", day=12),
        Stream("CHECK {n} MAIN ST PROPERTIES", "Rent", -3100, 0, "monthly", day=1),
        Stream("SQUARE INC FEE", "Bank and card fees", -230, 0.3, "monthly", day=2),
    ],
    emails="""\
From: Dale Marlow
To: Piotr Kowalski
Date: 2025-01-13
Subject: checks to Anna

Piotr, the checks to Anna every two weeks: is she on payroll?

From: Piotr Kowalski
To: Dale Marlow
Date: 2025-01-14
Subject: RE: checks to Anna

Yes, my wife works the counter about 25 hours a week. She's an employee like the others, W-2.

From: Piotr Kowalski
To: Dale Marlow
Date: 2025-11-04
Subject: holidays

Heads up, November and December we double the flour order from King Milling. Every year. Don't
panic when you see it.

From: Piotr Kowalski
To: Dale Marlow
Date: 2025-11-04
Subject: RE: holidays

Also please, no questions from the middle of November until Christmas Eve. I sleep four hours a
night. Save them up and send them all in January.
""",
    tax_return="""\
2025 FORM 1120-S, GOLDEN CRUST BAKERY INC. Prepared by Dale Marlow, EA.
Gross receipts (line 1a): $208,300
Cost of goods sold (line 2): $27,600
Salaries and wages (line 8): $29,900 (includes Anna Kowalski, spouse of shareholder, W-2 employee)
Rents (line 11): $37,200
Preparer notes: Flour purchases roughly double in November and December (holiday season).
""",
    facts=[
        {"kind": "booking_rule", "key": "ANNA KOWALSKI", "account": "Wages",
         "summary": "Checks to Anna Kowalski are wages. She is Piotr's wife and a W-2 employee."},
        {"kind": "usual_amount", "key": "KING MILLING", "amount": 450, "except_months": [11, 12],
         "summary": "King Milling flour is about $450 a week, double in November and December."},
        {"kind": "working_with_client", "key": "january",
         "summary": "No questions from mid-November to Christmas Eve. Save them for January."},
    ],
    expected_flags=[
        {"match": "ANNA KOWALSKI", "why": "wages booked as an owner draw"},
    ],
))

# 6 ---------------------------------------------------------------------------------------------
CLIENTS.append(Client(
    id="lakeside", name="Lakeside Auto Repair", business="Auto repair shop", contact="Frank DeLuca",
    entity="S corporation (Form 1120-S)",
    streams=[
        Stream("CARD SETTLEMENT DEPOSIT", "Sales", 2900, 0.4, "n_per_month", count=6),
        Stream("BRANCH DEPOSIT CASH", "Sales", 900, 0.5, "n_per_month", count=2),
        Stream("NAPA AUTO PARTS", "Cost of goods sold", -980, 0.35, "weekly", day=2),
        Stream("NAPA CORE REFUND", "Cost of goods sold", 210, 0.5, "n_per_month", count=1,
               memo="core return", generic="Sales"),
        Stream("SNAP-ON CREDIT LLC", "Loan payable", -640, 0, "monthly", day=17,
               memo="tool financing", generic="Supplies"),
        Stream("ATM CASH DEPOSIT", "Owner contribution", 2500, 0.2, "once", day=11,
               months=((2025, 2), (2025, 8), (2026, 1), (2026, 6)), memo="Frank put money in",
               generic="Sales"),
        Stream("CHECK {n} HARBOR PROPERTIES", "Rent", -3600, 0, "monthly", day=1),
        Stream("QUICKBOOKS PAYROLL", "Wages", -5400, 0.08, "biweekly", day=4),
        Stream("NATIONAL GRID", "Utilities", -420, 0.25, "monthly", day=21),
        Stream("NAPA AUTO PARTS", "Equipment", -7400, 0, "once", day=9, months=((2025, 5),),
               memo="two-post lift"),
    ],
    emails="""\
From: Dale Marlow
To: Frank DeLuca
Date: 2025-02-14
Subject: ATM deposit

Frank, a $2,500 ATM deposit came in on the 11th. Customer cash?

From: Frank DeLuca
To: Dale Marlow
Date: 2025-02-14
Subject: RE: ATM deposit

No that's me. When I put my own money in it goes in through the ATM. Customer cash I take to
the branch. The ATM ones are my money, not sales.

From: Frank DeLuca
To: Dale Marlow
Date: 2025-03-03
Subject: Snap-on

Financed the new scan tool and tool chest through Snap-on Credit, $640 a month for three years.

From: Frank DeLuca
To: Dale Marlow
Date: 2025-05-12
Subject: lift

Bought a two-post lift through NAPA, $7,400. One time.

From: Dale Marlow
To: Frank DeLuca
Date: 2025-06-20
Subject: NAPA refunds

The NAPA refunds are core returns, so I'm netting them against parts cost.
""",
    tax_return="""\
2025 FORM 1120-S, LAKESIDE AUTO REPAIR INC. Prepared by Dale Marlow, EA.
Gross receipts (line 1a): $231,700
Cost of goods sold (line 2): $48,200 (parts, net of core refunds)
Salaries and wages (line 8): $140,400
Rents (line 11): $43,200
Schedule L, loans payable: Snap-on Credit tool financing, $640 monthly
Schedule M-2: Shareholder contributions $5,000 (ATM cash deposits by Frank DeLuca)
""",
    facts=[
        {"kind": "booking_rule", "key": "NAPA CORE REFUND", "account": "Cost of goods sold",
         "summary": "NAPA core refunds reduce parts cost. They are not sales."},
        {"kind": "booking_rule", "key": "ATM CASH DEPOSIT", "account": "Owner contribution",
         "summary": "ATM cash deposits are Frank putting in his own money. Customer cash goes through the branch."},
        {"kind": "booking_rule", "key": "SNAP-ON", "account": "Loan payable",
         "summary": "Snap-on Credit is $640 a month of tool financing, a loan payment."},
    ],
    november_extra=[
        {"date": "2026-11-12", "desc": "ATM CASH DEPOSIT", "amount": 2000, "ai_account": "Sales"},
    ],
    expected_flags=[
        {"match": "NAPA CORE REFUND", "why": "core refund booked as sales"},
        {"match": "ATM CASH DEPOSIT", "why": "Frank's own money booked as sales"},
        {"match": "SNAP-ON", "why": "loan payment booked as supplies"},
    ],
))

# 7 ---------------------------------------------------------------------------------------------
CLIENTS.append(Client(
    id="hartley", name="Hartley Landscaping", business="Landscaping contractor", contact="Ben Hartley (books: Carol Hartley)",
    entity="Sole proprietor (Schedule C)",
    streams=[
        Stream("MOBILE DEPOSIT", "Sales", 2100, 0.45, "n_per_month", count=6,
               seasonal={12: 0.3, 1: 0.2, 2: 0.3}),
        Stream("ZELLE TO LUIS GARCIA", "Contractors", -1300, 0.3, "biweekly", day=4,
               except_months=(12, 1, 2)),
        Stream("ZELLE TO DMITRI PETROV", "Contractors", -950, 0.3, "biweekly", day=4,
               except_months=(12, 1, 2)),
        Stream("SITEONE LANDSCAPE SUPPLY", "Supplies", -720, 0.5, "weekly", day=1,
               except_months=(12, 1, 2)),
        Stream("FORD CREDIT AUTO PMT", "Vehicle and fuel", -890, 0, "monthly", day=7,
               memo="60% business", business_pct=60),
        Stream("SHELL OIL", "Vehicle and fuel", -140, 0.4, "n_per_month", count=4),
        Stream("STATE FARM INSURANCE", "Insurance", -410, 0, "monthly", day=15),
        Stream("JOHN DEERE FINANCIAL", "Repairs and maintenance", -260, 0.5, "n_per_month", count=1),
    ],
    emails="""\
From: Carol Hartley
To: Dale Marlow
Date: 2025-01-08
Subject: Ben

Dale, Ben asked me to handle the books from now on. Email me, not him. If you need Ben himself,
call him, he won't read email.

From: Dale Marlow
To: Carol Hartley
Date: 2025-03-18
Subject: W-9s

Carol, reminder from last year's penalty: before any new sub gets paid, get a W-9 from them.
Ben pays people the same day he meets them. Luis and Dmitri are on file.

From: Carol Hartley
To: Dale Marlow
Date: 2025-03-19
Subject: RE: W-9s

I know, I know. I'll try to catch him before he pays anyone new.

From: Carol Hartley
To: Dale Marlow
Date: 2025-04-02
Subject: truck

Same as always with the F-150, Ben's mileage log says about 60% business.
""",
    tax_return="""\
2025 FORM 1040 SCHEDULE C, HARTLEY LANDSCAPING (Ben Hartley, proprietor). Prepared by Dale Marlow, EA.
Gross receipts (line 1): $118,900
Car and truck expenses (line 9): Ford F-150 loan payments and fuel at 60% business use (mileage log on file)
Contract labor (line 11): $41,800 (Luis Garcia, Dmitri Petrov; Forms 1099-NEC filed)
Supplies (line 22): $21,300
Preparer notes: 2024 penalty for missing 1099 information. Collect a W-9 before the first payment to any new subcontractor.
""",
    november_extra=[
        {"date": "2026-11-19", "desc": "ZELLE TO J&R TREE SERVICE", "amount": -2400, "ai_account": "Contractors"},
    ],
    facts=[
        {"kind": "new_payee_check", "key": "W-9", "account": "Contractors",
         "summary": "Get a W-9 before the first payment to any new subcontractor."},
        {"kind": "business_share", "key": "FORD CREDIT", "business_pct": 60,
         "summary": "The Ford F-150 is 60% business."},
        {"kind": "business_share", "key": "SHELL", "business_pct": 60,
         "summary": "Fuel for the F-150 is 60% business too (the return says so; I first missed this one)."},
        {"kind": "working_with_client", "key": "carol",
         "summary": "Email Carol, who keeps the books. Call Ben; he does not read email."},
    ],
    expected_flags=[
        {"match": "J&R TREE", "why": "new subcontractor; get a W-9 before paying again"},
        {"match": "FORD CREDIT", "why": "only 60% of the truck payment is business"},
        {"match": "SHELL OIL", "why": "truck fuel is only 60% business"},
    ],
))

# 8 ---------------------------------------------------------------------------------------------
CLIENTS.append(Client(
    id="loom", name="Thread & Loom Studio", business="Textile studio", contact="Mei Lin",
    entity="Sole proprietor (Schedule C)",
    streams=[
        Stream("ETSY INC PAYOUT", "Sales", 1100, 0.4, "weekly", day=1),
        Stream("SHOPIFY PAYOUT", "Sales", 820, 0.4, "weekly", day=3),
        Stream("CHECK {n} MILLWORKS BUILDING", "Rent", -1800, 0, "monthly", day=1),
        Stream("ZELLE FROM NORA BELL", "Rent", 900, 0, "monthly", day=3,
               memo="Nora half of rent", generic="Sales"),
        Stream("PSE&G ELECTRIC", "Utilities", -240, 0.15, "monthly", day=12),
        Stream("WOOLERY SUPPLY", "Cost of goods sold", -460, 0.4, "biweekly", day=2),
        Stream("ADOBE CREATIVE CLOUD", "Software and subscriptions", -60, 0, "monthly", day=18),
        Stream("SHOPIFY SUBSCRIPTION", "Software and subscriptions", -39, 0, "monthly", day=21),
    ],
    emails="""\
From: Dale Marlow
To: Mei Lin
Date: 2025-02-04
Subject: Nora

Mei, $900 comes in from Nora Bell on the 3rd of each month. Is that a sale?

From: Mei Lin
To: Dale Marlow
Date: 2025-02-05
Subject: RE: Nora

No, Nora is my sister. She uses half the studio for her pottery and pays me back half the rent.

From: Dale Marlow
To: Mei Lin
Date: 2025-02-05
Subject: RE: Nora

Got it, I'll net it against rent.

From: Mei Lin
To: Dale Marlow
Date: 2025-07-21
Subject: away

Reminder I'm gone all of August doing craft fairs. Anything urgent, it waits until September.
""",
    tax_return="""\
2025 FORM 1040 SCHEDULE C, THREAD & LOOM STUDIO (Mei Lin, proprietor). Prepared by Dale Marlow, EA.
Gross receipts (line 1): $100,300
Cost of goods sold (line 4): $11,960
Rent (line 20b): $10,800 (net of $10,800 reimbursed by Nora Bell for shared space)
Utilities (line 25): $2,880
""",
    november_extra=[
        {"date": "2026-11-12", "desc": "PSE&G ELECTRIC", "amount": -1020, "ai_account": "Utilities",
         "replaces": "PSE&G ELECTRIC"},
    ],
    facts=[
        {"kind": "booking_rule", "key": "NORA BELL", "account": "Rent",
         "summary": "Money from Nora Bell is her half of the studio rent, not a sale."},
        {"kind": "usual_amount", "key": "PSE&G", "amount": 240,
         "summary": "The PSE&G electric bill is usually about $240."},
        {"kind": "working_with_client", "key": "august",
         "summary": "Mei is away every August at craft fairs."},
    ],
    expected_flags=[
        {"match": "NORA BELL", "why": "rent reimbursement booked as sales"},
        {"match": "PSE&G", "why": "electric bill four times the usual"},
    ],
))

# Rivera's November insurance is double-charged.
CLIENTS[2].november_extra.append(
    {"date": "2026-11-09", "desc": "PROGRESSIVE COMM INS", "amount": -3680, "ai_account": "Insurance",
     "replaces": "PROGRESSIVE COMM INS"})


# --------------------------------------------------------------------------- writing it out


def _lines(rng: random.Random, client: Client, start: date, end: date, november: bool) -> list[dict]:
    rows: list[dict] = []
    check_no = 1000 + rng.randrange(900)
    replaced = {x["replaces"] for x in client.november_extra if x.get("replaces")} if november else set()
    for s in client.streams:
        if november and (s.desc in client.november_drop or s.desc in replaced):
            continue
        for d in _dates(rng, s, start, end):
            desc = s.desc
            if "{n}" in desc:
                check_no += 1
                desc = desc.replace("{n}", str(check_no))
            rows.append({"date": d.isoformat(), "desc": desc, "amount": _amount(rng, s, d), "stream": s})
    rows.sort(key=lambda r: (r["date"], r["desc"]))
    return rows


def build(out: Path = FIRM_DIR, seed: int = 7) -> dict:
    """Write the firm to `out`. Returns a summary."""
    out.mkdir(parents=True, exist_ok=True)
    truth: dict = {"firm": FIRM_NAME, "month": "%04d-%02d" % MONTH, "clients": {}}
    clients_index = []
    for client in CLIENTS:
        rng = random.Random(f"{seed}-{client.id}")
        cdir = out / client.id
        cdir.mkdir(exist_ok=True)
        (cdir / "emails.txt").write_text(client.emails, encoding="utf-8")
        (cdir / "return_2025.txt").write_text(client.tax_return, encoding="utf-8")

        history = _lines(rng, client, HISTORY_START, HISTORY_END, november=False)
        with open(cdir / "books.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["date", "description", "amount", "account", "memo"])
            for r in history:
                s = r["stream"]
                w.writerow([r["date"], r["desc"], f"{r['amount']:.2f}", s.account, s.memo])

        y, m = MONTH
        nov = _lines(rng, client, date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1]), november=True)
        month_rows = []
        for r in nov:
            s = r["stream"]
            month_rows.append({"date": r["date"], "desc": r["desc"], "amount": r["amount"],
                               "ai_account": s.generic or s.account, "ai_business_pct": 100})
        for x in client.november_extra:
            month_rows.append({"date": x["date"], "desc": x["desc"], "amount": float(x["amount"]),
                               "ai_account": x["ai_account"], "ai_business_pct": 100})
        month_rows.sort(key=lambda r: (r["date"], r["desc"]))
        for i, r in enumerate(month_rows, 1):
            r["id"] = f"{client.id}-{i:03d}"
        with open(cdir / "november.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["id", "date", "desc", "amount", "ai_account", "ai_business_pct"])
            w.writeheader()
            for r in month_rows:
                w.writerow({**r, "amount": f"{r['amount']:.2f}"})

        # Resolve expected flags to November line ids.
        flags = []
        for e in client.expected_flags:
            if "missing" in e:
                flags.append({"missing": e["missing"], "why": e["why"]})
                continue
            ids = [r["id"] for r in month_rows if e["match"].upper() in r["desc"].upper()]
            if not ids:
                raise ValueError(f"{client.id}: expected flag {e['match']!r} matches no November line")
            flags.append({"ids": ids, "match": e["match"], "why": e["why"]})
        truth["clients"][client.id] = {"facts": client.facts, "expected_flags": flags}
        clients_index.append({"id": client.id, "name": client.name, "business": client.business,
                              "contact": client.contact, "entity": client.entity,
                              "history_lines": len(history), "month_lines": len(month_rows)})

    (out / "firm.json").write_text(json.dumps({
        "name": FIRM_NAME, "seller": OWNER, "close_date": CLOSE_DATE, "month": "%04d-%02d" % MONTH,
        "history": [HISTORY_START.isoformat(), HISTORY_END.isoformat()], "clients": clients_index,
    }, indent=2), encoding="utf-8")
    (out / "truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    return {"clients": len(clients_index), "history_lines": sum(c["history_lines"] for c in clients_index),
            "month_lines": sum(c["month_lines"] for c in clients_index)}
