#!/usr/bin/env python3
"""Endpoint-agnostic CLI helper for generating SINGLE ISOLATED collage elements via diffusion APIs.

Policy: Never generate a complete video cover with baked text.
Use this helper only after pre-flight confirmation of API base URL, auth env var, model, and prompt.
"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


ISOLATION_SUFFIX = (
    "Single isolated object centered with generous margin on a plain flat uniform matte solid "
    "neutral light-gray background (#d8d8d8). No text, no letters, no watermark, no frame, "
    "no collage layout, no drop shadow, clean silhouette for cutout."
)


def mask_key(key: str) -> str:
    if not key:
        return "(missing)"
    if len(key) <= 8:
        return "***"
    return f"{key[:3]}***{key[-4:]}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a single isolated cover element via an OpenAI-compatible image API.")
    parser.add_argument("--base-url", required=True, help="API base URL, e.g. https://example.com/v1")
    parser.add_argument("--api-key-env", default="IMAGE_API_KEY", help="Environment variable holding the API key.")
    parser.add_argument("--model", required=True, help="Image generation model ID.")
    parser.add_argument("--prompt", required=True, help="Subject description (single element, no cover text).")
    parser.add_argument("--size", default="1024x1024", help="Output resolution, e.g. 1024x1024.")
    parser.add_argument("--out", required=True, help="Output PNG path.")
    parser.add_argument("--auto-append-isolation", action="store_true", help="Append plain matte bg / single-object / no-text guardrails.")
    parser.add_argument("--dry-run", action="store_true", help="Print sanitized request JSON without calling the API.")
    parser.add_argument("--timeout", type=int, default=120, help="HTTP timeout in seconds.")
    args = parser.parse_args()

    prompt = args.prompt.strip()
    if args.auto_append_isolation:
        prompt = f"{prompt}. {ISOLATION_SUFFIX}"

    endpoint = args.base_url.rstrip("/") + "/images/generations"
    payload = {
        "model": args.model,
        "prompt": prompt,
        "size": args.size,
        "n": 1,
    }

    api_key = os.environ.get(args.api_key_env, "")
    print("=== AI Element Generation Pre-Flight ===")
    print(f"Endpoint : {endpoint}")
    print(f"Auth env : {args.api_key_env} ({mask_key(api_key)})")
    print(f"Output   : {args.out}")
    print(f"Payload  : {json.dumps(payload, ensure_ascii=False, indent=2)}")

    if args.dry_run:
        print("[DRY-RUN] No network request was sent.")
        return

    if not api_key:
        print(f"[ERROR] Environment variable '{args.api_key_env}' is not set.", file=sys.stderr)
        sys.exit(1)

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=args.timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        print(f"[ERROR] HTTP {e.code}: {body}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"[ERROR] Request failed: {e}", file=sys.stderr)
        sys.exit(1)

    data = json.loads(raw)
    items = data.get("data") or []
    if not items:
        print(f"[ERROR] Unexpected API response (missing 'data'): {raw[:400]}", file=sys.stderr)
        sys.exit(1)

    first = items[0]
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if first.get("b64_json"):
        img_bytes = base64.b64decode(first["b64_json"])
    elif first.get("url"):
        img_req = urllib.request.Request(first["url"], headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(img_req, timeout=60) as img_resp:
            img_bytes = img_resp.read()
    else:
        print(f"[ERROR] Item has neither 'b64_json' nor 'url': {str(first)[:300]}", file=sys.stderr)
        sys.exit(1)

    out_path.write_bytes(img_bytes)
    print(f"Saved element -> {out_path} ({len(img_bytes) / 1024:.1f} KB)")
    print(f"Next step: run cutout_subject.py --mode solid_bg --input \"{out_path}\" --output \"{out_path.with_name(out_path.stem + '_cut.png')}\"")


if __name__ == "__main__":
    main()
