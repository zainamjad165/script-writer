"""A fair, blind comparison of this tool against plain ChatGPT (or any other writer).

1. Make a CSV with one row per real brief: id, brief, tool_output, chatgpt_output.
2. python blind_test.py prepare briefs.csv
      -> blind_sheet.csv  (give this to the judge; A and B are shuffled, nothing says which is which)
      -> blind_key.csv    (keep this secret until the judge has finished)
3. The judge fills in the "preferred" column (A, B or tie) and, if possible, ratings and edit minutes.
4. python blind_test.py score blind_sheet.csv blind_key.csv
"""
from __future__ import annotations

import argparse
import csv
import math
import random
import sys
from pathlib import Path

SHEET_COLUMNS = ["id", "brief", "A", "B", "preferred (A/B/tie)", "A rating (1-5)", "B rating (1-5)",
                 "A edit minutes", "B edit minutes", "comments"]
KEY_COLUMNS = ["id", "A_is", "B_is"]
OTHER_NAMES = ("chatgpt_output", "other_output")
MIN_DECISIVE = 8          # fewer clear picks than this say very little


def balanced_flags(count: int, rng: random.Random) -> list:
    """True = the tool is A. Half and half, so luck of the shuffle cannot favour a side."""
    flags = [True] * (count // 2) + [False] * (count // 2)
    if count % 2:
        flags.append(rng.choice([True, False]))
    rng.shuffle(flags)
    return flags


def prepare(rows: list, seed=None) -> tuple:
    """(sheet rows for the judge, answer key rows). Raises ValueError for unusable input."""
    rng = random.Random(seed)
    usable = []
    for number, row in enumerate(rows, start=2):
        other_col = next((c for c in OTHER_NAMES if c in row), None)
        tool, other = (row.get("tool_output") or "").strip(), (row.get(other_col or "") or "").strip()
        if not tool or not other:
            raise ValueError(f"Row {number}: both the tool's output and the other output are needed.")
        usable.append((str(row.get("id") or number - 1), (row.get("brief") or "").strip(), tool, other))
    sheet, key = [], []
    for (ident, brief, tool, other), tool_is_a in zip(usable, balanced_flags(len(usable), rng)):
        a, b = (tool, other) if tool_is_a else (other, tool)
        sheet.append({"id": ident, "brief": brief, "A": a, "B": b, "preferred (A/B/tie)": "",
                      "A rating (1-5)": "", "B rating (1-5)": "", "A edit minutes": "",
                      "B edit minutes": "", "comments": ""})
        key.append({"id": ident, "A_is": "tool" if tool_is_a else "chatgpt",
                    "B_is": "chatgpt" if tool_is_a else "tool"})
    return sheet, key


def binomial_tail_at_least(n: int, k: int) -> float:
    """Chance of k or more wins out of n if the two were equally good."""
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n


def binomial_tail_at_most(n: int, k: int) -> float:
    return sum(math.comb(n, i) for i in range(0, k + 1)) / 2 ** n


def _number(value):
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def _pick(value: str):
    cleaned = (value or "").strip().lower()
    return {"a": "A", "b": "B", "tie": "tie", "t": "tie", "=": "tie"}.get(cleaned)


def score(sheet_rows: list, key_rows: list) -> dict:
    key = {row["id"]: row for row in key_rows}
    wins = {"tool": 0, "chatgpt": 0}
    ties, unscored, unknown = 0, 0, []
    ratings = {"tool": [], "chatgpt": []}
    minutes = {"tool": [], "chatgpt": []}
    for row in sheet_rows:
        ident = row.get("id")
        if ident not in key:
            unknown.append(ident)
            continue
        for side, rating_col, minutes_col in (("A", "A rating (1-5)", "A edit minutes"),
                                              ("B", "B rating (1-5)", "B edit minutes")):
            system = key[ident][f"{side}_is"]
            rating, edit = _number(row.get(rating_col, "")), _number(row.get(minutes_col, ""))
            if rating is not None:
                ratings[system].append(rating)
            if edit is not None:
                minutes[system].append(edit)
        pick = _pick(row.get("preferred (A/B/tie)", ""))
        if pick is None:
            unscored += 1
        elif pick == "tie":
            ties += 1
        else:
            wins[key[ident][f"{pick}_is"]] += 1
    decisive = wins["tool"] + wins["chatgpt"]
    mean = lambda values: round(sum(values) / len(values), 2) if values else None
    return {
        "tool_wins": wins["tool"], "chatgpt_wins": wins["chatgpt"], "ties": ties, "unscored": unscored,
        "unknown_ids": unknown, "decisive": decisive,
        "win_rate": round(wins["tool"] / decisive, 3) if decisive else None,
        "p_tool_better": binomial_tail_at_least(decisive, wins["tool"]) if decisive else None,
        "p_chatgpt_better": binomial_tail_at_most(decisive, wins["tool"]) if decisive else None,
        "mean_rating": {s: mean(v) for s, v in ratings.items()},
        "mean_edit_minutes": {s: mean(v) for s, v in minutes.items()},
    }


def verdict(result: dict) -> str:
    decisive = result["decisive"]
    if decisive < MIN_DECISIVE:
        return (f"Too few clear picks ({decisive}). You need at least {MIN_DECISIVE} briefs where the "
                "judge chose A or B before any result means much. Run more briefs.")
    if result["p_tool_better"] <= 0.05:
        return "The tool wins clearly. A result this lopsided would be unlikely if the two were equal."
    if result["p_chatgpt_better"] <= 0.05:
        return "Plain ChatGPT wins clearly. Improve the rules and examples before building anything new."
    return ("No clear difference yet. That is not proof they are equal: with this many briefs only a "
            "large gap shows up. Test more briefs, or improve the tool and test again.")


def report(result: dict) -> str:
    lines = [
        f"Tool picked: {result['tool_wins']}   ChatGPT picked: {result['chatgpt_wins']}   "
        f"Ties: {result['ties']}   Not judged: {result['unscored']}",
    ]
    if result["win_rate"] is not None:
        lines.append(f"Tool win rate among clear picks: {result['win_rate']:.0%} "
                     f"({result['decisive']} clear picks)")
        lines.append(f"Chance of at least this good by luck alone if equal: {result['p_tool_better']:.3f}")
        lines.append(f"Chance of at most this good by luck alone if equal:  {result['p_chatgpt_better']:.3f}")
    for name, label in (("mean_rating", "Average rating (1-5)"), ("mean_edit_minutes", "Average minutes to edit")):
        values = result[name]
        if values["tool"] is not None or values["chatgpt"] is not None:
            lines.append(f"{label}: tool {values['tool']}   chatgpt {values['chatgpt']}")
    if result["unknown_ids"]:
        lines.append(f"These ids are not in the key and were ignored: {result['unknown_ids']}")
    lines += ["", verdict(result)]
    return "\n".join(lines)


def read_csv(path: Path) -> list:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, columns: list, rows: list) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Blind comparison of this tool against plain ChatGPT.")
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="shuffle the outputs into a sheet for the judge")
    prep.add_argument("briefs_csv", type=Path)
    prep.add_argument("--seed", type=int, default=None, help="repeat the same shuffle")
    prep.add_argument("--sheet", type=Path, default=Path("blind_sheet.csv"))
    prep.add_argument("--key", type=Path, default=Path("blind_key.csv"))
    scr = sub.add_parser("score", help="score the judge's filled-in sheet")
    scr.add_argument("sheet_csv", type=Path)
    scr.add_argument("key_csv", type=Path)
    args = parser.parse_args(argv)

    if args.command == "prepare":
        try:
            sheet, key = prepare(read_csv(args.briefs_csv), args.seed)
        except (OSError, ValueError) as error:
            print(error, file=sys.stderr)
            return 1
        write_csv(args.sheet, SHEET_COLUMNS, sheet)
        write_csv(args.key, KEY_COLUMNS, key)
        print(f"Wrote {args.sheet} (give this to the judge) and {args.key} (keep it secret until they finish).")
        return 0
    try:
        result = score(read_csv(args.sheet_csv), read_csv(args.key_csv))
    except OSError as error:
        print(error, file=sys.stderr)
        return 1
    print(report(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
