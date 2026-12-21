"""The handover packet: one PDF per client, the way a retiring owner would hand a client over.

    make_packet(cid)   writes a PDF from the invented firm's files: a cover page, the owner's
                       email with the client, the tax return he prepared, and the general ledger
                       his bookkeeper kept (Jan 2025 - Oct 2026).
    read_packet(pdf)   what plain code can get out of any PDF: the text of each page, the ledger
                       rows it can parse (date, description, amount, account, memo, page), and
                       which of the firm's clients the packet is about, if any.

The agent gets the PDF itself. read_packet exists so code can check the agent's work: every quote
it cites is looked up on the page it names, and every rule is tested on the ledger rows parsed
here.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from .chart import ACCOUNTS
from .reader import FIRM_DIR, firm, load_client

PACKET_DIR = Path(__file__).resolve().parent.parent / "packets"
ORANGE = (234, 88, 12)


def _latin(text: str) -> str:
    return (text.replace("\u2014", "-").replace("\u2013", "-").replace("\u2019", "'")
            .replace("\u201c", '"').replace("\u201d", '"').encode("latin-1", "replace").decode("latin-1"))


def make_packet(cid: str, firm_dir: Path = FIRM_DIR, out_dir: Path = PACKET_DIR) -> Path:
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    info = firm(firm_dir)
    client = load_client(cid, firm_dir)
    c = client["info"]

    class Packet(FPDF):
        def footer(self) -> None:
            self.set_y(-12)
            self.set_font("Helvetica", "", 7.5)
            self.set_text_color(140, 140, 140)
            self.cell(0, 6, _latin(f"{c['name']} - handover packet - page {self.page_no()} of {{nb}}"), align="C")

    pdf = Packet(format="letter")
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(True, margin=18)
    pdf.set_title(f"{c['name']} - handover packet")
    pdf.set_author(info["seller"])

    def heading(text: str, sub: str = "") -> None:
        pdf.set_font("Helvetica", "B", 15)
        pdf.set_text_color(*ORANGE)
        pdf.cell(0, 9, _latin(text), new_x="LMARGIN", new_y="NEXT")
        if sub:
            pdf.set_font("Helvetica", "", 9)
            pdf.set_text_color(110, 110, 110)
            pdf.multi_cell(0, 5, _latin(sub), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)
        pdf.set_text_color(25, 25, 25)

    # cover
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(*ORANGE)
    pdf.cell(0, 8, _latin(info["name"].upper()), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(18)
    pdf.set_font("Helvetica", "B", 28)
    pdf.set_text_color(25, 25, 25)
    pdf.cell(0, 14, "Client handover packet", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 16)
    pdf.cell(0, 10, _latin(c["name"]), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)
    pdf.set_font("Helvetica", "", 10.5)
    for label, value in (("Business", c["business"]), ("Entity", c["entity"]), ("Contact", c["contact"]),
                         ("Prepared by", f"{info['seller']}, EA"),
                         ("Reason", f"Sale of the practice, closing {info['close_date']}")):
        pdf.set_text_color(120, 120, 120)
        pdf.cell(32, 7, label)
        pdf.set_text_color(25, 25, 25)
        pdf.cell(0, 7, _latin(value), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(10)
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.cell(0, 7, "Contents", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10.5)
    for line in ("Part 1. Email with the client", "Part 2. 2025 tax return (summary and preparer notes)",
                 f"Part 3. General ledger, {info['history'][0]} to {info['history'][1]}"):
        pdf.cell(0, 6.5, line, new_x="LMARGIN", new_y="NEXT")

    # part 1: emails
    pdf.add_page()
    heading("Part 1. Email with the client")
    for raw in client["files"]["emails.txt"]:
        is_header = bool(re.match(r"^(From|To|Date|Subject):", raw))
        pdf.set_font("Helvetica", "B" if raw.startswith("Subject:") else "", 9.5 if not is_header else 8.5)
        pdf.set_text_color(110, 110, 110) if is_header and not raw.startswith("Subject:") else pdf.set_text_color(25, 25, 25)
        if raw.startswith("From:") and pdf.get_y() > 30:
            pdf.ln(2)
            pdf.set_draw_color(230, 230, 230)
            pdf.line(16, pdf.get_y(), 200, pdf.get_y())
            pdf.ln(2)
        if raw.strip():
            pdf.multi_cell(0, 4.8, _latin(raw), new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.ln(2.5)

    # part 2: tax return
    pdf.add_page()
    heading("Part 2. 2025 tax return", "Summary of the return as filed, with the preparer's notes.")
    pdf.set_font("Helvetica", "", 9.5)
    for raw in client["files"]["return_2025.txt"]:
        pdf.multi_cell(0, 5.2, _latin(raw), new_x="LMARGIN", new_y="NEXT")

    # part 3: ledger
    pdf.add_page()
    heading(f"Part 3. General ledger, {info['history'][0]} to {info['history'][1]}",
            "Every bank and card line, as booked by the bookkeeper. Amounts: positive is money in.")
    pdf.set_font("Helvetica", "", 7.2)
    head = FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=ORANGE)
    with pdf.table(col_widths=(19, 62, 20, 38, 45), text_align=("LEFT", "LEFT", "RIGHT", "LEFT", "LEFT"),
                   line_height=4.2, headings_style=head, borders_layout="HORIZONTAL_LINES",
                   cell_fill_color=(253, 244, 236), cell_fill_mode="ROWS") as table:
        table.row(("Date", "Description", "Amount", "Account", "Memo"))
        for h in client["history"]:
            table.row((h["date"], _latin(h["description"]), f"{h['amount']:,.2f}", h["account"], _latin(h.get("memo") or "")))

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{cid}-handover-packet.pdf"
    pdf.output(str(path))
    return path


# --------------------------------------------------------------------------- reading any PDF

_ACCT = "|".join(re.escape(a) for a in sorted(ACCOUNTS, key=len, reverse=True))
ROW_RE = re.compile(rf"^(\d{{4}}-\d{{2}}-\d{{2}})\s+(.+?)\s+(-?[\d,]+\.\d{{2}})\s+({_ACCT})\b\s*(.*)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\b")


def read_packet(data: bytes, firm_dir: Path = FIRM_DIR) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [(p.extract_text() or "") for p in reader.pages]
    rows: list[dict] = []
    for pno, text in enumerate(pages, 1):
        for line in text.splitlines():
            line = line.strip()
            m = ROW_RE.match(line)
            if m:
                rows.append({"date": m.group(1), "description": m.group(2).strip(),
                             "amount": float(m.group(3).replace(",", "")), "account": m.group(4),
                             "memo": m.group(5).strip(), "page": pno})
            elif rows and rows[-1]["page"] == pno and line and not DATE_RE.match(line) \
                    and rows[-1]["memo"] and not line.startswith("Date Description") and "handover packet" not in line:
                rows[-1]["memo"] += " " + line  # a memo that wrapped onto a second line
    cover = " ".join(pages[:2]).lower()
    client_id = next((c["id"] for c in firm(firm_dir)["clients"] if c["name"].lower() in cover), "")
    return {"pages": pages, "ledger": rows, "client_id": client_id}


__all__ = ["PACKET_DIR", "make_packet", "read_packet"]
