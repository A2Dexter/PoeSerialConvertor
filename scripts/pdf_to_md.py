#!/usr/bin/env python3
"""Convert PDF to Markdown using pdftotext (poppler-utils), one section per page."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path


def page_count(pdf: Path) -> int:
    out = subprocess.check_output(
        ["pdfinfo", str(pdf)], text=True, stderr=subprocess.STDOUT
    )
    m = re.search(r"^Pages:\s+(\d+)", out, re.MULTILINE)
    if not m:
        raise RuntimeError(f"Could not read page count from pdfinfo for {pdf}")
    return int(m.group(1))


def extract_page(pdf: Path, page: int) -> str:
    return subprocess.check_output(
        [
            "pdftotext",
            "-layout",
            "-f",
            str(page),
            "-l",
            str(page),
            str(pdf),
            "-",
        ],
        text=True,
        stderr=subprocess.STDOUT,
    )


def clean_page_text(text: str) -> str:
    lines = text.splitlines()
    cleaned: list[str] = []
    for line in lines:
        # Drop lone page-number/footer noise (very short lines that are only digits)
        stripped = line.rstrip()
        if re.fullmatch(r"\s*\d{1,3}\s*", stripped) and len(stripped.strip()) <= 3:
            continue
        cleaned.append(line.rstrip())
    # Trim trailing blank lines
    while cleaned and not cleaned[-1].strip():
        cleaned.pop()
    return "\n".join(cleaned)


def pdf_to_markdown(pdf: Path, out_md: Path, title: str | None = None) -> None:
    if title is None:
        title = pdf.stem.replace("+", " ")

    n = page_count(pdf)
    parts: list[str] = [
        f"# {title}",
        "",
        f"> **Source:** `{pdf.name}`  ",
        f"> **Pages:** {n}  ",
        f"> **Extracted with:** `pdftotext -layout` (text may differ slightly from the PDF layout).",
        "",
        "---",
        "",
    ]

    for page in range(1, n + 1):
        raw = extract_page(pdf, page)
        body = clean_page_text(raw)
        parts.append(f"## Page {page}")
        parts.append("")
        if body.strip():
            parts.append(body)
        else:
            parts.append("*(no extractable text on this page)*")
        parts.append("")
        parts.append("---")
        parts.append("")

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(parts), encoding="utf-8")
    print(f"Wrote {out_md} ({n} pages)")


def main() -> None:
    docs = Path(__file__).resolve().parents[1] / "docs"
    conversions = [
        (
            docs / "NE2+series+AT+Command+Set.pdf",
            docs / "NE2-series-AT-Command-Set.md",
            "NE2 Series AT Command Set for Serial Port Servers",
        ),
        (
            docs / "NE2+Series+Serial+Servers+User+Manual_EN+v1.0.pdf",
            docs / "NE2-Series-Serial-Servers-User-Manual-EN-v1.0.md",
            "NE2 Series Serial Server User Manual",
        ),
    ]
    for pdf, md, title in conversions:
        if not pdf.is_file():
            print(f"Missing: {pdf}", file=sys.stderr)
            sys.exit(1)
        pdf_to_markdown(pdf, md, title)


if __name__ == "__main__":
    main()