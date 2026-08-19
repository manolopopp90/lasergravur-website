#!/usr/bin/env python3
"""Generate music/audio with the Gemini API (Lyria 3 via the Interactions API).

Usage:
    python generate_music.py "upbeat lo-fi hip hop, 90 BPM, rain sounds, no vocals" \
        --model lyria-3-clip-preview --out track.mp3

    # Full song with structure/lyrics:
    python generate_music.py "acoustic folk song about autumn, [Verse] leaves are falling... [Chorus] ..." \
        --model lyria-3-pro-preview --out song.mp3

Reads the API key from GEMINI_API_KEY (falls back to GOOGLE_API_KEY).
"""
import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"

DEFAULT_MODEL = "lyria-3-clip-preview"


def get_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        sys.exit(
            "No API key found. Set GEMINI_API_KEY (or GOOGLE_API_KEY) to your "
            "Google AI Studio key (https://aistudio.google.com/apikey)."
        )
    return key


def generate_music(prompt: str, model: str) -> dict:
    body = {"model": model, "input": prompt}

    req = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "x-goog-api-key": get_api_key(),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        sys.exit(f"Gemini API error {e.code}: {detail}")


def find_output_audio(result: dict) -> dict | None:
    """Locate the generated audio in the response.

    The docs describe a convenience `output_audio` field at the top level, but
    (mirroring what image generation actually does) it may instead be nested
    inside `steps[].content[]` as `{"type": "audio", "data": "<base64>", ...}`.
    Check both so this keeps working regardless of which shape comes back.
    """
    top_level = result.get("output_audio")
    if top_level and top_level.get("data"):
        return top_level

    for step in reversed(result.get("steps", [])):
        for item in step.get("content", []) or []:
            if item.get("type") == "audio" and item.get("data"):
                return item
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "prompt",
        help="Description of the music: genre, mood, instruments, BPM, and "
        "optionally [Verse]/[Chorus]/[Bridge] tags with lyrics for lyria-3-pro-preview",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model ID (default: {DEFAULT_MODEL})")
    parser.add_argument("--out", default="output.mp3", help="Output file path")
    args = parser.parse_args()

    result = generate_music(args.prompt, args.model)

    if result.get("status") == "failed":
        sys.exit(f"Generation failed: {result.get('errors')}")

    audio = find_output_audio(result)
    if not audio:
        preview = json.dumps(result, indent=2)[:2000]
        sys.exit(f"No audio returned. Response preview:\n{preview}")

    with open(args.out, "wb") as f:
        f.write(base64.b64decode(audio["data"]))

    mime = audio.get("mime_type", "unknown")
    print(f"Saved audio to {args.out} (mime type: {mime})")


if __name__ == "__main__":
    main()
