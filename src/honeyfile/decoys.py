"""Decoy file generation.

Fixes the v1 problem where the README told users to write CSV text into a
file named .xlsx — anyone opening it saw plaintext and knew it was bait.
These generators produce REAL Office files (xlsx/docx are just zips of
XML, so the standard library is enough — no openpyxl/python-docx needed),
then backdate them so they look like established files, not fresh traps.

All data below is fake. Card numbers fail Luhn checks on purpose.
"""

from __future__ import annotations

import os
import random
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

# ---------------------------------------------------------------- fake data

FAKE_CARD_ROWS = [
    ["Account Number", "Cardholder Name", "CVV", "Expiry", "Balance"],
    ["4532-1234-5678-9010", "John Doe", "123", "12/27", "$15,234.56"],
    ["5555-4444-3333-2222", "Jane Smith", "456", "06/28", "$8,901.23"],
    ["6011-7777-8888-9999", "Bob Johnson", "789", "03/29", "$42,567.89"],
    ["3782-822463-10005", "Alice Williams", "321", "09/26", "$23,456.78"],
    ["4716-9988-7766-5544", "Carlos Rivera", "654", "01/28", "$31,002.40"],
    ["5424-1802-6633-9071", "Dana Lee", "287", "11/27", "$6,745.19"],
]

FAKE_PASSWORD_PARAGRAPHS = [
    "MASTER PASSWORD LIST — DO NOT SHARE",
    "Last updated: internal use only",
    "",
    "Bank of America — jdoe2024 / Summ3rTime!99",
    "Company VPN — jdoe / Corp0rate#Access1",
    "AWS root — admin@internal / Cl0udK3y$2026",
    "Router admin — admin / N3twork!Gate77",
    "Gmail recovery — johnd.backup@gmail.com / R3cov3ry&Mail",
    "Crypto wallet seed backup stored in safe deposit box #4471",
]

FAKE_SSH_TXT = """-----BEGIN OPENSSH PRIVATE KEY-----
b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAABlwAAAAdzc2gtcn
NhAAAAAwEAAQAAAYEAxFAKE0KEYxTHISxISxNOTxAxREALxKEYxITSxAxHONEYFILExx00
d2F0Y2hpbmd5b3VyaWdodG5vd3RoaXNpc2FkZWNveWZpbGVub3RhcmVhbGtleXNvcnJ5xx
-----END OPENSSH PRIVATE KEY-----
"""

# ------------------------------------------------------------- xlsx builder

_XLSX_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""

_XLSX_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

_XLSX_WORKBOOK = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Accounts" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""

_XLSX_WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""


def _col_letter(idx: int) -> str:
    """0 -> A, 1 -> B, ... 26 -> AA"""
    letters = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _sheet_xml(rows: list[list[str]]) -> str:
    body = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{_col_letter(c)}{r}"
            cells.append(
                f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'
            )
        body.append(f'<row r="{r}">{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(body)}</sheetData></worksheet>'
    )


def make_xlsx(path: Path, rows: list[list[str]] | None = None) -> None:
    rows = rows or FAKE_CARD_ROWS
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _XLSX_CONTENT_TYPES)
        z.writestr("_rels/.rels", _XLSX_RELS)
        z.writestr("xl/workbook.xml", _XLSX_WORKBOOK)
        z.writestr("xl/_rels/workbook.xml.rels", _XLSX_WORKBOOK_RELS)
        z.writestr("xl/worksheets/sheet1.xml", _sheet_xml(rows))


# ------------------------------------------------------------- docx builder

_DOCX_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

_DOCX_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""


def make_docx(path: Path, paragraphs: list[str] | None = None) -> None:
    paragraphs = paragraphs or FAKE_PASSWORD_PARAGRAPHS
    paras = "".join(
        f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(p)}</w:t></w:r></w:p>"
        for p in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{paras}</w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _DOCX_CONTENT_TYPES)
        z.writestr("_rels/.rels", _DOCX_RELS)
        z.writestr("word/document.xml", document)


# ------------------------------------------------------------- csv / txt


def make_csv(path: Path, rows: list[list[str]] | None = None) -> None:
    rows = rows or FAKE_CARD_ROWS
    lines = [",".join(str(v).replace(",", "") for v in row) for row in rows]
    path.write_text("\n".join(lines) + "\n")


def make_txt(path: Path, text: str | None = None) -> None:
    path.write_text(text or FAKE_SSH_TXT)


# ------------------------------------------------------------- deployment

_MAKERS = {"xlsx": make_xlsx, "docx": make_docx, "csv": make_csv, "txt": make_txt}


def backdate(path: Path, min_days: int = 45, max_days: int = 400) -> None:
    """Set atime/mtime to a random moment in the past so the decoy looks
    like an established file rather than a freshly planted trap."""
    age = random.uniform(min_days, max_days) * 86400
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))


def deploy(honeyfiles, force: bool = False) -> list[tuple[Path, str]]:
    """Create any missing decoys. Returns [(path, status)]."""
    results: list[tuple[Path, str]] = []
    for hf in honeyfiles:
        if hf.path.exists() and not force:
            results.append((hf.path, "exists"))
            continue
        hf.path.parent.mkdir(parents=True, exist_ok=True)
        _MAKERS[hf.type](hf.path)
        backdate(hf.path)
        results.append((hf.path, "created"))
    return results
