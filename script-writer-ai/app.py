"""Copywriter AI - a small Streamlit app that writes short-form marketing copy."""
from __future__ import annotations

import hmac
import os
import shutil
import uuid
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import streamlit as st

from feedback import (feedback_csv_bytes, followup_messages, generation_messages,
                      note_messages, notify_developer, post_discord_async, save_feedback)
from autofix import auto_fix_many
from checks import is_shot_list, rank_versions, run_checks, spoken_text
from exports import history_csv, parse_shot_list, to_docx, to_markdown, to_text
from video_pipeline import MAX_IMAGES, VideoRequest, build_plan, make_video, urdu_converter
from video_plan import SOURCE_CHOICES
from video_render import RenderError
from llm import DEFAULT_FALLBACK_MODELS, DEFAULT_MODEL, LLMError, generate
from profiles import (MAX_TONES, apply_brief, apply_profile, clean_name, dump_profiles,
                      parse_profiles, profile_from_state)
from prompt import (
    COPY_TYPES, LANGUAGES, REFINE_ACTIONS, REFINE_RELAX, TONES, Brief, build_prompt, build_refine_prompt,
    get_copy_type, length_hint, parse_versions, refine_instruction, word_count,
)

BASE_DIR = Path(__file__).parent

# Every hint in the form describes the SAME example product, so users can see how one real
# brief fits together. Change them all together if you change the example.
PH = {
    "product": "e.g. Cotton summer kurta for men",
    "audience": "e.g. Young men, 18-30, in Pakistan",
    "qualities": "Soft breathable cotton\nStays the same size after washing\nSizes S to XXL",
    "offer": "e.g. Free delivery this week",
    "pain_points": "Shirts stick to your back in the heat\nCheap kurtas shrink after one wash",
    "cta": "e.g. Tap the link in bio and order yours today",
    "shots": "e.g. walking through a market, close-up of the fabric, folding the kurta",
    "keywords": "e.g. cotton kurta for men, summer kurta",
    "avoid": "e.g. cheap, best in Pakistan",
    "extra": "e.g. Available in white, navy and sand. Machine washable.",
    "refine": "e.g. mention free delivery in the last line",
}


