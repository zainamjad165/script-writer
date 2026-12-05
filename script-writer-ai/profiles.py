"""Brand profiles and 'use this brief again'.

There are no user accounts, so nothing is stored on the server. Profiles live in the browser
session and can be downloaded as a small JSON file and loaded again next time."""
from __future__ import annotations

import json

from prompt import LANGUAGES, TONES, Brief, get_copy_type

MAX_TONES = 4
MAX_PROFILES = 50
TEXT_KEYS = ("audience", "offer", "cta", "avoid", "extra")     # widget keys in the form


def clean_name(name) -> str:
    return " ".join(str(name or "").split())[:40]


def clean_profile(raw) -> dict:
    """Keep only known fields, with safe types and valid choices."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key in TEXT_KEYS:
        value = raw.get(key, "")
        out[key] = value.strip()[:1000] if isinstance(value, str) else ""
    out["language"] = raw.get("language") if raw.get("language") in LANGUAGES else "English"
    tones = raw.get("tones") if isinstance(raw.get("tones"), list) else []
    out["tones"] = [t for t in tones if t in TONES][:MAX_TONES] or [TONES[0]]
    return out


def profile_from_state(state) -> dict:
    return clean_profile({**{k: state.get(k, "") for k in TEXT_KEYS},
                          "language": state.get("language"), "tones": state.get("tones")})


def apply_profile(state, profile: dict) -> None:
    """Set the form's brand-level fields. Call before the widgets are created (e.g. in a callback)."""
    cleaned = clean_profile(profile)
    for key in TEXT_KEYS:
        state[key] = cleaned[key]
    state["language"] = cleaned["language"]
    state["tones"] = cleaned["tones"]


def dump_profiles(profiles: dict) -> bytes:
    payload = {"version": 1, "profiles": {clean_name(n): clean_profile(p) for n, p in profiles.items()}}
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def parse_profiles(data) -> tuple:
    """(profiles, problems). Never raises: a bad file gives an empty result and a message."""
    try:
        text = data.decode("utf-8-sig") if isinstance(data, (bytes, bytearray)) else str(data)
        payload = json.loads(text)
    except (ValueError, UnicodeDecodeError):
        return {}, ["That file isn't a valid profiles file."]
    raw = payload.get("profiles") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        return {}, ["That file has no profiles in it."]
    profiles, problems = {}, []
    for name, value in raw.items():
        cleaned_name = clean_name(name)
        if not cleaned_name or not isinstance(value, dict):
            problems.append(f"Skipped an invalid profile ({str(name)[:20]!r}).")
        elif len(profiles) >= MAX_PROFILES:
            problems.append(f"Only the first {MAX_PROFILES} profiles were loaded.")
            break
        else:
            profiles[cleaned_name] = clean_profile(value)
    return profiles, problems


def brief_to_state(brief: Brief) -> dict:
    """Form values (by widget key) that recreate a brief. Only valid choices are included."""
    ct = get_copy_type(brief.copy_type)
    values = {
        "copy_type_label": ct.label, "product": brief.product, "audience": brief.audience,
        "qualities": "\n".join(brief.qualities_clean), "offer": brief.offer,
        "pain_points": "\n".join(brief.pain_points_clean), "cta": brief.cta, "avoid": brief.avoid,
        "extra": brief.extra,
        "language": brief.language if brief.language in LANGUAGES else "English",
        "tones": [brief.tone] if brief.tone in TONES else [TONES[0]],
    }
    if brief.length in ct.lengths:
        values[f"{ct.key}_length"] = brief.length
    if brief.platform in ct.platforms:
        values[f"{ct.key}_platform"] = brief.platform
    if ct.formats and brief.format in ct.formats:
        values[f"{ct.key}_format"] = brief.format
    if ct.formats:
        values[f"{ct.key}_shots"] = brief.shots
    if ct.keywords_label:
        values[f"{ct.key}_keywords"] = brief.keywords
    for key, toggle in ct.toggles.items():
        values[f"{ct.key}_{key}"] = bool(brief.toggles.get(key, toggle.default))
    return values


def apply_brief(state, brief: Brief) -> None:
    for key, value in brief_to_state(brief).items():
        state[key] = value
