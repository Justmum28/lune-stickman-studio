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


def chat(api_key, model, system, user, max_tokens=2048, temperature=0.7,
         timeout=300, max_attempts=3):
    # The shared NVIDIA endpoint is sometimes slow to answer, and a
    # single read timeout used to kill the whole job (the first
    # storyboard call timed out after 300 seconds on 29 Nov 2026).
    # Retry transient failures a few times before giving up: transport
    # failures (timeouts, dropped connections) and server-side HTTP
    # errors (5xx, e.g. a 504 gateway timeout from the shared endpoint).
    # Permanent HTTP errors such as a retired model (410) or a bad key
    # (401) still fail at once.
    last_exc = None
    resp = None
    for attempt in range(max_attempts):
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
                timeout=timeout,
            )
        except (requests.exceptions.Timeout,
                requests.exceptions.ConnectionError) as exc:
            last_exc = exc
            resp = None
            if attempt < max_attempts - 1:
                time.sleep(15 * (attempt + 1))
            continue
        if resp.status_code >= 500 and attempt < max_attempts - 1:
            last_exc = RuntimeError(
                f"NVIDIA endpoint returned HTTP {resp.status_code}.")
            resp = None
            time.sleep(15 * (attempt + 1))
            continue
        break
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


def _trim_to_words(text, max_words):
    """Trim narration to at most `max_words`, ending at a sentence
    boundary when one falls in the last part of the trimmed text."""
    words = text.split()
    if len(words) <= max_words:
        return text
    trimmed = " ".join(words[:max_words])
    cut = max(trimmed.rfind(". "), trimmed.rfind("! "),
              trimmed.rfind("? "))
    if cut > len(trimmed) * 0.6:
        return trimmed[:cut + 1].strip()
    return trimmed.strip()


def write_script(api_key, model, title, duration_sec):
    """Write a narration script for `title`, sized to `duration_sec`.

    The word budget is enforced in code, not just requested in the
    prompt: on 29 Nov 2026 the model ignored a 75-word target for a
    30-second job and returned roughly 750 words, which produced a
    five-minute voiceover and overloaded every later stage. If the
    first draft runs long, ask once more with a hard cap, then trim at
    a sentence boundary as the final guarantee.
    """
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
    script = chat(api_key, model, system, user,
                  max_tokens=max(1024, target_words * 4))
    if len(script.split()) > target_words * 1.5:
        strict_user = (
            user + f"\n\nHard limit: your reply must be at most "
            f"{target_words} words long. Count the words as you write "
            f"and stop at {target_words} words."
        )
        script = chat(api_key, model, system, strict_user,
                      max_tokens=max(1024, target_words * 4))
    return _trim_to_words(script, int(target_words * 1.25))


def _extract_scenes(raw):
    """Pull the scene list out of a model reply, or return None.

    The reply may be wrapped in code fences or carry prose around the
    JSON array; both are fine as long as an array is actually there.
    """
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        scenes = json.loads(text[start:end + 1])
    except (ValueError, TypeError):
        return None
    return scenes if isinstance(scenes, list) else None


def _fallback_storyboard(script, duration_sec):
    """Build a simple storyboard in code from the script's sentences.

    Last resort, used only when the model will not return JSON after
    two attempts (on 29 Nov 2026 both test jobs died at this step
    because the model replied with prose that restated the task
    instead of the JSON array). A plain storyboard that lets the video
    finish beats a failed job.
    """
    import re

    sentences = [s.strip() for s in
                 re.split(r"(?<=[.!?])\s+", script) if s.strip()]
    if not sentences:
        sentences = [script.strip() or "A stickman story."]
    poses = ["stand", "walk", "point", "wave", "think", "jump",
             "celebrate", "run", "sit", "fall"]
    per_scene = max(3.0, min(6.0, duration_sec / max(1, len(sentences))))
    scenes = []
    for i, sentence in enumerate(sentences):
        words = sentence.split()
        caption = " ".join(words[:8])
        scenes.append({
            "caption": caption,
            "pose": poses[i % len(poses)],
            "prop": "",
            "seconds": per_scene,
        })
    return scenes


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
        "Answer with a JSON array of objects only, no other text. "
        "Do not explain anything and do not restate this task. Start "
        "your reply with [ and end it with ]. Example of the exact "
        "format: [{\"caption\": \"A new day begins\", \"pose\": \"wave\", "
        "\"prop\": \"sun\", \"seconds\": 4}]"
    )
    # The storyboard model is the slow step: on 29 Nov 2026 the
    # debugged run failed here because the model did not answer
    # within 300 seconds, three times in a row. Keep the attempts
    # short and, if the model still does not deliver, build the
    # storyboard from the script instead of letting the job die: a
    # plain storyboard that lets the video finish beats a failed job.
    scenes = None
    try:
        raw = chat(api_key, model, system, user, max_tokens=4096,
                   temperature=0.4, timeout=180, max_attempts=2)
        scenes = _extract_scenes(raw)
    except Exception as exc:
        print(f"Storyboard call failed ({exc}); "
              "falling back to a script-based storyboard.")
    if scenes is None:
        # The model answered in prose instead of JSON (seen with the
        # current model on 29 Nov 2026). Ask once more, harder.
        strict_user = (
            user + "\n\nYour previous reply was not valid JSON. Reply "
            "with the JSON array only: no words before or after it, no "
            "explanation, no markdown fences."
        )
        try:
            raw = chat(api_key, model, system, strict_user,
                       max_tokens=4096, temperature=0.2,
                       timeout=180, max_attempts=2)
            scenes = _extract_scenes(raw)
        except Exception as exc:
            print(f"Storyboard retry failed ({exc}); "
                  "falling back to a script-based storyboard.")
    if scenes is None:
        print("Storyboard model did not return usable JSON; "
              "building a simple storyboard from the script instead.")
        scenes = _fallback_storyboard(script, duration_sec)
    valid_poses = {"stand", "walk", "run", "jump", "sit", "point",
                   "wave", "think", "celebrate", "fall"}
    cleaned = []
    for s in scenes:
        if not isinstance(s, dict):
            continue
        try:
            seconds = float(s.get("seconds", 4))
        except (TypeError, ValueError):
            seconds = 4
        cleaned.append({
            "caption": str(s.get("caption", ""))[:60],
            "pose": s.get("pose") if s.get("pose") in valid_poses else "stand",
            "prop": str(s.get("prop", ""))[:30],
            "seconds": max(2, min(8, seconds)),
        })
    if not cleaned:
        cleaned = _fallback_storyboard(script, duration_sec)
    return cleaned
