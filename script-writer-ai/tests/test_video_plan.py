import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prompt import Brief
from video_plan import (MAX_SEGMENTS, MAX_TOTAL_SECONDS, Segment, assign_sources, classify, final_durations,
                        plan_segments, product_tokens, stem, stock_query, target_seconds)

SHOT = """0-3s
VISUAL: Runner slams a shoe on a wet rock in a stream.
VOICEOVER: This rock ends most trail runs. Watch.
ON-SCREEN TEXT: WET ROCK TEST

3-10s
VISUAL: Close-up of the shoe sole gripping the rock.
VOICEOVER: No slip, no wobble.
ON-SCREEN TEXT: GRIP THAT HOLDS

10-20s
VISUAL: Runner powers up a steep hill at sunrise.
VOICEOVER: And it weighs only 240 grams.
ON-SCREEN TEXT: 240g

20-30s
VISUAL: Runner crosses the line, then a product shot with the launch badge.
VOICEOVER: Tap the link in bio for 20% off.
ON-SCREEN TEXT: 20% OFF"""


def brief(**kw):
    base = dict(product="Trail running shoes", audience="Runners", qualities=["Grips"], length="30 seconds",
                copy_type="script", format="Shot-by-shot (timestamps)")
    base.update(kw)
    return Brief(**base)


def test_the_reel_length_comes_from_the_brief_and_is_capped():
    assert target_seconds(brief(length="15 seconds")) == 15
    assert target_seconds(brief(length="60 seconds")) == 60
    assert target_seconds(brief(length="")) == 30
    assert target_seconds(brief(length="500 seconds")) == MAX_TOTAL_SECONDS


def test_a_shot_list_becomes_segments_with_times_and_words():
    segments = plan_segments(SHOT, brief())
    assert [(s.start, s.end) for s in segments] == [(0, 3), (3, 10), (10, 20), (20, 30)]
    assert segments[0].voiceover.startswith("This rock ends") and segments[0].on_screen == "WET ROCK TEST"
    assert segments[1].duration == 7


def test_segments_are_sorted_into_product_lifestyle_and_call_to_action():
    kinds = [s.kind for s in plan_segments(SHOT, brief())]
    # "shoe" in the 1st and 2nd visuals matches the product "shoes"; the hill scene is lifestyle (the runner is
    # not the running shoes); the last is the CTA
    assert kinds == ["product", "product", "lifestyle", "cta"]


def test_plurals_match_but_different_words_do_not():
    assert stem("shoes") == "shoe" and stem("bottles") == "bottle" and stem("glasses") == "glass"
    assert stem("batteries") == "battery" and stem("boss") == "boss" and stem("runner") == "runner"
    assert product_tokens("Trail running shoes") == {"trail", "running", "shoe"}


def test_short_common_words_in_the_product_name_do_not_make_everything_a_product_shot():
    seg = Segment(0, 3, "A man washes his car in the driveway")
    assert classify(seg, 0, 3, "Cordless handheld car vacuum") == "lifestyle"     # 'car' is too short and common
    seg = Segment(0, 3, "Close-up of the vacuum nozzle")
    assert classify(seg, 0, 3, "Cordless handheld car vacuum") == "product"
    assert classify(Segment(0, 3, "A product shot"), 0, 3, "Anything") == "product"


def test_plain_voiceover_is_split_into_sentences_spread_over_the_reel():
    text = "Would your desk survive a workday? Mine never did. It folds flat in ten seconds, so my tiny desk is a desk again. Tap the link."
    segments = plan_segments(text, brief(length="30 seconds", format="Voiceover only"))
    assert len(segments) == 4
    assert abs(sum(s.duration for s in segments) - 30) < 3             # the 1.5-second minimum can add a little
    assert all(s.duration >= 1.5 for s in segments)
    assert all(s.on_screen == s.voiceover and s.visual == "" for s in segments)
    assert segments[-1].kind == "cta"
    assert segments[2].duration > segments[1].duration                  # longer sentences get more time


def test_urdu_sentences_are_split_too():
    text = "کیا آپ تھک گئے ہیں؟ یہ بوتل ٹھنڈی رہتی ہے۔ آج ہی آرڈر کریں۔"
    assert len(plan_segments(text, brief(format="Voiceover only"))) == 3


def test_a_very_long_script_is_capped():
    text = " ".join(f"Sentence number {i} is here." for i in range(40))
    assert len(plan_segments(text, brief(format="Voiceover only"))) == MAX_SEGMENTS


def test_stock_search_words_come_from_the_camera_direction():
    assert stock_query("Close-up of a runner slamming a shoe on a wet rock", "") == "runner slamming shoe wet"
    assert stock_query("Slow motion shot of the camera", "steel bottle") == "steel bottle"
    assert stock_query("", "") == "lifestyle"
    assert stock_query("runner runner runner jumps", "") == "runner jumps"          # no repeats


def segs():
    return plan_segments(SHOT, brief())


def types(sources):
    return [s["type"] for s in sources]


def test_with_pictures_and_a_stock_key_products_use_pictures_and_scenes_use_stock():
    sources = assign_sources(segs(), "Trail running shoes", n_images=2, has_stock_key=True)
    assert types(sources) == ["image", "image", "stock_video", "image"]
    assert [s["image_index"] for s in sources if s["type"] == "image"] == [0, 1, 0]      # cycles
    assert "hill" in sources[2]["query"] or "runner" in sources[2]["query"]


def test_without_pictures_the_product_is_never_replaced_by_a_stock_photo_unless_asked():
    sources = assign_sources(segs(), "Trail running shoes", n_images=0, has_stock_key=True)
    assert types(sources) == ["card", "card", "stock_video", "card"]
    asked = assign_sources(segs(), "Trail running shoes", 0, True, allow_similar_photo=True)
    assert types(asked) == ["stock_photo", "stock_photo", "stock_video", "stock_photo"]
    assert asked[0]["query"] == "Trail running shoes"
    no_key = assign_sources(segs(), "Trail running shoes", 0, False, allow_similar_photo=True)
    assert set(types(no_key)) == {"card"}                                                  # needs the key too


def test_without_a_stock_key_scenes_use_the_customers_pictures_or_cards():
    assert types(assign_sources(segs(), "x", n_images=1, has_stock_key=False)) == ["image"] * 4
    assert set(types(assign_sources(segs(), "x", n_images=0, has_stock_key=False))) == {"card"}


def test_the_person_can_override_any_segment():
    overrides = {0: "Text card", 1: "Stock video", 2: "My product image", 3: "Auto"}
    sources = assign_sources(segs(), "Trail running shoes", 1, True, overrides=overrides)
    assert types(sources) == ["card", "stock_video", "image", "image"]
    # impossible choices degrade to a card instead of failing
    assert types(assign_sources(segs(), "x", 0, False, overrides={0: "My product image", 1: "Stock video"}))[:2] == ["card", "card"]


def test_segments_are_stretched_when_the_voice_is_longer_but_never_shortened():
    s = segs()
    durations = final_durations(s, audio_seconds=[5.0, 2.0, 12.0, 4.0])
    assert durations == [5.25, 7.0, 12.25, 10.0]
    assert final_durations(s) == [3.0, 7.0, 10.0, 10.0]


def test_the_total_is_capped_and_tiny_parts_keep_a_minimum():
    s = [Segment(0, 30, "", "x", "x") for _ in range(6)]                                  # 180 s planned
    durations = final_durations(s)
    assert abs(sum(durations) - MAX_TOTAL_SECONDS) < 0.2 and min(durations) >= 1.0
    assert final_durations([Segment(0, 0.2)]) == [1.0]