# ---------- config helpers ----------
def load_dotenv(path: Path = BASE_DIR / ".env") -> None:
    """Minimal .env loader so no extra package is needed."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def get_setting(name: str, default: str = "") -> str:
    try:
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:  # no secrets file locally is normal
        pass
    return os.environ.get(name, default)


# ---------- app ----------
load_dotenv()
# Where saved reviews go. The tests point this at a temporary file, so they never read or write real reviews.
FEEDBACK_FILE = Path(get_setting("FEEDBACK_FILE", str(BASE_DIR / "feedback" / "feedback.csv")))
st.set_page_config(page_title="Copywriter AI", page_icon="✍️", layout="centered")


def password_gate() -> None:
    password = get_setting("APP_PASSWORD")
    if not password or st.session_state.get("authed"):
        return
    st.title("✍️ Copywriter AI")
    entered = st.text_input("Password", type="password")
    if entered:
        if hmac.compare_digest(entered, password):
            st.session_state["authed"] = True
            st.rerun()
        else:
            st.error("Wrong password.")
    st.stop()


password_gate()

sid = st.session_state.setdefault("sid", uuid.uuid4().hex[:6])   # ties one visit's messages together
WEBHOOK = get_setting("DISCORD_WEBHOOK_URL")

st.title("✍️ Copywriter AI")
st.caption("Pick what you need, fill the short form, get ready-to-use copy.")

# Fixed on purpose. These used to be settings; the people using the tool never needed them.
CREATIVITY = 0.8
def _versions_setting() -> int:
    """1 version per request. A developer can set the secret VERSIONS_PER_REQUEST to 2 or 3 to get
    'best of N' back (the app then shows the best one); users never see this setting."""
    try:
        return max(1, min(3, int(get_setting("VERSIONS_PER_REQUEST", "1"))))
    except ValueError:
        return 1


VERSIONS = _versions_setting()
PEXELS_KEY = get_setting("PEXELS_API_KEY")     # free key for stock footage; optional
VIDEO_LIMIT = 5                                 # videos per visit, to protect the free hosting
MODEL = get_setting("GEMINI_MODEL", DEFAULT_MODEL)   # developer-only, set as a secret
FALLBACKS = [m.strip() for m in get_setting(
    "GEMINI_FALLBACK_MODELS", ",".join(DEFAULT_FALLBACK_MODELS)).split(",") if m.strip()]

with st.sidebar:
    usage_box = st.empty()
    st.info("Free AI limits are small. If you hit a limit, wait a bit and retry. "
            "Don't enter confidential client details."
            + (" What you enter and what the AI writes is sent to the developer to help improve "
               "this tool." if WEBHOOK else ""))


def ai(system: str, user: str, temperature: float) -> str:
    """Every AI request goes through here, so the sidebar can count them.
    If the model has been renamed or retired, llm.generate switches to the backup by itself."""
    st.session_state["ai_requests"] = st.session_state.get("ai_requests", 0) + 1
    return generate(system, user, get_setting("GEMINI_API_KEY"), model=MODEL,
                    temperature=temperature, fallback_models=FALLBACKS)


def fix_fn(system: str, user: str) -> str:
    """Fixes should be careful, so use a lower creativity than the first draft."""
    return ai(system, user, min(CREATIVITY, 0.6))


def log_generation(brief: Brief, entries: list) -> None:
    """Send the full brief and ALL versions the AI wrote (shown and hidden) to Discord."""
    if not WEBHOOK:
        return
    settings = (f"Settings: {VERSIONS} version(s) per request, creativity {CREATIVITY}, "
                f"tone {brief.tone}, model {MODEL}")
    post_discord_async(WEBHOOK, generation_messages(
        sid, brief, entries, settings, st.session_state.get("ai_requests", 0)))


def log_followup(brief: Brief, item: dict) -> None:
    """Send a refined or fixed version to Discord."""
    if not WEBHOOK:
        return
    entry = dict(item, problems=run_checks(item["text"], brief, item.get("relax", "")))
    post_discord_async(WEBHOOK, followup_messages(
        sid, brief, entry, st.session_state.get("ai_requests", 0)))


def remember(item: dict) -> None:
    """Keep every version created in this visit, so it can be listed, exported or reused."""
    history = st.session_state.setdefault("history", [])
    history.append({"time": datetime.now().isoformat(timespec="seconds"), "brief": item["brief"],
                    "text": item["text"], "note": item.get("note", "")})
    del history[:-50]


def save_profile() -> None:
    name = clean_name(st.session_state.get("profile_name", ""))
    profiles = st.session_state.setdefault("profiles", {})
    if not name:
        st.session_state["profile_msg"] = ("warning", "Type a name for the profile first.")
    elif name not in profiles and len(profiles) >= 50:
        st.session_state["profile_msg"] = ("warning", "That is the most profiles you can keep (50).")
    else:
        profiles[name] = profile_from_state(st.session_state)
        st.session_state["profile_msg"] = ("success", f"Saved the profile '{name}'.")


def use_profile() -> None:
    name = st.session_state.get("profile_pick", "")
    profile = st.session_state.get("profiles", {}).get(name)
    if profile:
        apply_profile(st.session_state, profile)
        st.session_state["profile_msg"] = ("success", f"Applied '{name}' to the form.")
    else:
        st.session_state["profile_msg"] = ("warning", "Choose a profile first.")


def delete_profile() -> None:
    name = st.session_state.get("profile_pick", "")
    if st.session_state.get("profiles", {}).pop(name, None) is not None:
        st.session_state["profile_msg"] = ("success", f"Deleted '{name}'.")
    st.session_state["profile_pick"] = ""


def reuse_brief(position: int) -> None:
    history = st.session_state.get("history", [])
    if 0 <= position < len(history):
        apply_brief(st.session_state, history[position]["brief"])


def log_note(text: str) -> None:
    if WEBHOOK:
        post_discord_async(WEBHOOK, note_messages(sid, text))


_profile_message = st.session_state.pop("profile_msg", None)
if _profile_message:
    st.toast(_profile_message[1], icon="✅" if _profile_message[0] == "success" else "⚠️")

with st.expander("Brand profiles (save the details you reuse)"):
    profiles = st.session_state.setdefault("profiles", {})
    st.caption("A profile remembers a brand's audience, language, tones, offer, call to action, words "
               "to avoid and standing details. Applying one replaces those fields in the form. "
               "Profiles stay in this browser session only, so download them to keep them.")
    st.selectbox("Saved profiles", [""] + sorted(profiles), key="profile_pick",
                 format_func=lambda name: name or "Choose a profile")
    pc1, pc2 = st.columns(2)
    pc1.button("Apply to the form", on_click=use_profile, key="apply_profile")
    pc2.button("Delete profile", on_click=delete_profile, key="delete_profile")
    st.caption("To save one, fill in the form and use 'Save these brand details as a profile' under "
               "the Write button.")
    if profiles:
        st.download_button("⬇️ Download my profiles", dump_profiles(profiles), "profiles.json",
                           "application/json", key="dl_profiles")
    upload = st.file_uploader("Load profiles from a file", type="json", key="profile_upload")
    if upload is not None and st.session_state.get("profile_upload_seen") != (upload.name, upload.size):
        loaded, problems = parse_profiles(upload.getvalue())
        st.session_state["profile_upload_seen"] = (upload.name, upload.size)
        profiles.update(loaded)
        text = f"Loaded {len(loaded)} profile(s)." + ("" if not problems else " " + " ".join(problems))
        st.session_state["profile_msg"] = ("success" if loaded else "warning", text)
        st.rerun()

# The type picker sits outside the form so the form below can change with it.
type_by_label = {ct.label: key for key, ct in COPY_TYPES.items()}
chosen = st.selectbox("What do you want to write?", list(type_by_label), key="copy_type_label")
ct = get_copy_type(type_by_label[chosen])
# Defaults go in through session state, so a profile or an old brief can fill the form without
# Streamlit complaining about a widget with both a default and a value.
st.session_state.setdefault("tones", [TONES[0]])
st.session_state.setdefault(f"{ct.key}_length", ct.default_length)
for _key, _toggle in ct.toggles.items():
    st.session_state.setdefault(f"{ct.key}_{_key}", _toggle.default)

with st.form("brief"):
    product = st.text_input("What are you selling?*", key="product",
                            placeholder=PH["product"])
    audience = st.text_input("Who is it for?*", key="audience",
                             placeholder=PH["audience"])
    qualities = st.text_area("Key qualities* (one per line, 2-4 works best; ALL are used)", key="qualities",
                             placeholder=PH["qualities"])
    offer = st.text_input("Offer or discount (optional)", key="offer",
                          placeholder=PH["offer"])
    pain_points = st.text_area("Problems it solves (optional, one per line)", key="pain_points",
                               placeholder=PH["pain_points"])
    cta = (st.text_input("Exact call to action (optional)", key="cta",
                         placeholder=PH["cta"])
           if ct.supports_cta else "")
    c1, c2 = st.columns(2)
    language = c1.selectbox("Language", list(LANGUAGES), key="language")
    lengths = list(ct.lengths)
    length = c2.selectbox(ct.length_label, lengths, key=f"{ct.key}_length",
                          format_func=lambda k: length_hint(ct, k))
    c3, c4 = st.columns(2)
    tones = c3.multiselect(
        "Tone (pick one or more)", TONES, max_selections=MAX_TONES, key="tones",
        help=f"Pick up to {MAX_TONES}. Each tone gets its own version and uses 1 AI request.")
    platform = c4.selectbox("Platform", ct.platforms, key=f"{ct.key}_platform")
    fmt_choice, shots = "", ""
    if ct.formats:
        fmt_choice = st.selectbox("Format", list(ct.formats), key=f"{ct.key}_format",
                                  help="Shot-by-shot gives timestamps with a visual, voiceover "
                                       "and on-screen text for each segment.")
        shots = st.text_area("Shots you can film (optional, used for shot-by-shot)",
                             key=f"{ct.key}_shots",
                             placeholder=PH["shots"])
    toggle_values = {}
    if ct.toggles:
        for col, (tkey, toggle) in zip(st.columns(len(ct.toggles)), ct.toggles.items()):
            toggle_values[tkey] = col.checkbox(toggle.label, key=f"{ct.key}_{tkey}")
    keywords = (st.text_input(ct.keywords_label, key=f"{ct.key}_keywords", placeholder=PH["keywords"])
                if ct.keywords_label else "")
    with st.expander("More options"):
        avoid = st.text_input("Words or claims to avoid", key="avoid", placeholder=PH["avoid"])
        extra = st.text_area("Extra details or specs (used only if there is space)", key="extra",
                         placeholder=PH["extra"])
    submitted = st.form_submit_button(f"Write my {ct.noun}", type="primary",
                                      use_container_width=True, key="submit")
    # Below the main button on purpose: pressing Enter in a field uses the first button.
    with st.expander("Save these brand details as a profile"):
        st.text_input("Profile name", key="profile_name", placeholder="e.g. Kurta shop")
        st.form_submit_button("Save profile", on_click=save_profile, key="save_profile")

if submitted:
    brief = Brief(
        product=product, audience=audience, qualities=qualities.splitlines(), offer=offer,
        language=language, length=length, tone=tones[0] if tones else "", platform=platform,
        avoid=avoid, extra=extra, versions=VERSIONS, copy_type=ct.key, toggles=toggle_values,
        keywords=keywords, format=fmt_choice, pain_points=pain_points.splitlines(),
        shots=shots, cta=cta,
    )
    missing = brief.missing() + ([] if tones else ["tone"])
    if missing:
        st.warning("Please fill in: " + ", ".join(missing))
    else:
        items, failure = [], ""
        for tone in tones:                       # one request per tone, best of 3 for each
            tone_brief = replace(brief, tone=tone)
            angle = st.session_state.get("gen_count", 0)          # rotate styles between generations
            system, user = build_prompt(tone_brief, angle_offset=angle)
            try:
                with st.spinner(f"Writing ({tone})..." if len(tones) > 1 else "Writing..."):
                    text = ai(system, user, CREATIVITY)
            except LLMError as e:
                failure = f"{tone}: {e}" if len(tones) > 1 else str(e)
                break                            # the next tone would most likely fail the same way
            st.session_state["gen_count"] = angle + 1
            # Free fixes only (em dashes, unwanted emojis/hashtags). No AI request is used here.
            # If the AI wrote more versions than were asked for, only the first ones are kept.
            drafts = [f.text for f in auto_fix_many(
                tone_brief, parse_versions(text)[:VERSIONS], fix_fn, 0)]
            if not drafts:
                failure = "The AI returned nothing. Try again."
                break
            order = rank_versions(drafts, tone_brief)
            best, hidden = order[0], order[1:]
            parts = ([tone] if len(tones) > 1 else []) + ([f"Best of {len(drafts)}"] if len(drafts) > 1 else [])
            items.append({
                "text": drafts[best], "note": " · ".join(parts), "relax": "",
                "brief": tone_brief, "alternates": [drafts[i] for i in hidden],
            })
            remember(items[-1])
            entries = []
            for rank, i in enumerate(order):
                shown = ("Shown to the user" + (f" (best of {len(drafts)})" if len(drafts) > 1 else "")
                         if rank == 0 else f"Hidden option {rank}")
                entries.append({"text": drafts[i], "note": shown,
                                "problems": run_checks(drafts[i], tone_brief)})
            log_generation(tone_brief, entries)
        if items:
            st.session_state.pop("video_result", None)          # a new script means the old video is out of date
            st.session_state["result"] = {"brief": brief, "versions": items}
            if failure:
                st.warning(f"Couldn't write every tone. {failure}")
        else:
            st.session_state.pop("result", None)
            st.error(failure)

result = st.session_state.get("result")
if result:
    brief: Brief = result["brief"]
    result_type = get_copy_type(brief.copy_type)
    items = result["versions"]
    st.subheader(f"Your {result_type.noun}" + ("s" if len(items) > 1 else ""))
    if VERSIONS > 1:
        st.caption(f"The AI wrote {VERSIONS} versions and this is the one that passed the most automatic "
                   "checks. The checks can't judge taste, so use 'Show another option' to compare.")
    for idx, item in enumerate(list(items)):
        vbrief: Brief = item.get("brief", brief)       # each tone has its own brief
        n = idx + 1
        copy = item["text"]
        note = f"  ·  {item['note']}" if item["note"] else ""
        spoken = spoken_text(copy, vbrief)
        unit = "spoken words" if is_shot_list(vbrief) else "words"
        st.markdown(f"**Version {n}**{note}  ·  {word_count(spoken)} {unit} · {len(copy)} characters")
        st.code(copy, language=None, wrap_lines=True)  # copy button built in

        relax = item.get("relax", "")
        problems = run_checks(copy, vbrief, relax)
        if problems:
            for problem in problems:
                st.warning(problem)
            if st.button("🔧 Fix these problems", key=f"fix_{idx}"):
                with st.spinner("Fixing..."):
                    fix = auto_fix_many(vbrief, [copy], fix_fn, 2, relax=relax)[0]
                if fix.error:
                    st.error(fix.error)
                elif fix.text == copy:
                    st.info("I couldn't improve this version. Try Refine → Custom change.")
                else:
                    tail = "" if fix.fixed else " (some issues remain)"
                    result["versions"].append(
                        {"text": fix.text, "note": f"Fixed from version {n}{tail}", "relax": relax,
                         "brief": vbrief, "alternates": []})
                    log_followup(vbrief, result["versions"][-1])
                    remember(result["versions"][-1])
                    st.rerun()
        else:
            st.caption("✅ Passed all automatic checks")

        others = item.get("alternates", [])
        if others and st.button(f"Show another option ({len(others)} left)", key=f"alt_{idx}"):
            result["versions"].append({"text": others.pop(0), "note": f"Another option from version {n}",
                                       "relax": "", "brief": vbrief, "alternates": []})
            log_note(f"User asked for another option (from version {n}, {vbrief.tone})")
            remember(result["versions"][-1])
            st.rerun()

        with st.expander(f"Refine version {n}"):
            action = st.selectbox("What should change?", list(REFINE_ACTIONS), key=f"ra_{idx}")
            new_tone = custom = ""
            if action == "Change the tone":
                new_tone = st.selectbox("New tone", TONES, key=f"rt_{idx}")
            if action == "Custom change":
                custom = st.text_input("Describe the change", key=f"rc_{idx}",
                                       placeholder=PH["refine"])
            if st.button("Refine", key=f"refine_{idx}"):
                instruction = refine_instruction(action, new_tone, custom)
                if not instruction:
                    st.warning("Please describe the change first.")
                else:
                    system, user = build_refine_prompt(vbrief, copy, instruction)
                    try:
                        with st.spinner("Refining..."):
                            text = ai(system, user, CREATIVITY)
                        revised = parse_versions(text)
                        if revised:
                            label = new_tone and f"{action}: {new_tone}" or action
                            new_text = revised[0]
                            new_relax = REFINE_RELAX.get(action, "")
                            note = f"Refined from version {n} ({label})"
                            new_text = auto_fix_many(vbrief, [new_text], fix_fn, 0)[0].text  # free fixes only
                            result["versions"].append(
                                {"text": new_text, "note": note, "relax": new_relax,
                                 "brief": vbrief, "alternates": []})
                            log_followup(vbrief, result["versions"][-1])
                            remember(result["versions"][-1])
                            st.rerun()
                        else:
                            st.error("The AI returned nothing. Try again.")
                    except LLMError as e:
                        st.error(str(e))

        with st.expander(f"Review version {n}"):
            with st.form(f"fb_{idx}"):
                rating = st.slider("How good is it?", 1, 5, 3)
                weak = st.text_area("What's weak or wrong?")
                rewrite = st.text_area("How would you write it? (optional - very valuable)")
                if st.form_submit_button("Save review"):
                    row = {
                        "time": datetime.now().isoformat(timespec="seconds"),
                        "copy_type": result_type.label, "format": vbrief.format,
                        "platform": vbrief.platform,
                        "product": vbrief.product, "audience": vbrief.audience,
                        "qualities": " | ".join(vbrief.qualities_clean), "offer": vbrief.offer,
                        "pain_points": " | ".join(vbrief.pain_points_clean), "cta": vbrief.cta,
                        "shots": vbrief.shots, "extra": vbrief.extra, "avoid": vbrief.avoid,
                        "keywords": vbrief.keywords,
                        "language": vbrief.language, "length": vbrief.length, "tone": vbrief.tone,
                        "version_note": item["note"], "script": copy, "rating": rating,
                        "whats_weak": weak, "expert_rewrite": rewrite,
                    }
                    save_feedback(row, FEEDBACK_FILE)
                    sent = notify_developer(row, get_setting("DISCORD_WEBHOOK_URL"))
                    st.success("Saved and sent. Thank you!" if sent else "Saved. Thank you!")

    st.divider()
    st.caption("Download these results")
    d1, d2, d3 = st.columns(3)
    docx_file = to_docx(items, brief)
    if docx_file:
        d1.download_button("⬇️ Word (.docx)", docx_file, "copywriter-ai.docx",
                           "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                           key="dl_docx")
    d2.download_button("⬇️ Text (.txt)", to_text(items, brief), "copywriter-ai.txt", "text/plain", key="dl_txt")
    d3.download_button("⬇️ Markdown (.md)", to_markdown(items, brief), "copywriter-ai.md", "text/markdown",
                       key="dl_md")

    st.divider()
    st.subheader("🎬 Make a video from this script")
    st.caption("Free tools only: your product pictures (optional), free stock footage, a free voice and "
               "on-screen text, put together as a vertical video for Reels, Shorts and TikTok.")
    labels = [f"Version {i + 1}" + (f" ({it['note']})" if it.get("note") else "") for i, it in enumerate(items)]
    picked = st.selectbox("Which version?", list(range(len(items))), format_func=lambda i: labels[i],
                          key="video_version")
    chosen = items[picked]
    video_brief: Brief = chosen.get("brief", brief)
    uploads = st.file_uploader("Your product pictures (optional, up to %d; JPG, PNG or WebP)" % MAX_IMAGES,
                               type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True,
                               key="video_images")
    pictures = [u.getvalue() for u in (uploads or [])[:MAX_IMAGES]]
    if uploads and len(uploads) > MAX_IMAGES:
        st.caption(f"Only the first {MAX_IMAGES} pictures are used.")
    vc1, vc2 = st.columns(2)
    want_voice = vc1.checkbox("Add a voiceover (free Microsoft voice)", value=True, key="video_voice")
    voice_gender = vc2.selectbox("Voice", ["Female", "Male"], key="video_gender")
    has_on_screen_text = bool(parse_shot_list(chosen["text"]))
    want_captions = st.checkbox("Show captions of the voiceover", value=not has_on_screen_text,
                                key=f"video_captions_{picked}")
    similar = st.checkbox("If I upload no product picture, use a stock photo of a similar product", value=False,
                          key="video_similar", disabled=not PEXELS_KEY)
    if similar and PEXELS_KEY:
        st.warning("A stock photo shows a different product, not yours. Only use this for scenes where nobody "
                   "could think it is your product, because showing something else as your product can mislead "
                   "customers and break ad rules.")
    if not PEXELS_KEY:
        st.caption("Stock footage is switched off. The video uses your pictures or colour cards. To turn stock "
                   "footage on, the developer adds a free Pexels key as the secret PEXELS_API_KEY.")

    video_request = VideoRequest(
        text=chosen["text"], brief=video_brief, images=pictures, voice=want_voice, voice_gender=voice_gender,
        captions=want_captions, stock_key=PEXELS_KEY, allow_similar_photo=bool(similar and PEXELS_KEY))
    auto_plan = build_plan(video_request)
    if not auto_plan:
        st.info("This version has no text to turn into a video.")
    else:
        overrides = {}
        with st.expander(f"What the video will show ({len(auto_plan)} parts)"):
            st.caption("Each part is picked automatically. Change any part if you prefer something else.")
            for row in auto_plan:
                label = f"{row['time']}: {row['visual'] or row['voiceover']}"[:90]
                choice = st.selectbox(label, SOURCE_CHOICES, key=f"video_src_{picked}_{row['index']}",
                                      help=f"Automatic choice: {row['source']}")
                if choice != "Auto":
                    overrides[row["index"]] = choice
            video_request.overrides = overrides
            for row in build_plan(video_request):
                shown = row["on_screen"] if row["on_screen"] and row["on_screen"] != row["voiceover"] else ""
                st.markdown(f"- **{row['time']}** · {row['source']}" + (f" · \u201c{shown[:40]}\u201d" if shown else ""))

        made_so_far = st.session_state.get("videos_made", 0)
        if st.button("🎬 Make the video", key="make_video", type="primary"):
            if made_so_far >= VIDEO_LIMIT:
                st.warning(f"That is the most videos for one visit ({VIDEO_LIMIT}). Reload the page to start again.")
            else:
                bar = st.progress(0.0, text="Starting")
                converter = (urdu_converter(lambda system, user: ai(system, user, 0.2))
                             if video_brief.language == "Roman Urdu" and want_voice else None)
                try:
                    made = make_video(video_request, transliterate=converter,
                                      progress=lambda fraction, message: bar.progress(min(fraction, 1.0), text=message))
                    video_bytes = made.path.read_bytes()
                    shutil.rmtree(made.path.parent, ignore_errors=True)
                    st.session_state["video_result"] = {"bytes": video_bytes, "seconds": made.seconds,
                                                        "credits": made.credits, "notes": made.notes}
                    st.session_state["videos_made"] = made_so_far + 1
                    log_note(f"User made a video: {len(made.plan)} parts, {made.seconds:.0f}s, {len(pictures)} "
                             f"picture(s), voice {'on' if want_voice else 'off'}, stock "
                             f"{'on' if PEXELS_KEY else 'off'}, credits: {', '.join(made.credits) or 'none'}")
                except RenderError as error:
                    st.error(str(error))
                except Exception:
                    st.error("Something went wrong while making the video. Try again, or with fewer pictures.")
                finally:
                    bar.empty()

    ready = st.session_state.get("video_result")
    if ready:
        st.video(ready["bytes"], format="video/mp4")
        st.download_button("⬇️ Download the video (.mp4)", ready["bytes"], "copywriter-ai-video.mp4", "video/mp4",
                           key="dl_video")
        st.caption(f"{ready['seconds']:.0f} seconds, vertical 720 x 1280.")
        for note in ready["notes"]:
            st.warning(note)
        if ready["credits"]:
            st.caption("Credits (please add them to your post when you can): " + "; ".join(ready["credits"]))
        st.caption("Check the voice and the footage before you post. You are responsible for having the right to "
                   "use any pictures you upload.")

history = st.session_state.get("history", [])
if history:
    with st.expander(f"History of this visit ({len(history)})"):
        st.caption("Everything created in this visit, newest first. It disappears when you close the page, "
                   "so download it if you need it.")
        for position in range(len(history) - 1, max(len(history) - 21, -1), -1):
            entry = history[position]
            hb: Brief = entry["brief"]
            st.markdown(f"**{entry['time'][11:]}** · {get_copy_type(hb.copy_type).label} · {hb.product[:40]} · "
                        f"{hb.tone}" + (f" · {entry['note']}" if entry["note"] else ""))
            st.text_area("Text", value=entry["text"], height=140, disabled=True,
                         key=f"hist_text_{position}", label_visibility="collapsed")
            st.button("Use this brief again", key=f"hist_{position}", on_click=reuse_brief, args=(position,))
        st.download_button("⬇️ Download history (CSV)", history_csv(history), "history.csv", "text/csv",
                           key="dl_history")

data = feedback_csv_bytes(FEEDBACK_FILE)
if data:
    st.divider()
    st.download_button("⬇️ Download all reviews (CSV)", data, "feedback.csv", "text/csv")
    st.caption("Tip: on the free hosted version, saved reviews can disappear when the app "
               "restarts, so download them regularly and send the file to the developer.")

PRIVACY_FILE = BASE_DIR / "PRIVACY.md"
if PRIVACY_FILE.exists():
    with st.expander("Privacy"):
        st.markdown(PRIVACY_FILE.read_text(encoding="utf-8"))

usage_box.caption(f"AI requests this session: {st.session_state.get('ai_requests', 0)}")
