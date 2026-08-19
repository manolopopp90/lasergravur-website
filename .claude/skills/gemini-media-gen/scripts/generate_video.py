#!/usr/bin/env python3
"""Generate a video with the Gemini API (Veo, via the async predictLongRunning endpoint).

Video generation is asynchronous: this script submits the job, then polls the
operation until it's done (usually 1-6 minutes), then downloads the result.

Usage:
    python generate_video.py "a drone shot flying over a misty mountain forest at sunrise" \
        --out video.mp4

    # Image-to-video (animate a still image):
    python generate_video.py "the character waves at the camera" \
        --image portrait.png --out video.mp4

Reads the API key from GEMINI_API_KEY (falls back to GOOGLE_API_KEY).
"""
import argparse
import base64
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "veo-3.1-generate-preview"


def get_api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        sys.exit(
            "No API key found. Set GEMINI_API_KEY (or GOOGLE_API_KEY) to your "
            "Google AI Studio key (https://aistudio.google.com/apikey)."
        )
    return key


def _request(url: str, body: dict | None, method: str = "POST") -> dict:
    headers = {"x-goog-api-key": get_api_key()}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        sys.exit(f"Gemini API error {e.code}: {detail}")


def start_generation(prompt: str, model: str, image_path: str | None,
                      aspect_ratio: str, resolution: str, duration: str) -> dict:
    instance = {"prompt": prompt}
    if image_path:
        mime_type = mimetypes.guess_type(image_path)[0] or "image/png"
        with open(image_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        instance["image"] = {"bytesBase64Encoded": b64, "mimeType": mime_type}
        # 1080p/4k and reference/first-frame images require an 8s duration.
        duration = "8"

    body = {
        "instances": [instance],
        "parameters": {
            "aspectRatio": aspect_ratio,
            "resolution": resolution,
            # The API wants this as a JSON number, not a string, despite what
            # some docs examples show - a string here gets a 400 INVALID_ARGUMENT.
            "durationSeconds": int(duration),
        },
    }
    url = f"{BASE_URL}/models/{model}:predictLongRunning"
    return _request(url, body)


def poll_until_done(operation_name: str, interval: int, timeout: int) -> dict:
    waited = 0
    while waited <= timeout:
        status = _request(f"{BASE_URL}/{operation_name}", body=None, method="GET")
        if status.get("done"):
            return status
        print(f"  ...still generating ({waited}s elapsed)")
        time.sleep(interval)
        waited += interval
    sys.exit(f"Timed out after {timeout}s waiting for video generation to finish.")


def download_video(video_uri: str, out_path: str) -> None:
    req = urllib.request.Request(video_uri, headers={"x-goog-api-key": get_api_key()})
    try:
        with urllib.request.urlopen(req) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"Failed to download video ({e.code}): {e.read().decode('utf-8', errors='replace')}")
    with open(out_path, "wb") as f:
        f.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="Description of the video scene/action")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model ID (default: {DEFAULT_MODEL})")
    parser.add_argument("--out", default="output.mp4", help="Output file path")
    parser.add_argument("--image", default=None, help="Path to a still image, for image-to-video")
    parser.add_argument("--aspect-ratio", default="16:9", choices=["16:9", "9:16"])
    parser.add_argument("--resolution", default="720p", choices=["720p", "1080p", "4k"])
    parser.add_argument("--duration", default="8", choices=["4", "6", "8"],
                         help="Seconds; 1080p/4k or --image require 8")
    parser.add_argument("--poll-interval", type=int, default=10, help="Seconds between status checks")
    parser.add_argument("--timeout", type=int, default=600, help="Max seconds to wait for completion")
    args = parser.parse_args()

    print("Submitting video generation job...")
    op = start_generation(
        args.prompt, args.model, args.image, args.aspect_ratio, args.resolution, args.duration
    )
    op_name = op.get("name")
    if not op_name:
        sys.exit(f"Unexpected response, no operation name:\n{json.dumps(op, indent=2)}")

    print(f"Job started ({op_name}). Polling for completion...")
    result = poll_until_done(op_name, args.poll_interval, args.timeout)

    if "error" in result:
        sys.exit(f"Generation failed: {result['error']}")

    try:
        samples = result["response"]["generateVideoResponse"]["generatedSamples"]
        video_uri = samples[0]["video"]["uri"]
    except (KeyError, IndexError):
        sys.exit(f"Could not find generated video in response:\n{json.dumps(result, indent=2)}")

    print(f"Downloading video from {video_uri} ...")
    download_video(video_uri, args.out)
    print(f"Saved video to {args.out}")


if __name__ == "__main__":
    main()
