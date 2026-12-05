import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from streamlit.testing.v1 import AppTest

from llm import LLMError

APP = str(Path(__file__).resolve().parent.parent / "app.py")
SEP = "\n===VERSION===\n"

# 15-second voiceover texts for the standard test brief below
GOOD_SCRIPT = ("Why settle for warm water? This steel bottle keeps drinks cold for 24 hours and the lid "
               "never leaks, so your bag stays dry all day long. Get free delivery today. "
               "Tap the link and order now.")
GOOD2 = GOOD_SCRIPT.replace("Why settle for warm water?", "Warm water at lunch?")
BAD_SCRIPT = ("Why settle for warm water? This bottle keeps drinks cold for 99 hours and never leaks. "
              + "word " * 20 + "Tap the link and order now.")
BAD2 = BAD_SCRIPT.replace("99", "77")
SHORTER = "Warm water again? Cold for 24 hours, leak-proof, free delivery today. Order now."


def fresh():
    return AppTest.from_file(APP).run(timeout=30)


def best_of(monkeypatch, n=3):
    """A developer switch (a secret in production). Users never see it; the default is 1."""
    monkeypatch.setenv("VERSIONS_PER_REQUEST", str(n))


def fill(at):
    at.text_input(key="product").set_value("Steel bottle")
    at.text_input(key="audience").set_value("Students")
    at.text_area(key="qualities").set_value("Keeps cold for 24 hours\nLeak-proof")
    at.text_input(key="offer").set_value("Free delivery")


def generate(monkeypatch, outputs, tones=None, copy_type=None, length="15 seconds"):
    """Fill the standard brief, click the button, and answer the AI requests in order."""
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    with patch("llm.generate", side_effect=list(outputs)) as gen:
        at = fresh()
        if copy_type:
            at.selectbox(key="copy_type_label").select(copy_type).run(timeout=30)
        fill(at)
        if copy_type is None:
            at.selectbox(key="script_length").select(length)
        if tones is not None:
            at.multiselect(key="tones").set_value(tones)
        at.button(key="submit").click().run(timeout=30)
    assert not at.exception
    return at, gen


def codes(at):
    return [c.value for c in at.code]


def has_text(elements, needle):
    return any(needle in e.value for e in elements)


# ---------------------------------------------------------------------------
# Basics
# ---------------------------------------------------------------------------
def test_app_loads_clean():
    assert not fresh().exception


def test_empty_form_warns():
    at = fresh()
    at.button(key="submit").click().run(timeout=30)
    assert has_text(at.warning, "Please fill in")


def test_the_sidebar_has_no_settings_any_more():
    at = fresh()
    sidebar = at.sidebar
    assert not sidebar.selectbox and not sidebar.slider and not sidebar.radio and not sidebar.text_input
    assert not any("AI model" in str(w.label) for w in at.text_input)


def test_form_changes_with_type():
    at = fresh()
    at.selectbox(key="copy_type_label").select("Social media caption").run(timeout=30)
    assert {c.label for c in at.checkbox} == {"Add hashtags", "Use emojis"}
    at.selectbox(key="copy_type_label").select("Product description").run(timeout=30)
    assert {c.label for c in at.checkbox} == {"Add bullet highlights"}


def test_length_picker_shows_word_targets():
    assert "30 seconds (~70-85 words)" in fresh().selectbox(key="script_length").options


def test_every_type_loads_and_generates_and_shows_one_version(monkeypatch):
    for label in ("Video script", "Social media caption", "Ad copy", "Product description"):
        at, _ = generate(monkeypatch, ["First?" + SEP + "Second?"], copy_type=label)
        assert len(at.code) == 1, label


