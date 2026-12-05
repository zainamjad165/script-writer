import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from feedback import FEEDBACK_COLUMNS, save_feedback
from prompt import Brief, load_examples, pick_examples
from review_examples import convert, main, merge_examples, read_rows

SHOT_REWRITE = """0-3s
VISUAL: Runner slams a shoe on a wet rock.
VOICEOVER: This rock ends most trail runs. Watch.
ON-SCREEN TEXT: WET ROCK TEST

3-30s
VISUAL: Slow motion close-up of the sole.
VOICEOVER: No slip, no wobble. The sole bites into slick rock and mud like it is dry pavement, and the whole shoe weighs 240 grams so your legs stay fresh on every climb. Tap the link in bio for 20% off.
ON-SCREEN TEXT: 240g - 20% OFF"""


def row(**kw):
    base = {c: "" for c in FEEDBACK_COLUMNS}
    base.update(time="2026-11-20T10:00:00", copy_type="Video script", format="Voiceover only",
                platform="Instagram Reels", product="Trail shoes", audience="Runners",
                qualities="Grips wet rock | Weighs 240 grams", offer="20% off", language="English",
                length="30 seconds", tone="Friendly", rating="4",
                script="A generated script that nobody rewrote at all here.",
                expert_rewrite="Would your shoes survive this stream? Mine grip wet rock and weigh only 240 grams. Get 20% off today.")
    base.update(kw)
    return base


def test_an_expert_rewrite_becomes_a_complete_example():
    result = convert([row(pain_points="Slipping | Heavy shoes", cta="Tap the link", shots="stream, rock",
                          extra="Navy", avoid="cheap", keywords="trail shoes")])
    assert len(result.examples) == 1
    ex = result.examples[0]
    assert ex["type"] == "script" and ex["format"] == "Voiceover only" and ex["language"] == "English"
    assert ex["script"].startswith("Would your shoes survive") and ex["source"] == "expert rewrite"
    assert ex["brief"] == {"product": "Trail shoes", "audience": "Runners",
                           "qualities": ["Grips wet rock", "Weighs 240 grams"], "offer": "20% off",
                           "pain_points": ["Slipping", "Heavy shoes"], "shots": "stream, rock",
                           "cta": "Tap the link", "extra": "Navy", "avoid": "cheap", "keywords": "trail shoes"}
    assert "2026-11-20" in ex["note"] and "rating 4" in ex["note"]


def test_rows_without_a_rewrite_are_skipped_unless_good_generated_copy_is_allowed():
    rows = [row(expert_rewrite="", rating="3"),
            row(expert_rewrite="", rating="5", script="A generated script rated five stars today.")]
    plain = convert(rows)
    assert plain.examples == [] and [r for _, r in plain.skipped] == ["no rewrite", "no rewrite"]
    allowed = convert(rows, include_high_rated=True)
    assert len(allowed.examples) == 1 and "rated 5" in allowed.examples[0]["source"]
    assert allowed.skipped == [(2, "no rewrite and rating 3 is below 4")]


def test_a_low_rated_generated_script_is_not_used_even_when_allowed():
    result = convert([row(expert_rewrite="", rating="2")], include_high_rated=True)
    assert result.examples == [] and "below 4" in result.skipped[0][1]


def test_tiny_duplicate_and_unknown_type_rows_are_handled():
    other = "Would a different bottle survive this stream? Mine grip wet rock and weigh only 240 grams. Get 20% off."
    rows = [row(expert_rewrite="Too short"), row(), row(), row(copy_type="Something old", expert_rewrite=other)]
    result = convert(rows)
    reasons = [r for _, r in result.skipped]
    assert "too short to learn from" in reasons and "duplicate" in reasons
    assert [e["type"] for e in result.examples] == ["script", "script"]        # unknown label -> script


def test_ads_and_product_descriptions_must_use_the_labelled_format():
    ad = row(copy_type="Ad copy", format="", platform="Facebook / Instagram ad", length="Short",
             expert_rewrite="Cold all day. Tap to order the steel bottle today and get free delivery.")
    flagged = convert([ad]).flagged
    assert flagged and any("HEADLINE" in p for p in flagged[0][1])
    good = row(copy_type="Ad copy", format="", platform="Facebook / Instagram ad", length="Short",
               expert_rewrite="HEADLINE: Cold all day\nPRIMARY TEXT: Warm water by lunch? Not with this bottle that keeps drinks cold for 24 hours. Tap to order.\nCALL TO ACTION: Order Now",
               qualities="Keeps cold 24 hours", offer="")
    assert not any("label" in p for _, ps in convert([good]).flagged for p in ps)
    product = row(copy_type="Product description", format="", platform="Own website", length="Short",
                  expert_rewrite="A steel bottle that keeps drinks cold for a full day, with a lid that never leaks.")
    assert any("TITLE" in p for _, ps in convert([product]).flagged for p in ps)


