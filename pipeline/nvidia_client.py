"""NVIDIA NIM client (OpenAI-compatible chat completions API).

Used for step 1 of the pipeline (writing the script) and step 3
(planning the stickman storyboard). The API key is the one the user
saved in the Settings tab; the workflow-level NVIDIA_API_KEY secret is
only a fallback.
"""

import json
import time

import requests

BASE_URL = "https://integrate.api.nvidia.com/v1"
WORDS_PER_SECOND = 2.5  # average narration pace used to size scripts


def chat(api_key, model, system, user, max_tokens=2048, temperature=0.7):
    # The shared NVIDIA endpoint is sometimes slow to answer, and a
    # single read timeout used to kill the whole job (the first
    # storyboard call timed out after 300 seconds on 29 Nov 2026).
    # Retry transport failures (timeouts, dropped connections) a few
    # times before giving up; HTTP errors such as a retired model
    # (410) are permanent and still fail at once.
    last_exc = None
    resp = None
    for attempt in range(3):
        try:
            resp = requests.post(
                f"{BASE_URL}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
                timeout=300,
            )
            break
        except (requests.exceptions.Timeout,
                requests.exceptions.ConnectionError) as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(15 * (attempt + 1))
    if resp is None:
        raise last_exc
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices") or []
    choice = choices[0] if choices else {}
    message = choice.get("message") or {}
    # Some current models return the visible reply in "content", others
    # leave it empty and put text in "reasoning_content"; a missing or
    # null content used to crash here with
    # "'NoneType' object has no attribute 'strip'".
    raw_content = message.get("content")
    if isinstance(raw_content, list):
        # Some providers return content as a list of text parts.
        parts = []
        for part in raw_content:
            if isinstance(part, dict):
                parts.append(part.get("text") or part.get("content") or "")
            elif isinstance(part, str):
                parts.append(part)
        raw_content = "".join(parts)
    content = raw_content or message.get("reasoning_content") or ""
    content = content.strip()
    if not content:
        raise RuntimeError(
            f"NVIDIA model {model} returned an empty reply "
            f"(finish_reason={choice.get('finish_reason')}).")
    return content


def write_script(api_key, model, title, duration_sec):
    """Write a narration script for `title`, sized to `duration_sec`."""
    target_words = max(40, int(duration_sec * WORDS_PER_SECOND))
    system = (
        "You are the scriptwriter for a stickman animation studio. "
        "You write short, lively narration scripts that a single stick "
        "figure acts out. Plain spoken words only: no stage directions, "
        "no headings, no markdown."
    )
    user = (
        f"Write the narration script for a stickman video titled "
        f"\"{title}\". It must run about {duration_sec} seconds when read "
        f"aloud, so write about {target_words} words. Open with a hook in "
        f"the first sentence, tell a complete little story or explanation, "
        f"and end with a memorable closing line."
    )
    return chat(api_key, model, system, user,
                max_tokens=max(1024, target_words * 4))


def plan_storyboard(api_key, model, title, script, duration_sec):
    """Plan a stickman storyboard for the script, Opuscar style.

    Returns a list of scenes:
      {caption, pose, prop, seconds}
    pose is one of: stand, walk, run, jump, sit, point, wave, think,
    celebrate, fall. prop is a short noun or "".
    """
    system = (
        "You are the storyboard artist for a stickman animation studio, "
        "working in the Opuscar approach: one stick figure, a plain cream "
        "paper background, ink lines, one red-orange accent, and a short "
        "caption under each scene. You answer with JSON only."
    )
    user = (
        f"Title: \"{title}\"\nTotal duration: {duration_sec} seconds.\n"
        f"Narration script:\n{script}\n\n"
        "Break the story into scenes of 3 to 6 seconds each that together "
        "cover the whole duration. For each scene give: caption (at most "
        "8 words shown on screen), pose (one of stand, walk, run, jump, "
        "sit, point, wave, think, celebrate, fall), prop (one simple "
        "object the figure interacts with, or an empty string), seconds. "
        "Answer with a JSON array of objects only, no other text."
    )
    raw = chat(api_key, model, system, user, max_tokens=2048,
               temperature=0.4)
    start = raw.find("[")
    end = raw.rfind("]")
    if start == -1 or end == -1:
        raise RuntimeError("Storyboard reply was not JSON: " + raw[:200])
    scenes = json.loads(raw[start:end + 1])
    valid_poses = {"stand", "walk", "run", "jump", "sit", "point",
                   "wave", "think", "celebrate", "fall"}
    cleaned = []
    for s in scenes:
        cleaned.append({
            "caption": str(s.get("caption", ""))[:60],
            "pose": s.get("pose") if s.get("pose") in valid_poses else "stand",
            "prop": str(s.get("prop", ""))[:30],
            "seconds": max(2, min(8, float(s.get("seconds", 4)))),
        })
    if not cleaned:
        raise RuntimeError("Storyboard came back empty.")
    return cleaned