def test_google_ad_over_limit_shows_warning(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    with patch("llm.generate", return_value="HEADLINE 1: " + "x" * 40):
        at = fresh()
        at.selectbox(key="copy_type_label").select("Ad copy").run(timeout=30)
        at.selectbox(key="ad_platform").select("Google search ad")   # no rerun: form values apply on submit
        fill(at)
        at.button(key="submit").click().run(timeout=30)
    assert has_text(at.warning, "40 characters")


# ---------------------------------------------------------------------------
# Fixed settings: 3 versions, creativity 0.8, the model chosen automatically
# ---------------------------------------------------------------------------
def test_the_ai_is_asked_for_one_version_at_creativity_0_8(monkeypatch):
    _, gen = generate(monkeypatch, [GOOD_SCRIPT])
    system, user = gen.call_args.args[0], gen.call_args.args[1]
    assert "exactly 1 version" in system and "Version 3:" not in system and "===VERSION===" not in system
    assert gen.call_args.kwargs["temperature"] == 0.8
    assert gen.call_args.kwargs["model"] == "gemini-flash-lite-latest"
    assert gen.call_args.kwargs["fallback_models"] == ["gemini-flash-latest"]


def test_extra_versions_from_the_ai_are_dropped(monkeypatch):
    at, gen = generate(monkeypatch, [BAD_SCRIPT + SEP + GOOD_SCRIPT + SEP + BAD2])
    assert codes(at) == [BAD_SCRIPT]                   # only the first one was asked for, so only it is kept
    assert not any(b.key == "alt_0" for b in at.button)
    assert not has_text(at.markdown, "Best of")
    assert not has_text(at.caption, "wrote 3 versions")


def test_the_developer_switch_for_more_versions_is_clamped(monkeypatch):
    for value, expected in (("3", "exactly 3 version(s)"), ("2", "exactly 2 version(s)"),
                            ("9", "exactly 3 version(s)"), ("0", "exactly 1 version"),
                            ("banana", "exactly 1 version")):
        best_of(monkeypatch, value)
        _, gen = generate(monkeypatch, [GOOD_SCRIPT])
        assert expected in gen.call_args.args[0], value


def test_consecutive_generations_rotate_through_the_angles(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    with patch("llm.generate", side_effect=[GOOD_SCRIPT, GOOD2, GOOD_SCRIPT, GOOD2]) as gen:
        at = fresh()
        fill(at)
        at.selectbox(key="script_length").select("15 seconds")
        for _ in range(4):
            at.button(key="submit").click().run(timeout=30)
    angles = [c.args[0].split("Use this angle and structure: ")[1][:40] for c in gen.call_args_list]
    assert len(set(angles[:3])) == 3 and angles[3] == angles[0]      # three different styles, then it wraps


def test_two_tones_in_one_click_also_get_different_angles(monkeypatch):
    _, gen = generate(monkeypatch, [GOOD_SCRIPT, GOOD2], tones=["Friendly", "Funny"])
    first, second = [c.args[0].split("Use this angle and structure: ")[1][:40] for c in gen.call_args_list]
    assert first != second


def test_a_missing_model_is_replaced_automatically_and_remembered(monkeypatch):
    import llm
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    asked = []

    def fake_one(system, user, api_key, model, temperature, timeout, http):
        asked.append(model)
        if model == "gemini-flash-lite-latest":
            raise LLMError("gone", model_missing=True)
        return GOOD_SCRIPT

    monkeypatch.setattr(llm, "_generate_one", fake_one)
    for _ in range(2):
        at = fresh()
        fill(at)
        at.selectbox(key="script_length").select("15 seconds")
        at.button(key="submit").click().run(timeout=30)
        assert not at.exception and codes(at) == [GOOD_SCRIPT]
    # first click tried the missing model then the backup; the second click went straight to the backup
    assert asked == ["gemini-flash-lite-latest", "gemini-flash-latest", "gemini-flash-latest"]


# ---------------------------------------------------------------------------
# Best of three
# ---------------------------------------------------------------------------
def test_only_the_best_of_the_three_versions_is_shown(monkeypatch):
    best_of(monkeypatch)
    at, gen = generate(monkeypatch, [BAD_SCRIPT + SEP + GOOD_SCRIPT + SEP + BAD2])
    assert gen.call_count == 1                         # one request wrote all three
    assert codes(at) == [GOOD_SCRIPT]
    assert has_text(at.markdown, "Best of 3")
    assert has_text(at.caption, "Passed all automatic checks")
    assert at.button(key="alt_0").label == "Show another option (2 left)"


def test_show_another_option_reveals_the_next_best_for_free(monkeypatch):
    best_of(monkeypatch)
    at, gen = generate(monkeypatch, [BAD_SCRIPT + SEP + GOOD_SCRIPT + SEP + GOOD2])
    assert codes(at) == [GOOD_SCRIPT]                   # GOOD2 ties it, so the AI's order decides
    at.button(key="alt_0").click().run(timeout=30)
    assert codes(at) == [GOOD_SCRIPT, GOOD2]
    assert at.button(key="alt_0").label == "Show another option (1 left)"
    at.button(key="alt_0").click().run(timeout=30)
    assert codes(at) == [GOOD_SCRIPT, GOOD2, BAD_SCRIPT]
    assert not any(b.key == "alt_0" for b in at.button)  # nothing left to reveal
    assert gen.call_count == 1                          # revealing never costs an AI request
    assert has_text(at.markdown, "Another option from version 1")


def test_a_single_version_has_no_other_options_button(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    assert not any(b.key == "alt_0" for b in at.button)
    assert not has_text(at.markdown, "Best of")


def test_checks_are_shown_for_the_version_that_is_displayed(monkeypatch):
    at, _ = generate(monkeypatch, [BAD_SCRIPT])
    assert has_text(at.warning, "99") and has_text(at.warning, "offer")
    assert at.button(key="fix_0")


# ---------------------------------------------------------------------------
# One or several tones
# ---------------------------------------------------------------------------
def test_two_tones_give_one_best_version_each_with_one_request_each(monkeypatch):
    at, gen = generate(monkeypatch, [GOOD_SCRIPT, GOOD2], tones=["Friendly", "Funny"])
    assert gen.call_count == 2
    assert codes(at) == [GOOD_SCRIPT, GOOD2]
    assert has_text(at.markdown, "·  Friendly") and has_text(at.markdown, "·  Funny")
    assert not has_text(at.markdown, "Best of")
    users = [c.args[1] for c in gen.call_args_list]
    assert "Tone: Friendly" in users[0] and "Tone: Funny" in users[1] and "genuinely funny" in users[1]
    assert has_text(at.sidebar.caption, "AI requests this session: 2")


def test_each_tone_keeps_its_own_brief_when_refined(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT, GOOD2], tones=["Friendly", "Funny"])
    with patch("llm.generate", return_value=SHORTER) as refine_gen:
        at.selectbox(key="ra_1").select("Make it shorter")
        at.button(key="refine_1").click().run(timeout=30)
    assert "Tone: Funny" in refine_gen.call_args.args[1]
    assert has_text(at.markdown, "Refined from version 2")


def test_picking_no_tone_asks_for_one(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    with patch("llm.generate", side_effect=[]) as gen:
        at = fresh()
        fill(at)
        at.multiselect(key="tones").set_value([])
        at.button(key="submit").click().run(timeout=30)
    assert has_text(at.warning, "tone") and gen.call_count == 0 and not at.code


def test_the_tone_picker_defaults_to_one_tone_and_allows_up_to_four():
    at = fresh()
    picker = at.multiselect(key="tones")
    assert picker.value == ["Friendly"]
    assert "up to 4" in picker.proto.help


def test_a_failure_on_a_later_tone_keeps_the_tones_that_worked(monkeypatch):
    at, gen = generate(monkeypatch, [GOOD_SCRIPT, LLMError("Free limit reached for now")],
                       tones=["Friendly", "Funny"])
    assert codes(at) == [GOOD_SCRIPT]
    assert has_text(at.warning, "Couldn't write every tone") and has_text(at.warning, "Funny: Free limit")


def test_if_every_request_fails_the_error_is_shown_and_nothing_else(monkeypatch):
    at, _ = generate(monkeypatch, [LLMError("Free limit reached for now")])
    assert has_text(at.error, "Free limit reached") and not at.code


# ---------------------------------------------------------------------------
# Free fixes, manual fix, refine
# ---------------------------------------------------------------------------
def test_free_fixes_cost_no_request(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    with patch("llm.generate", side_effect=["Cool steel bottle with free delivery 😎 #cold — wow"]) as gen:
        at = fresh()
        at.selectbox(key="copy_type_label").select("Social media caption").run(timeout=30)
        at.checkbox(key="caption_emojis").uncheck()
        at.checkbox(key="caption_hashtags").uncheck()
        at.selectbox(key="caption_length").select("Short")
        fill(at)
        at.button(key="submit").click().run(timeout=30)
    assert not at.exception and gen.call_count == 1
    assert codes(at) == ["Cool steel bottle with free delivery, wow"]


def test_manual_fix_button_adds_a_fixed_version(monkeypatch):
    at, _ = generate(monkeypatch, [BAD_SCRIPT])
    with patch("llm.generate", return_value=GOOD_SCRIPT):
        at.button(key="fix_0").click().run(timeout=30)
    assert not at.exception
    assert codes(at) == [BAD_SCRIPT, GOOD_SCRIPT]
    assert has_text(at.markdown, "Fixed from version 1")


def test_manual_fix_error_is_shown(monkeypatch):
    at, _ = generate(monkeypatch, [BAD_SCRIPT])
    with patch("llm.generate", side_effect=LLMError("Free limit reached for now")):
        at.button(key="fix_0").click().run(timeout=30)
    assert has_text(at.error, "Free limit reached") and len(at.code) == 1


def test_refine_adds_a_new_version_and_keeps_the_old_one(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    with patch("llm.generate", return_value="Cold water all day?"):
        at.selectbox(key="ra_0").select("Make it shorter")
        at.button(key="refine_0").click().run(timeout=30)
    assert not at.exception
    assert codes(at) == [GOOD_SCRIPT, "Cold water all day?"]
    assert has_text(at.markdown, "Refined from version 1 (Make it shorter)")


def test_shorter_refine_is_not_pushed_back_to_the_length_target(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    with patch("llm.generate", return_value=SHORTER) as refine_gen:
        at.selectbox(key="ra_0").select("Make it shorter")
        at.button(key="refine_0").click().run(timeout=30)
    assert refine_gen.call_count == 1
    assert codes(at) == [GOOD_SCRIPT, SHORTER]
    assert not has_text(at.warning, "target is")


def test_a_refined_version_that_breaks_a_check_is_left_for_the_fix_button(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    broken = SHORTER.replace("24 hours", "99 hours")
    with patch("llm.generate", side_effect=[broken]) as refine_gen:
        at.selectbox(key="ra_0").select("Make it shorter")
        at.button(key="refine_0").click().run(timeout=30)
    assert refine_gen.call_count == 1                  # no automatic fixing any more
    assert codes(at) == [GOOD_SCRIPT, broken] and has_text(at.warning, "99")
    assert at.button(key="fix_1")


def test_refine_custom_needs_text(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    at.selectbox(key="ra_0").select("Custom change").run(timeout=30)
    at.button(key="refine_0").click().run(timeout=30)
    assert has_text(at.warning, "describe the change") and len(at.code) == 1


def test_refine_error_is_shown_and_nothing_added(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    with patch("llm.generate", side_effect=LLMError("Free limit reached for now")):
        at.button(key="refine_0").click().run(timeout=30)
    assert has_text(at.error, "Free limit reached") and len(at.code) == 1


def test_include_all_qualities_refine_action_sends_its_instruction(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    with patch("llm.generate", return_value=GOOD_SCRIPT) as refine_gen:
        at.selectbox(key="ra_0").select("Include all key qualities")
        at.button(key="refine_0").click().run(timeout=30)
    assert not at.exception and "EVERY key quality" in refine_gen.call_args.args[1]


def test_request_counter_counts_requests_not_versions(monkeypatch):
    at, _ = generate(monkeypatch, [BAD_SCRIPT + SEP + GOOD_SCRIPT + SEP + BAD2])
    assert has_text(at.sidebar.caption, "AI requests this session: 1")


def test_script_form_has_format_shots_cta_and_pain_points_but_other_types_do_not_have_format():
    at = fresh()
    assert at.selectbox(key="script_format").options == ["Voiceover only", "Shot-by-shot (timestamps)"]
    assert at.text_area(key="script_shots") and at.text_input(key="cta") and at.text_area(key="pain_points")
    at.selectbox(key="copy_type_label").select("Product description").run(timeout=30)
    assert all(sb.key != "product_format" for sb in at.selectbox)
    assert not any(t.key == "cta" for t in at.text_input)      # no call-to-action box for products


SHOT_LIST = """0-3s
VISUAL: Runner shakes the bottle over a gym bag.
VOICEOVER: If your bottle can't survive this, bin it.
ON-SCREEN TEXT: TEST YOUR BOTTLE

3-12s
VISUAL: Ice cubes clink in the bottle after a hot day.
VOICEOVER: Still ice cold after twenty-four hours, and it never leaks into your bag, even upside down.
ON-SCREEN TEXT: 24 HOURS COLD

12-21s
VISUAL: One thumb flips the cap open mid-set.
VOICEOVER: Keep your rest short and your hands free, because the cap opens with one thumb and stays out of your face.
ON-SCREEN TEXT: ONE-HAND CAP

21-30s
VISUAL: Athlete walks out with the bottle, product shot.
VOICEOVER: Grab yours while the launch batch lasts. Free delivery is on, so tap the link in bio.
ON-SCREEN TEXT: FREE DELIVERY"""


def test_shot_by_shot_request_reaches_the_ai_and_shows_spoken_words(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    with patch("llm.generate", return_value=SHOT_LIST) as gen:
        at = fresh()
        at.selectbox(key="script_format").select("Shot-by-shot (timestamps)")
        at.text_input(key="product").set_value("Steel bottle")
        at.text_input(key="audience").set_value("Athletes")
        at.text_area(key="qualities").set_value("Keeps cold for 24 hours\nNever leaks in a bag")
        at.text_input(key="offer").set_value("Free delivery")
        at.text_area(key="pain_points").set_value("Warm water mid-workout\nLeaky bags")
        at.text_area(key="script_shots").set_value("gym floor, ice cubes")
        at.text_input(key="cta").set_value("Tap the link in bio")
        at.button(key="submit").click().run(timeout=30)
    assert not at.exception
    system, user = gen.call_args_list[0].args[0], gen.call_args_list[0].args[1]
    assert "VISUAL:" in system and "Format: Shot-by-shot (timestamps)" in user
    assert "Warm water mid-workout" in user and "gym floor, ice cubes" in user
    assert "Tap the link in bio" in user
    assert has_text(at.markdown, "spoken words")
    assert codes(at) == [SHOT_LIST]


# ---------------------------------------------------------------------------
# One example product in every hint
# ---------------------------------------------------------------------------
FOREIGN_PRODUCT_WORDS = ["bottle", "gym", "water", "earbuds", "headset", "candle", "laptop", "achar", "fan "]


def hints(at):
    return [w.placeholder for w in list(at.text_input) + list(at.text_area) if w.placeholder]


def test_every_hint_in_every_copy_type_describes_the_same_example_product():
    for label in ("Video script", "Social media caption", "Ad copy", "Product description"):
        at = fresh()
        at.selectbox(key="copy_type_label").select(label).run(timeout=30)
        found = hints(at)
        assert len(found) >= 7, (label, found)
        for hint in found:
            assert not any(word in hint.lower() for word in FOREIGN_PRODUCT_WORDS), (label, hint)
        assert any("kurta" in h.lower() for h in found), label


def test_script_form_hints_cover_every_script_only_box_too():
    at = fresh()
    keyed = {w.key: w.placeholder for w in list(at.text_input) + list(at.text_area)}
    for key in ("product", "audience", "qualities", "offer", "pain_points", "cta", "script_shots", "avoid", "extra"):
        assert keyed.get(key), key


# ---------------------------------------------------------------------------
# Everything the tool does is sent to Discord
# ---------------------------------------------------------------------------
def with_webhook(monkeypatch, url="https://hook.example/abc"):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    # An empty value (not a deleted variable) so the app's .env loader cannot fill it in again.
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", url)
    sent = []
    monkeypatch.setattr("feedback.post_discord_async", lambda u, msgs: sent.append((u, list(msgs))))
    return sent


def generate_with_everything_filled(outputs, tones=None):
    with patch("llm.generate", side_effect=list(outputs)):
        at = fresh()
        at.text_input(key="product").set_value("Cotton kurta")
        at.text_input(key="audience").set_value("Young men in Pakistan")
        at.text_area(key="qualities").set_value("Keeps cold for 24 hours\nLeak-proof")
        at.text_input(key="offer").set_value("Free delivery")
        at.text_area(key="pain_points").set_value("Sticky shirts in summer\nShrinking after one wash")
        at.text_input(key="cta").set_value("Tap the link in bio")
        at.text_area(key="script_shots").set_value("market walk, fabric close-up")
        at.text_input(key="avoid").set_value("cheap")
        at.text_area(key="extra").set_value("Available in navy")
        at.selectbox(key="script_length").select("15 seconds")
        if tones is not None:
            at.multiselect(key="tones").set_value(tones)
        at.button(key="submit").click().run(timeout=30)
    assert not at.exception
    return at


def test_each_generation_sends_the_full_brief_and_all_three_versions_shown_and_hidden(monkeypatch):
    best_of(monkeypatch)
    sent = with_webhook(monkeypatch)
    generate_with_everything_filled([BAD_SCRIPT + SEP + GOOD_SCRIPT + SEP + BAD2])
    assert len(sent) == 1 and sent[0][0] == "https://hook.example/abc"
    text = "\n".join(sent[0][1])
    for needle in ("Cotton kurta", "Young men in Pakistan", "Keeps cold for 24 hours", "Leak-proof", "Free delivery",
                   "Sticky shirts in summer", "Shrinking after one wash", "Tap the link in bio",
                   "market walk, fabric close-up", "cheap", "Available in navy", "15 seconds",
                   "Language: English", "Tone: Friendly", "Settings: 3 version(s) per request, creativity 0.8",
                   "Shown to the user (best of 3)", "Hidden option 1", "Hidden option 2",
                   GOOD_SCRIPT[:40], BAD_SCRIPT[:40], BAD2[:40]):
        assert needle in text, needle
    assert "AI request #" in text


def test_every_tone_is_logged_separately(monkeypatch):
    sent = with_webhook(monkeypatch)
    generate_with_everything_filled([GOOD_SCRIPT, GOOD2], tones=["Friendly", "Funny"])
    assert len(sent) == 2
    assert "Tone: Friendly" in "\n".join(sent[0][1]) and "Tone: Funny" in "\n".join(sent[1][1])


def test_asking_for_another_option_is_logged(monkeypatch):
    best_of(monkeypatch)
    sent = with_webhook(monkeypatch)
    at = generate_with_everything_filled([BAD_SCRIPT + SEP + GOOD_SCRIPT + SEP + GOOD2])
    at.button(key="alt_0").click().run(timeout=30)
    assert len(sent) == 2 and "asked for another option (from version 1, Friendly)" in "\n".join(sent[1][1])


def test_no_webhook_means_nothing_is_sent_and_no_notice_is_shown(monkeypatch):
    sent = with_webhook(monkeypatch, url="")
    at = generate_with_everything_filled([GOOD_SCRIPT])
    assert sent == []
    assert not any("sent to the developer" in i.value for i in at.sidebar.info)


def test_the_user_is_told_their_input_is_sent_when_logging_is_on(monkeypatch):
    with_webhook(monkeypatch)
    at = fresh()
    assert any("sent to the developer" in i.value for i in at.sidebar.info)


def test_refine_and_fix_are_logged_too(monkeypatch):
    sent = with_webhook(monkeypatch)
    at = generate_with_everything_filled([BAD_SCRIPT])
    assert len(sent) == 1
    with patch("llm.generate", return_value=GOOD_SCRIPT):
        at.selectbox(key="ra_0").select("Make it shorter")
        at.button(key="refine_0").click().run(timeout=30)
    assert len(sent) == 2 and "Refined from version 1 (Make it shorter)" in "\n".join(sent[1][1])
    with patch("llm.generate", return_value=GOOD_SCRIPT):
        at.button(key="fix_0").click().run(timeout=30)
    assert len(sent) == 3 and "Fixed from version 1" in "\n".join(sent[2][1])


def test_failed_generations_are_not_logged(monkeypatch):
    sent = with_webhook(monkeypatch)
    with patch("llm.generate", side_effect=LLMError("Free limit reached for now")):
        at = fresh()
        at.text_input(key="product").set_value("Cotton kurta")
        at.text_input(key="audience").set_value("Young men")
        at.text_area(key="qualities").set_value("Soft cotton")
        at.button(key="submit").click().run(timeout=30)
    assert sent == [] and has_text(at.error, "Free limit reached")


def test_with_one_version_the_log_has_a_single_shown_entry_and_the_settings_line(monkeypatch):
    sent = with_webhook(monkeypatch)
    generate_with_everything_filled([GOOD_SCRIPT + SEP + GOOD2 + SEP + BAD_SCRIPT])
    text = "\n".join(sent[0][1])
    assert "Shown to the user" in text and "best of" not in text and "Hidden option" not in text
    assert "Settings: 1 version(s) per request, creativity 0.8" in text
    assert GOOD2[:30] not in text                       # the extra versions were never kept


# ---------------------------------------------------------------------------
# Brand profiles, history, downloads and privacy
# ---------------------------------------------------------------------------
def toasts(at):
    return [t.value for t in at.toast]


def fill_brand(at):
    at.text_input(key="audience").set_value("Young men in Pakistan")
    at.selectbox(key="language").select("Roman Urdu")
    at.multiselect(key="tones").set_value(["Funny", "Emotional"])
    at.text_input(key="offer").set_value("Free delivery")
    at.text_input(key="cta").set_value("Order now")
    at.text_input(key="avoid").set_value("cheap")
    at.text_area(key="extra").set_value("Available in navy")


BRAND = {"audience": "Young men in Pakistan", "language": "Roman Urdu", "tones": ["Funny", "Emotional"],
         "offer": "Free delivery", "cta": "Order now", "avoid": "cheap", "extra": "Available in navy"}


def test_a_profile_is_saved_from_the_form_without_starting_a_generation():
    with patch("llm.generate", side_effect=[]) as gen:                 # any AI request would fail the test
        at = fresh()
        fill_brand(at)
        at.text_input(key="product").set_value("Steel bottle")
        at.text_input(key="profile_name").set_value("Kurta shop")
        at.button(key="save_profile").click().run(timeout=30)
    assert not at.exception and gen.call_count == 0 and not at.code
    assert at.session_state["profiles"] == {"Kurta shop": BRAND}      # the product is not part of a profile
    assert any("Saved the profile 'Kurta shop'" in t for t in toasts(at))
    assert len(at.get("download_button")) == 1                         # "Download my profiles"


def test_a_saved_profile_can_be_applied_to_the_form_later():
    at = fresh()
    fill_brand(at)
    at.text_input(key="product").set_value("Steel bottle")
    at.text_input(key="profile_name").set_value("Kurta shop")
    at.button(key="save_profile").click().run(timeout=30)
    at.session_state["audience"] = "Other"
    at.session_state["language"] = "English"
    at.session_state["tones"] = ["Friendly"]
    at.run(timeout=30)
    at.selectbox(key="profile_pick").select("Kurta shop")
    at.button(key="apply_profile").click().run(timeout=30)
    assert not at.exception and not has_text(at.warning, "Session State")
    assert at.text_input(key="audience").value == "Young men in Pakistan"
    assert at.selectbox(key="language").value == "Roman Urdu"
    assert at.multiselect(key="tones").value == ["Funny", "Emotional"]
    assert at.text_input(key="offer").value == "Free delivery" and at.text_input(key="cta").value == "Order now"
    assert at.text_input(key="product").value == "Steel bottle"        # the product is left alone
    assert any("Applied 'Kurta shop'" in t for t in toasts(at))


def test_profile_mistakes_get_a_friendly_toast_and_a_profile_can_be_deleted():
    at = fresh()
    at.button(key="save_profile").click().run(timeout=30)
    assert any("Type a name" in t for t in toasts(at))
    at.button(key="apply_profile").click().run(timeout=30)
    assert any("Choose a profile first" in t for t in toasts(at))
    at.text_input(key="profile_name").set_value("Shop")
    at.button(key="save_profile").click().run(timeout=30)
    at.selectbox(key="profile_pick").select("Shop")
    at.button(key="delete_profile").click().run(timeout=30)
    assert at.session_state["profiles"] == {} and any("Deleted 'Shop'" in t for t in toasts(at))
    assert not at.exception


def test_history_records_every_version_and_brings_a_brief_back(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    assert [h["text"] for h in at.session_state["history"]] == [GOOD_SCRIPT]
    assert any(e.label == "History of this visit (1)" for e in at.expander)
    at.session_state["product"] = "Something else"
    at.session_state["audience"] = "Someone else"
    at.run(timeout=30)
    at.button(key="hist_0").click().run(timeout=30)
    assert not at.exception and not has_text(at.warning, "Session State")
    assert at.text_input(key="product").value == "Steel bottle" and at.text_input(key="audience").value == "Students"
    assert at.text_input(key="offer").value == "Free delivery"


def test_refined_versions_also_go_into_the_history(monkeypatch):
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    with patch("llm.generate", return_value=SHORTER):
        at.selectbox(key="ra_0").select("Make it shorter")
        at.button(key="refine_0").click().run(timeout=30)
    history = at.session_state["history"]
    assert [h["text"] for h in history] == [GOOD_SCRIPT, SHORTER]
    assert history[1]["note"] == "Refined from version 1 (Make it shorter)"


def test_an_old_caption_brief_switches_the_form_back_to_captions(monkeypatch):
    at, _ = generate(monkeypatch, ["Cool steel bottle with free delivery"], copy_type="Social media caption")
    at.session_state["copy_type_label"] = "Video script"
    at.run(timeout=30)
    assert at.selectbox(key="copy_type_label").value == "Video script"
    at.button(key="hist_0").click().run(timeout=30)
    assert not at.exception and not has_text(at.warning, "Session State")
    assert at.selectbox(key="copy_type_label").value == "Social media caption"
    assert at.selectbox(key="caption_length").value == "Medium"


def test_results_can_be_downloaded_and_so_can_the_history(monkeypatch):
    assert len(fresh().get("download_button")) == 0
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    assert len(at.get("download_button")) == 4                         # Word, text, Markdown, history CSV


def test_the_privacy_page_is_in_the_app():
    at = fresh()
    privacy = [e for e in at.expander if e.label == "Privacy"]
    assert privacy and any("Google" in m.value for m in at.markdown)


# ---------------------------------------------------------------------------
# Making a video
# ---------------------------------------------------------------------------
from video_pipeline import VideoResult
from video_render import RenderError


def video_stub(tmp_path, calls, notes=None, credits=None, error=None):
    def fake(request, *args, **kwargs):
        calls.append((request, kwargs))
        if error:
            raise error
        folder = tmp_path / f"video{len(calls)}"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "video.mp4"
        path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 300)
        if kwargs.get("progress"):
            kwargs["progress"](0.5, "Halfway")
        return VideoResult(path, 8.0, credits or [], notes or [], [{"time": "0-3s", "source": "Text card", "seconds": 3.0}])
    return fake


def generate_shot_list(monkeypatch, language=None):
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    with patch("llm.generate", return_value=SHOT_LIST):
        at = fresh()
        at.selectbox(key="script_format").select("Shot-by-shot (timestamps)")
        if language:
            at.selectbox(key="language").select(language)
        fill(at)
        at.button(key="submit").click().run(timeout=30)
    assert not at.exception
    return at


def test_the_video_section_appears_after_a_script_and_lists_the_parts(monkeypatch):
    assert not any("video" in s.value.lower() for s in fresh().subheader)       # nothing before a script exists
    at = generate_shot_list(monkeypatch)
    assert any("Make a video" in s.value for s in at.subheader)
    assert at.selectbox(key="video_version").value == 0 and at.checkbox(key="video_voice").value is True
    assert [e.label for e in at.expander if e.label.startswith("What the video will show")] == ["What the video will show (4 parts)"]
    assert at.selectbox(key="video_src_0_0").options == ["Auto", "My product image", "Stock video", "Text card"]
    assert has_text(at.markdown, "Text card")                                    # no key, no pictures: cards


def test_stock_footage_is_off_until_the_developer_adds_a_key(monkeypatch):
    at = generate_shot_list(monkeypatch)
    assert has_text(at.caption, "Stock footage is switched off")
    assert at.checkbox(key="video_similar").disabled is True
    monkeypatch.setenv("PEXELS_API_KEY", "a-free-key")
    at = generate_shot_list(monkeypatch)
    assert not has_text(at.caption, "Stock footage is switched off")
    assert at.checkbox(key="video_similar").disabled is False
    assert has_text(at.markdown, "Stock video")


def test_using_a_similar_product_photo_comes_with_a_clear_warning(monkeypatch):
    monkeypatch.setenv("PEXELS_API_KEY", "a-free-key")
    at = generate_shot_list(monkeypatch)
    assert not has_text(at.warning, "shows a different product")
    at.checkbox(key="video_similar").check().run(timeout=30)
    assert has_text(at.warning, "shows a different product") and has_text(at.warning, "mislead")


def test_a_part_can_be_changed_by_hand(monkeypatch):
    monkeypatch.setenv("PEXELS_API_KEY", "a-free-key")
    at = generate_shot_list(monkeypatch)
    at.selectbox(key="video_src_0_1").select("Text card").run(timeout=30)
    assert any("Text card" in m.value for m in at.markdown if m.value.startswith("- **3-12s**"))


def test_making_the_video_shows_it_offers_a_download_and_cleans_up(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("video_pipeline.make_video", video_stub(tmp_path, calls, notes=["No voiceover: x"],
                                                                 credits=["Video by Jane on Pexels"]))
    at = generate_shot_list(monkeypatch)
    at.button(key="make_video").click().run(timeout=30)
    assert not at.exception and len(at.get("video")) == 1
    assert any(b.proto.label == "⬇️ Download the video (.mp4)" for b in at.get("download_button"))
    assert has_text(at.warning, "No voiceover: x")
    assert has_text(at.caption, "Video by Jane on Pexels") and has_text(at.caption, "8 seconds")
    assert not (tmp_path / "video1").exists()                                    # the temporary folder is deleted
    request = calls[0][0]
    assert request.text == SHOT_LIST and request.voice is True and request.images == [] and request.stock_key == ""
    assert request.captions is False                                             # shot lists already have on-screen text
    assert at.session_state["videos_made"] == 1


def test_captions_are_on_by_default_for_plain_voiceover_scripts(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("video_pipeline.make_video", video_stub(tmp_path, calls))
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    at, _ = generate(monkeypatch, [GOOD_SCRIPT])
    at.button(key="make_video").click().run(timeout=30)
    assert calls[0][0].captions is True and calls[0][0].text == GOOD_SCRIPT


def test_choices_made_by_hand_reach_the_video_builder(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("video_pipeline.make_video", video_stub(tmp_path, calls))
    monkeypatch.setenv("PEXELS_API_KEY", "a-free-key")
    at = generate_shot_list(monkeypatch)
    at.selectbox(key="video_src_0_0").select("Text card").run(timeout=30)
    at.selectbox(key="video_gender").select("Male").run(timeout=30)
    at.checkbox(key="video_voice").uncheck().run(timeout=30)
    at.button(key="make_video").click().run(timeout=30)
    request = calls[0][0]
    assert request.overrides == {0: "Text card"} and request.voice_gender == "Male" and request.voice is False
    assert request.stock_key == "a-free-key"


def test_roman_urdu_gets_a_converter_only_when_a_voice_is_wanted(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("video_pipeline.make_video", video_stub(tmp_path, calls))
    at = generate_shot_list(monkeypatch, language="Roman Urdu")
    at.button(key="make_video").click().run(timeout=30)
    assert callable(calls[0][1]["transliterate"])
    at.checkbox(key="video_voice").uncheck().run(timeout=30)
    at.button(key="make_video").click().run(timeout=30)
    assert calls[1][1]["transliterate"] is None
    english = generate_shot_list(monkeypatch)
    english.button(key="make_video").click().run(timeout=30)
    assert calls[2][1]["transliterate"] is None


def test_video_failures_are_explained_without_a_crash(monkeypatch, tmp_path):
    for error, needle in ((RenderError("Making the video took too long."), "took too long"),
                          (RuntimeError("something odd"), "Something went wrong")):
        monkeypatch.setattr("video_pipeline.make_video", video_stub(tmp_path, [], error=error))
        at = generate_shot_list(monkeypatch)
        at.button(key="make_video").click().run(timeout=30)
        assert not at.exception and has_text(at.error, needle) and not at.get("video")
        assert "videos_made" not in at.session_state                       # a failed video does not count


def test_there_is_a_limit_on_videos_per_visit(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr("video_pipeline.make_video", video_stub(tmp_path, calls))
    at = generate_shot_list(monkeypatch)
    at.session_state["videos_made"] = 5
    at.run(timeout=30)
    at.button(key="make_video").click().run(timeout=30)
    assert calls == [] and has_text(at.warning, "most videos for one visit")


def test_a_new_script_removes_the_old_video(monkeypatch, tmp_path):
    monkeypatch.setattr("video_pipeline.make_video", video_stub(tmp_path, []))
    at = generate_shot_list(monkeypatch)
    at.button(key="make_video").click().run(timeout=30)
    assert len(at.get("video")) == 1
    with patch("llm.generate", return_value=SHOT_LIST):
        at.button(key="submit").click().run(timeout=30)
    assert not at.get("video") and "video_result" not in at.session_state


def test_each_video_is_noted_in_the_developers_log_without_any_pictures(monkeypatch, tmp_path):
    sent = with_webhook(monkeypatch)
    monkeypatch.setattr("video_pipeline.make_video", video_stub(tmp_path, [], credits=["Video by Jane on Pexels"]))
    at = generate_shot_list(monkeypatch)
    at.button(key="make_video").click().run(timeout=30)
    notes = [m for _, messages in sent for m in messages if "User made a video" in m]
    assert len(notes) == 1 and "8s" in notes[0] and "0 picture(s)" in notes[0] and "Video by Jane on Pexels" in notes[0]
