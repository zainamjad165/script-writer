import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from profiles import (MAX_PROFILES, apply_brief, apply_profile, brief_to_state, clean_name, clean_profile,
                      dump_profiles, parse_profiles, profile_from_state)
from prompt import TONES, Brief

FULL = {"audience": "Young men in Pakistan", "language": "Roman Urdu", "tones": ["Funny", "Emotional"],
        "offer": "Free delivery", "cta": "Order now", "avoid": "cheap", "extra": "Available in navy"}


def test_names_are_tidied_and_capped():
    assert clean_name("  Kurta   shop \n") == "Kurta shop"
    assert len(clean_name("x" * 100)) == 40 and clean_name(None) == ""


def test_a_profile_keeps_only_known_fields_with_safe_values():
    cleaned = clean_profile({**FULL, "product": "should not be kept", "audience": "  padded  "})
    assert set(cleaned) == {"audience", "offer", "cta", "avoid", "extra", "language", "tones"}
    assert cleaned["audience"] == "padded"


def test_bad_values_fall_back_to_safe_defaults():
    cleaned = clean_profile({"audience": 5, "language": "Klingon", "tones": ["Nonsense", "Funny"] * 5})
    assert cleaned["audience"] == "" and cleaned["language"] == "English"
    assert cleaned["tones"] == ["Funny"] * 4                           # filtered, then capped at 4
    assert clean_profile("not a dict")["tones"] == [TONES[0]] and clean_profile(None)["language"] == "English"
    assert clean_profile({"tones": []})["tones"] == [TONES[0]]


def test_a_profile_is_read_from_and_written_to_the_form_state():
    state = {**{k: v for k, v in FULL.items()}, "product": "ignored"}
    assert profile_from_state(state) == clean_profile(FULL)
    target = {"product": "Steel bottle"}
    apply_profile(target, FULL)
    assert target["audience"] == "Young men in Pakistan" and target["tones"] == ["Funny", "Emotional"]
    assert target["product"] == "Steel bottle"                         # product-level fields are untouched


def test_profiles_survive_a_round_trip_including_urdu():
    profiles = {"Kurta shop": clean_profile(FULL), "اردو": clean_profile({"audience": "کیا آپ؟"})}
    loaded, problems = parse_profiles(dump_profiles(profiles))
    assert problems == [] and loaded == profiles


def test_bad_files_give_a_message_and_never_an_exception():
    for data in (b"not json", b"[1, 2]", b'{"profiles": []}', b'{"version": 1}', b"\xff\xfe"):
        loaded, problems = parse_profiles(data)
        assert loaded == {} and len(problems) == 1


def test_invalid_entries_are_skipped_and_the_rest_are_loaded():
    data = b'{"profiles": {"Good": {"audience": "x"}, "": {"audience": "y"}, "Bad": 5}}'
    loaded, problems = parse_profiles(data)
    assert list(loaded) == ["Good"] and len(problems) == 2


def test_no_more_than_fifty_profiles_are_loaded():
    import json
    data = json.dumps({"profiles": {f"p{i}": {"audience": "x"} for i in range(MAX_PROFILES + 5)}})
    loaded, problems = parse_profiles(data)
    assert len(loaded) == MAX_PROFILES and any("first 50" in p for p in problems)


def a_brief(**kw):
    base = dict(product="Trail shoes", audience="Runners", qualities=["Grips wet rock", " ", "Light"],
                pain_points=["Slipping"], offer="20% off", cta="Tap the link", avoid="cheap", extra="Navy",
                language="English", length="30 seconds", tone="Funny", platform="TikTok",
                copy_type="script", format="Shot-by-shot (timestamps)", shots="stream, rock")
    base.update(kw)
    return Brief(**base)


def test_an_old_script_brief_can_refill_the_whole_form():
    state = brief_to_state(a_brief())
    assert state["copy_type_label"] == "Video script" and state["product"] == "Trail shoes"
    assert state["qualities"] == "Grips wet rock\nLight" and state["pain_points"] == "Slipping"
    assert state["tones"] == ["Funny"] and state["cta"] == "Tap the link"
    assert state["script_length"] == "30 seconds" and state["script_platform"] == "TikTok"
    assert state["script_format"] == "Shot-by-shot (timestamps)" and state["script_shots"] == "stream, rock"


def test_caption_and_product_briefs_use_their_own_keys():
    caption = brief_to_state(a_brief(copy_type="caption", format="", length="Short", platform="Instagram",
                                     toggles={"hashtags": False}))
    assert caption["caption_length"] == "Short" and caption["caption_hashtags"] is False
    assert caption["caption_emojis"] is True and "caption_format" not in caption
    product = brief_to_state(a_brief(copy_type="product", format="", length="Long", platform="Daraz",
                                     keywords="steel bottle"))
    assert product["product_keywords"] == "steel bottle" and product["product_bullets"] is False


def test_choices_that_no_longer_exist_are_left_out_instead_of_breaking_the_form():
    state = brief_to_state(a_brief(length="45 minutes", platform="Carrier pigeon", tone="Sarcastic",
                                   language="Klingon"))
    assert "script_length" not in state and "script_platform" not in state
    assert state["tones"] == [TONES[0]] and state["language"] == "English"


def test_apply_brief_writes_every_value():
    target = {}
    apply_brief(target, a_brief())
    assert target["product"] == "Trail shoes" and target["copy_type_label"] == "Video script"
