"""Turn the reviews saved by the app into example files the AI can learn from.

Run it from the project folder:

    python review_examples.py path/to/feedback.csv

The CSV is the "Download all reviews" file from the app. Every review where the expert wrote her
own version ("How would you write it?") becomes an example, because her version is the gold
standard. Add --include-high-rated to also use generated copy she rated 4 or 5 and did not
rewrite. The examples go to examples/from_reviews.json, which the app reads automatically.

Read the report before you commit the file: the examples contain what people typed in the briefs.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from checks import run_checks
from prompt import COPY_TYPES, TONES, Brief, get_copy_type, resolve_format

LABEL_TO_KEY = {ct.label: key for key, ct in COPY_TYPES.items()}
DEFAULT_OUTPUT = Path(__file__).parent / "examples" / "from_reviews.json"
LABEL_RE = re.compile(r"^([A-Z][A-Z \-]*?)(?: \d+)?:", re.MULTILINE)


@dataclass
class Conversion:
    examples: list = field(default_factory=list)
    skipped: list = field(default_factory=list)     # (row number, reason)
    flagged: list = field(default_factory=list)     # (row number, [problems])


def _items(value: str) -> list:
    return [part.strip() for part in (value or "").split("|") if part.strip()]


def _rating(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _brief_from_row(row: dict, key: str) -> Brief:
    tone = row.get("tone") if row.get("tone") in TONES else TONES[0]
    return Brief(
        product=row.get("product", ""), audience=row.get("audience", ""),
        qualities=_items(row.get("qualities", "")), pain_points=_items(row.get("pain_points", "")),
        offer=row.get("offer", ""), language=row.get("language") or "English",
        length=row.get("length", ""), tone=tone, platform=row.get("platform", ""),
        avoid=row.get("avoid", ""), extra=row.get("extra", ""), keywords=row.get("keywords", ""),
        copy_type=key, format=row.get("format", ""), shots=row.get("shots", ""), cta=row.get("cta", ""),
    )


def _missing_labels(text: str, brief: Brief) -> list:
    """Ads and product descriptions must use the labelled format the app produces."""
    ct = get_copy_type(brief.copy_type)
    if ct.key not in ("ad", "product"):
        return []
    platform = brief.platform if brief.platform in ct.platforms else ct.platforms[0]
    wanted = {m.group(1).strip() for m in LABEL_RE.finditer(ct.format_for(platform, resolve_format(ct, brief)))}
    present = {m.group(1).strip() for m in LABEL_RE.finditer(text.upper())}
    return sorted(wanted - present)


def convert(rows: list, include_high_rated: bool = False, min_rating: int = 4,
            min_words: int = 5, strict: bool = False) -> Conversion:
    result = Conversion()
    seen = set()
    for number, row in enumerate(rows, start=2):                 # row 1 of the CSV is the header
        rewrite = (row.get("expert_rewrite") or "").strip()
        generated = (row.get("script") or "").strip()
        rating = _rating(row.get("rating"))
        if rewrite:
            text, source = rewrite, "expert rewrite"
        elif include_high_rated and rating >= min_rating and generated:
            text, source = generated, f"generated copy rated {rating}"
        elif include_high_rated and generated:
            result.skipped.append((number, f"no rewrite and rating {rating} is below {min_rating}"))
            continue
        else:
            result.skipped.append((number, "no rewrite"))
            continue
        if len(text.split()) < min_words:
            result.skipped.append((number, "too short to learn from"))
            continue
        key = LABEL_TO_KEY.get(row.get("copy_type", ""), "script")
        ct = get_copy_type(key)
        if (key, text) in seen:
            result.skipped.append((number, "duplicate"))
            continue
        brief = _brief_from_row(row, key)
        problems = run_checks(text, brief) + [f"missing the '{lbl}:' label" for lbl in _missing_labels(text, brief)]
        if problems:
            result.flagged.append((number, problems))
            if strict:
                result.skipped.append((number, "failed the automatic checks (--strict)"))
                continue
        seen.add((key, text))
        details = {"product": brief.product, "audience": brief.audience,
                   "qualities": brief.qualities_clean, "offer": brief.offer}
        for name, value in (("pain_points", brief.pain_points_clean), ("shots", brief.shots),
                            ("cta", brief.cta), ("extra", brief.extra), ("avoid", brief.avoid),
                            ("keywords", brief.keywords)):
            if value:
                details[name] = value
        example = {"type": key, "language": brief.language, "length": brief.length,
                   "platform": brief.platform, "tone": brief.tone, "source": source,
                   "note": f"From a review on {row.get('time', 'an unknown date')} (rating {rating or '?'})",
                   "brief": details, "script": text}
        if ct.formats:
            example["format"] = resolve_format(ct, brief)
        if problems:
            example["check_warnings"] = problems
        result.examples.append(example)
    return result


def merge_examples(existing: list, new: list) -> list:
    """Keep what is already in the file and add examples whose text is not there yet."""
    known = {(e.get("type", "script"), e.get("script")) for e in existing if isinstance(e, dict)}
    merged = list(existing)
    for example in new:
        if (example["type"], example["script"]) not in known:
            merged.append(example)
    return merged


def read_rows(path: Path) -> list:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def report(result: Conversion, total: int) -> str:
    lines = [f"Read {total} review(s): {len(result.examples)} example(s) made, {len(result.skipped)} skipped."]
    reasons = {}
    for _, reason in result.skipped:
        reasons[reason] = reasons.get(reason, 0) + 1
    lines += [f"  skipped {count}: {reason}" for reason, count in sorted(reasons.items())]
    if result.flagged:
        lines.append("Examples the automatic checks are unhappy about (read these before using them):")
        for number, problems in result.flagged:
            lines.append(f"  CSV row {number}:")
            lines += [f"    - {p}" for p in problems]
    lines.append("Before you commit the file: it contains what people typed in their briefs. "
                 "Remove anything confidential, and keep the repository private.")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Turn saved reviews into example files.")
    parser.add_argument("csv_file", type=Path, help="the 'Download all reviews' file from the app")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="where to write the examples")
    parser.add_argument("--include-high-rated", action="store_true",
                        help="also use generated copy rated 4 or 5 that was not rewritten")
    parser.add_argument("--min-rating", type=int, default=4)
    parser.add_argument("--min-words", type=int, default=5)
    parser.add_argument("--strict", action="store_true", help="skip examples that fail the automatic checks")
    parser.add_argument("--dry-run", action="store_true", help="show the report without writing anything")
    args = parser.parse_args(argv)

    if not args.csv_file.exists():
        print(f"Could not find {args.csv_file}", file=sys.stderr)
        return 1
    rows = read_rows(args.csv_file)
    result = convert(rows, args.include_high_rated, args.min_rating, args.min_words, args.strict)
    print(report(result, len(rows)))
    if args.dry_run or not result.examples:
        return 0
    existing = []
    if args.out.exists():
        try:
            loaded = json.loads(args.out.read_text(encoding="utf-8"))
            existing = loaded if isinstance(loaded, list) else []
        except ValueError:
            print(f"{args.out} could not be read, so it was left alone.", file=sys.stderr)
            return 1
    merged = merge_examples(existing, result.examples)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(merged)} example(s) to {args.out} ({len(merged) - len(existing)} new).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
