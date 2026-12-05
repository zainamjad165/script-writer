import csv
import sys
from math import comb
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from blind_test import (balanced_flags, binomial_tail_at_least, binomial_tail_at_most, main, prepare,
                        report, score, verdict)
import random

BRIEFS = [{"id": str(i), "brief": f"brief {i}", "tool_output": f"TOOL {i}", "chatgpt_output": f"GPT {i}"}
          for i in range(1, 11)]


def test_the_shuffle_is_balanced_and_repeatable():
    for n in (10, 7, 1):
        flags = balanced_flags(n, random.Random(3))
        assert abs(flags.count(True) - flags.count(False)) <= 1 and len(flags) == n
    a = prepare(BRIEFS, seed=5)
    b = prepare(BRIEFS, seed=5)
    assert a == b
    assert sum(k["A_is"] == "tool" for k in a[1]) == 5


def test_the_sheet_never_says_which_output_is_which_and_the_key_matches():
    sheet, key = prepare(BRIEFS, seed=1)
    for s, k in zip(sheet, key):
        assert set(s) == {"id", "brief", "A", "B", "preferred (A/B/tie)", "A rating (1-5)", "B rating (1-5)",
                          "A edit minutes", "B edit minutes", "comments"}      # nothing names the system
        tool_text, gpt_text = f"TOOL {s['id']}", f"GPT {s['id']}"
        assert (s["A"], s["B"]) == ((tool_text, gpt_text) if k["A_is"] == "tool" else (gpt_text, tool_text))
        assert {k["A_is"], k["B_is"]} == {"tool", "chatgpt"}


def test_prepare_needs_both_outputs_and_accepts_the_other_header_name():
    with pytest.raises(ValueError, match="Row 3"):
        prepare([BRIEFS[0], {"id": "2", "brief": "x", "tool_output": "t", "chatgpt_output": ""}])
    sheet, _ = prepare([{"id": "", "brief": "b", "tool_output": "t", "other_output": "o"}], seed=0)
    assert sheet[0]["id"] == "1" and {sheet[0]["A"], sheet[0]["B"]} == {"t", "o"}


def test_the_binomial_numbers_are_exact():
    assert binomial_tail_at_least(10, 9) == pytest.approx(11 / 1024)
    assert binomial_tail_at_least(10, 8) == pytest.approx(56 / 1024)
    assert binomial_tail_at_most(10, 1) == pytest.approx(11 / 1024)
    assert binomial_tail_at_least(10, 0) == 1 and sum(comb(10, i) for i in range(11)) == 1024


def judged(tool_wins, total, **extra):
    """A key where the tool is always A, and a judge who picks A `tool_wins` times and B otherwise."""
    key = [{"id": str(i), "A_is": "tool", "B_is": "chatgpt"} for i in range(total)]
    sheet = [{"id": str(i), "preferred (A/B/tie)": "A" if i < tool_wins else "B"} for i in range(total)]
    return sheet, key


def test_wins_ties_and_unjudged_rows_are_counted():
    sheet = [{"id": "1", "preferred (A/B/tie)": "a"}, {"id": "2", "preferred (A/B/tie)": " B "},
             {"id": "3", "preferred (A/B/tie)": "tie"}, {"id": "4", "preferred (A/B/tie)": ""},
             {"id": "9", "preferred (A/B/tie)": "A"}]
    key = [{"id": "1", "A_is": "tool", "B_is": "chatgpt"}, {"id": "2", "A_is": "tool", "B_is": "chatgpt"},
           {"id": "3", "A_is": "chatgpt", "B_is": "tool"}, {"id": "4", "A_is": "tool", "B_is": "chatgpt"}]
    result = score(sheet, key)
    assert (result["tool_wins"], result["chatgpt_wins"], result["ties"], result["unscored"]) == (1, 1, 1, 1)
    assert result["unknown_ids"] == ["9"] and result["decisive"] == 2 and result["win_rate"] == 0.5


def test_ratings_and_edit_minutes_are_credited_to_the_right_system():
    sheet = [{"id": "1", "preferred (A/B/tie)": "A", "A rating (1-5)": "5", "B rating (1-5)": "3",
              "A edit minutes": "2", "B edit minutes": "10"},
             {"id": "2", "preferred (A/B/tie)": "B", "A rating (1-5)": "2", "B rating (1-5)": "4",
              "A edit minutes": "8", "B edit minutes": "x"}]
    key = [{"id": "1", "A_is": "tool", "B_is": "chatgpt"}, {"id": "2", "A_is": "chatgpt", "B_is": "tool"}]
    result = score(sheet, key)
    assert result["mean_rating"] == {"tool": 4.5, "chatgpt": 2.5}          # tool: 5 and 4; chatgpt: 3 and 2
    assert result["mean_edit_minutes"] == {"tool": 2.0, "chatgpt": 9.0}    # tool: 2; chatgpt: 10 and 8


def test_the_verdict_is_honest_about_small_and_borderline_results():
    assert "Too few clear picks" in verdict(score(*judged(5, 5)))
    assert "tool wins clearly" in verdict(score(*judged(9, 10)))
    assert "No clear difference" in verdict(score(*judged(8, 10)))           # 8 of 10 is only p = 0.055
    assert "No clear difference" in verdict(score(*judged(6, 10)))
    assert "ChatGPT wins clearly" in verdict(score(*judged(1, 10)))
    assert "Too few clear picks" in verdict(score([], []))


def test_the_report_reads_in_plain_english():
    text = report(score(*judged(9, 10)))
    assert "Tool picked: 9" in text and "ChatGPT picked: 1" in text and "90%" in text


def test_the_whole_process_works_from_the_command_line(tmp_path, capsys):
    briefs = tmp_path / "briefs.csv"
    with briefs.open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.DictWriter(h, fieldnames=["id", "brief", "tool_output", "chatgpt_output"])
        w.writeheader()
        w.writerows(BRIEFS[:4])
    sheet, key = tmp_path / "sheet.csv", tmp_path / "key.csv"
    assert main(["prepare", str(briefs), "--seed", "1", "--sheet", str(sheet), "--key", str(key)]) == 0
    rows = list(csv.DictReader(sheet.open(encoding="utf-8-sig")))
    key_rows = {r["id"]: r for r in csv.DictReader(key.open(encoding="utf-8-sig"))}
    for r in rows:                                    # a judge who always prefers the tool
        r["preferred (A/B/tie)"] = "A" if key_rows[r["id"]]["A_is"] == "tool" else "B"
    with sheet.open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.DictWriter(h, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    capsys.readouterr()
    assert main(["score", str(sheet), str(key)]) == 0
    printed = capsys.readouterr().out
    assert "Tool picked: 4" in printed and "Too few clear picks" in printed
    assert main(["score", str(tmp_path / "nope.csv"), str(key)]) == 1


def test_the_shipped_template_works_as_an_input_file():
    template = Path(__file__).resolve().parent.parent / "docs" / "blind_test_template.csv"
    rows = list(csv.DictReader(template.open(encoding="utf-8-sig")))
    sheet, key = prepare(rows, seed=0)
    assert len(sheet) == 1 and key[0]["A_is"] in ("tool", "chatgpt")
