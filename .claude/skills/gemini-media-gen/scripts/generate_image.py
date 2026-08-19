#!/usr/bin/env python3
"""Generate an image with the Gemini API (Interactions API / "Nano Banana" models).

Usage:
    python generate_image.py "a red panda skateboarding in Tokyo at night" \
        --model gemini-3.1-flash-image --out image.png

    # Edit a previous generation (multi-turn):
    python generate_image.py "make the sky purple" --previous-id <interaction_id> --out image2.png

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

DEFAULT_MODEL = "gemini-3.1-flash-image"


def get_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        sys.exit(
            "No API key found. Set GEMINI_API_KEY (or GOOGLE_API_KEY) to your "
            "Google AI Studio key (https://aistudio.google.com/apikey)."
        )
    return key


def generate_image(prompt: str, model: str, previous_id: str | None) -> dict:
    body = {
        "model": model,
        "input": [{"type": "text", "text": prompt}],
    }
    if previous_id:
        body["previous_interaction_id"] = previous_id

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


def find_output_image(result: dict) -> dict | None:
    """Locate the generated image in the response.

    The docs describe a convenience `output_image` field at the top level, but
    in practice the image currently comes back nested inside
    `steps[].content[]` (the last `model_output` step), as
    `{"type": "image", "data": "<base64>", "mime_type": "image/jpeg"}`.
    Check both places so this keeps working if Google changes which one they use.
    """
    top_level = result.get("output_image")
    if top_level and top_level.get("data"):
        return top_level

    for step in reversed(result.get("steps", [])):
        for item in step.get("content", []) or []:
            if item.get("type") == "image" and item.get("data"):
                return item
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="Text description of the image to generate")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model ID (default: {DEFAULT_MODEL})")
    parser.add_argument("--out", default="output.png", help="Output file path")
    parser.add_argument(
        "--previous-id",
        default=None,
        help="interaction id of a prior generation, to edit it instead of starting fresh",
    )
    args = parser.parse_args()

    result = generate_image(args.prompt, args.model, args.previous_id)

    if result.get("status") == "failed":
        sys.exit(f"Generation failed: {result.get('errors')}")

    image = find_output_image(result)
    if not image:
        preview = json.dumps(result, indent=2)[:2000]
        sys.exit(f"No image returned. Response preview:\n{preview}")

    with open(args.out, "wb") as f:
        f.write(base64.b64decode(image["data"]))

    mime = image.get("mime_type", "unknown")
    print(f"Saved image to {args.out} (mime type: {mime})")
    print(f"interaction id (use with --previous-id to edit this image): {result.get('id')}")


if __name__ == "__main__":
    main()
