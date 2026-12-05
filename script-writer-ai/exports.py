"""Turn results into files people can send to a client: text, Markdown, Word and CSV."""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime

from prompt import Brief, get_copy_type, resolve_format

SEGMENT_HEAD_RE = re.compile(r"^\s*(\d+\s*[-\u2013\u2014]\s*\d+\s*s)\b\s*$", re.IGNORECASE)
FIELD_RE = re.compile(r"^\s*(VISUAL|VOICEOVER|ON-SCREEN TEXT)\s*:\s*(.*)$", re.IGNORECASE)
FIELD_KEYS = {"VISUAL": "visual", "VOICEOVER": "voiceover", "ON-SCREEN TEXT": "on_screen"}


def parse_shot_list(text: str) -> list:
    """[{'time', 'visual', 'voiceover', 'on_screen'}] for a timestamped shot list, else []."""
    segments, current, field = [], None, None
    for line in text.splitlines():
        head = SEGMENT_HEAD_RE.match(line)
        if head:
            current = {"time": re.sub(r"\s+", "", head.group(1)), "visual": "", "voiceover": "", "on_screen": ""}
            segments.append(current)
            field = None
            continue
        if current is None:
            continue
        m = FIELD_RE.match(line)
        if m:
            field = FIELD_KEYS[m.group(1).upper()]
            current[field] = m.group(2).strip()
        elif field and line.strip():
            current[field] = (current[field] + " " + line.strip()).strip()
    return segments


def summary_lines(brief: Brief) -> list:
    ct = get_copy_type(brief.copy_type)
    lines = [f"Type: {ct.label}"]
    fmt = resolve_format(ct, brief)
    if fmt:
        lines.append(f"Format: {fmt}")
    lines += [f"Product: {brief.product}", f"Audience: {brief.audience}", f"Tone: {brief.tone}",
              f"Language: {brief.language}", f"Length: {brief.length}", f"Platform: {brief.platform}"]
    if brief.offer.strip():
        lines.append(f"Offer: {brief.offer.strip()}")
    return lines


def _title(item: dict, n: int) -> str:
    return f"Version {n}" + (f" ({item['note']})" if item.get("note") else "")


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def to_text(items: list, brief: Brief) -> str:
    out = [f"Copywriter AI export, {datetime.now():%Y-%m-%d %H:%M}", ""]
    for n, item in enumerate(items, start=1):
        vb = item.get("brief", brief)
        out += [_title(item, n), "-" * 40, *summary_lines(vb), "", item["text"].strip(), "", ""]
    return "\n".join(out).rstrip() + "\n"


def to_markdown(items: list, brief: Brief) -> str:
    out = [f"# Copywriter AI export", f"*{datetime.now():%Y-%m-%d %H:%M}*", ""]
    for n, item in enumerate(items, start=1):
        vb = item.get("brief", brief)
        out += [f"## {_title(item, n)}", "", *[f"- {line}" for line in summary_lines(vb)], ""]
        segments = parse_shot_list(item["text"])
        if segments:
            out += ["| Time | Visual / camera | Voiceover | On-screen text |", "|---|---|---|---|"]
            out += [f"| {s['time']} | {_cell(s['visual'])} | {_cell(s['voiceover'])} | {_cell(s['on_screen'])} |"
                    for s in segments]
        else:
            out += [item["text"].strip()]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def to_docx(items: list, brief: Brief) -> bytes | None:
    """A Word file, or None if python-docx is not installed."""
    try:
        from docx import Document
    except ImportError:
        return None
    doc = Document()
    doc.add_heading("Copywriter AI export", 0)
    doc.add_paragraph(f"Created {datetime.now():%Y-%m-%d %H:%M}")
    for n, item in enumerate(items, start=1):
        vb = item.get("brief", brief)
        doc.add_heading(_title(item, n), level=1)
        doc.add_paragraph("\n".join(summary_lines(vb)))
        segments = parse_shot_list(item["text"])
        if segments:
            table = doc.add_table(rows=1, cols=4)
            table.style = "Table Grid"
            for cell, label in zip(table.rows[0].cells, ("Time", "Visual / camera", "Voiceover", "On-screen text")):
                cell.text = label
            for s in segments:
                row = table.add_row().cells
                row[0].text, row[1].text, row[2].text, row[3].text = s["time"], s["visual"], s["voiceover"], s["on_screen"]
        else:
            for paragraph in re.split(r"\n\s*\n", item["text"].strip()):
                doc.add_paragraph(paragraph)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


HISTORY_COLUMNS = ["time", "type", "format", "tone", "language", "length", "platform", "product",
                   "audience", "note", "text"]


def history_csv(history: list) -> bytes:
    """One row per version created in this visit."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=HISTORY_COLUMNS)
    writer.writeheader()
    for entry in history:
        b: Brief = entry["brief"]
        ct = get_copy_type(b.copy_type)
        writer.writerow({
            "time": entry["time"], "type": ct.label, "format": resolve_format(ct, b), "tone": b.tone,
            "language": b.language, "length": b.length, "platform": b.platform, "product": b.product,
            "audience": b.audience, "note": entry.get("note", ""), "text": entry["text"],
        })
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")      # BOM so Excel reads Urdu correctly