def test_shot_lists_get_the_shot_list_checks_and_keep_their_format():
    shot = row(format="Shot-by-shot (timestamps)", length="30 seconds", expert_rewrite=SHOT_REWRITE,
               qualities="Grips wet rock and mud | Weighs 240 grams", offer="20% off")
    result = convert([shot])
    assert result.examples[0]["format"] == "Shot-by-shot (timestamps)"
    broken = row(format="Shot-by-shot (timestamps)", expert_rewrite="Just a paragraph about shoes, nothing else at all.")
    assert any("timestamped shot list" in p for _, ps in convert([broken]).flagged for p in ps)


def test_strict_mode_drops_examples_the_checks_dislike_and_normal_mode_keeps_them_with_a_note():
    bad = row(expert_rewrite="Tired of warm water? " + "word " * 30)
    kept = convert([bad]).examples
    assert len(kept) == 1 and kept[0]["check_warnings"]
    strict = convert([bad], strict=True)
    assert strict.examples == [] and "failed the automatic checks" in strict.skipped[0][1]


def test_merging_adds_only_new_examples():
    old = [{"type": "script", "script": "same"}, {"type": "caption", "script": "other"}]
    new = [{"type": "script", "script": "same"}, {"type": "script", "script": "fresh"}]
    merged = merge_examples(old, new)
    assert [e["script"] for e in merged] == ["same", "other", "fresh"]


def make_csv(tmp_path, *rows):
    path = tmp_path / "feedback" / "feedback.csv"
    for r in rows:
        save_feedback(r, path)        # the app's own writer, so the real CSV format is what is read back
    return path


def test_the_real_review_csv_goes_through_the_whole_pipeline(tmp_path, capsys):
    csv_path = make_csv(tmp_path, row(), row(expert_rewrite="", script="No rewrite here, just generated."))
    out = tmp_path / "examples" / "from_reviews.json"
    assert main([str(csv_path), "--out", str(out)]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert len(written) == 1 and written[0]["script"].startswith("Would your shoes survive")
    printed = capsys.readouterr().out
    assert "1 example(s) made, 1 skipped" in printed and "Remove anything confidential" in printed
    # running again adds nothing new and loses nothing
    assert main([str(csv_path), "--out", str(out)]) == 0
    assert len(json.loads(out.read_text(encoding="utf-8"))) == 1
    assert "(0 new)" in capsys.readouterr().out


def test_the_generated_file_is_picked_up_by_the_app(tmp_path):
    csv_path = make_csv(tmp_path, row())
    out = tmp_path / "ex" / "from_reviews.json"
    main([str(csv_path), "--out", str(out)])
    examples = load_examples(out.parent)
    assert len(examples) == 1
    brief = Brief(product="x", audience="y", qualities=["z"], copy_type="script", format="Voiceover only")
    assert pick_examples(brief, examples)[0]["script"].startswith("Would your shoes survive")


def test_dry_run_writes_nothing_and_bad_input_is_reported(tmp_path, capsys):
    csv_path = make_csv(tmp_path, row())
    out = tmp_path / "from_reviews.json"
    assert main([str(csv_path), "--out", str(out), "--dry-run"]) == 0 and not out.exists()
    assert main([str(tmp_path / "missing.csv")]) == 1
    out.write_text("{not json", encoding="utf-8")
    assert main([str(csv_path), "--out", str(out)]) == 1 and out.read_text(encoding="utf-8") == "{not json"


def test_an_old_csv_without_the_new_columns_still_converts(tmp_path):
    old = tmp_path / "old.csv"
    old.write_text("time,copy_type,product,audience,qualities,offer,language,length,tone,script,rating,whats_weak,expert_rewrite\n"
                   "2026-11-01,Video script,Bottle,Students,Cold | Leak-proof,,English,15 seconds,Friendly,gen,3,,"
                   "Would your bottle survive a week in your bag? It keeps drinks cold and never leaks. Tap the link.\n",
                   encoding="utf-8-sig")
    result = convert(read_rows(old))
    assert len(result.examples) == 1 and result.examples[0]["brief"]["qualities"] == ["Cold", "Leak-proof"]
