import csv
import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from exports import history_csv, parse_shot_list, summary_lines, to_docx, to_markdown, to_text
from prompt import Brief

SHOT = """0-3s
VISUAL: Runner slams a shoe on a wet rock.
VOICEOVER: This rock ends most runs.
ON-SCREEN TEXT: WET ROCK TEST

3-10s
VISUAL: Slow motion close-up
of the sole gripping.
VOICEOVER: No slip, no wobble.
ON-SCREEN TEXT: GRIP | HOLDS"""

PLAIN = "Would your desk survive a workday?\n\nMine never did. Free shipping this week."


def shot_brief(**kw):
    base = dict(product="Trail shoes", audience="Runners", qualities=["Grips"], copy_type="script",
                format="Shot-by-shot (timestamps)", length="30 seconds", platform="Instagram Reels",
                tone="Funny", offer="20% off")
    base.update(kw)
    return Brief(**base)


def items():
    return [{"text": SHOT, "note": "Funny", "brief": shot_brief()},
            {"text": PLAIN, "note": "", "brief": shot_brief(format="Voiceover only", tone="Friendly")}]


def test_parse_shot_list_reads_every_field_and_joins_wrapped_lines():
    segments = parse_shot_list(SHOT)
    assert [s["time"] for s in segments] == ["0-3s", "3-10s"]
    assert segments[0] == {"time": "0-3s", "visual": "Runner slams a shoe on a wet rock.",
                           "voiceover": "This rock ends most runs.", "on_screen": "WET ROCK TEST"}
    assert segments[1]["visual"] == "Slow motion close-up of the sole gripping."


def test_parse_shot_list_returns_nothing_for_other_text():
    assert parse_shot_list(PLAIN) == []
    assert parse_shot_list("VISUAL: before any timestamp\n0-3s") != [] and \
        parse_shot_list("VISUAL: before any timestamp")  == []


def test_parse_shot_list_accepts_en_dash_timestamps():
    assert parse_shot_list("0\u20133s\nVISUAL: x\nVOICEOVER: y\nON-SCREEN TEXT: z")[0]["time"] == "0\u20133s"


def test_summary_lines_list_the_brief():
    lines = summary_lines(shot_brief())
    assert "Product: Trail shoes" in lines and "Tone: Funny" in lines and "Offer: 20% off" in lines
    assert "Format: Shot-by-shot (timestamps)" in lines


def test_text_export_has_every_version_with_its_details():
    text = to_text(items(), shot_brief())
    assert "Version 1 (Funny)" in text and "Version 2\n" in text
    assert "Product: Trail shoes" in text and SHOT in text and "Mine never did." in text
    assert text.endswith("\n")


def test_markdown_export_turns_shot_lists_into_a_table_and_escapes_pipes():
    md = to_markdown(items(), shot_brief())
    assert "| Time | Visual / camera | Voiceover | On-screen text |" in md
    assert "| 0-3s | Runner slams a shoe on a wet rock. | This rock ends most runs. | WET ROCK TEST |" in md
    assert "GRIP \\| HOLDS" in md
    assert "Mine never did. Free shipping this week." in md           # plain copy stays text


def test_word_export_has_headings_a_shot_table_and_paragraphs():
    from docx import Document
    data = to_docx(items(), shot_brief())
    doc = Document(io.BytesIO(data))
    headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert "Version 1 (Funny)" in headings and "Version 2" in headings
    assert len(doc.tables) == 1
    rows = [[c.text for c in row.cells] for row in doc.tables[0].rows]
    assert rows[0] == ["Time", "Visual / camera", "Voiceover", "On-screen text"]
    assert rows[1] == ["0-3s", "Runner slams a shoe on a wet rock.", "This rock ends most runs.", "WET ROCK TEST"]
    texts = [p.text for p in doc.paragraphs]
    assert "Would your desk survive a workday?" in texts and "Mine never did. Free shipping this week." in texts


def test_word_export_is_skipped_when_python_docx_is_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "docx", None)
    assert to_docx(items(), shot_brief()) is None


def test_history_csv_keeps_urdu_and_opens_in_excel():
    urdu = "\u06a9\u06cc\u0627 \u0622\u067e \u062a\u06be\u06a9 \u06af\u0626\u06d2 \u06c1\u06cc\u06ba\u061f"
    history = [{"time": "2026-11-22T10:00:00", "brief": shot_brief(language="Urdu"), "text": urdu, "note": "Funny"},
               {"time": "2026-11-22T10:05:00", "brief": shot_brief(), "text": SHOT, "note": ""}]
    data = history_csv(history)
    assert data.startswith(b"\xef\xbb\xbf")                           # BOM for Excel
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[0]["text"] == urdu and rows[0]["language"] == "Urdu"
    assert rows[1]["type"] == "Video script" and rows[1]["format"] == "Shot-by-shot (timestamps)"
    assert rows[1]["text"] == SHOT                                    # line breaks survive
