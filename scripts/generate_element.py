#!/usr/bin/env python3
"""Generate or edit SINGLE ISOLATED collage elements via an OpenAI-compatible Images API.

Policy: Never generate a complete video cover with baked text.
Use this helper only after pre-flight confirmation of API base URL, auth env var, model, and prompt.

Capabilities (GPT-Image-2.6 / compatible endpoints, all optional):
  - text-to-image:              POST <base>/images/generations
  - reference-photo editing:    POST <base>/images/edits  (--image, repeatable, up to 16)
  - local mask / annotation:    --mask (inpaint mask) or --markup (transparent PNG markup overlay,
                                GPT-Image 2.5/2.6; mutually exclusive)
  - multi-turn consistency:     --encrypted-edit-state (with the previous image first) or
                                --previous-request-id / --store (stored edits, project-dependent)
  - native transparent cutout:  --background transparent --output-format png|webp
  - output formats:             png / webp / jpeg / gif / svg
                                (SVG requires n=1 and SVG author access; see docs)
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

MAX_IMAGES = 16
MAX_PROMPT_CHARS = 32000

ISOLATION_SUFFIX = (
    "Single isolated object centered with generous margin on a plain flat uniform matte solid "
    "neutral light-gray background (#d8d8d8). No text, no letters, no watermark, no frame, "
    "no collage layout, no drop shadow, clean silhouette for cutout."
)

EXT_BY_FORMAT = {"png": ".png", "webp": ".webp", "jpeg": ".jpg", "gif": ".gif", "svg": ".svg"}


def die(msg: str) -> None:
    print(f"[ERROR] {msg}", file=sys.stderr)
    sys.exit(1)


def mask_key(key: str) -> str:
    if not key:
        return "(missing)"
    if len(key) <= 8:
        return "***"
    return f"{key[:3]}***{key[-4:]}"


def resolve_image_ref(ref: str, label: str) -> str:
    """Return a URL/data URL accepted by the Images API for a local path, URL, or data URL."""
    r = ref.strip()
    if r.startswith(("http://", "https://", "data:")):
        return r
    p = Path(r)
    if not p.is_file():
        die(f"{label} file not found: {r}")
    raw = p.read_bytes()
    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    if mime == "image/jpg":
        mime = "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def sanitize_payload(obj):
    """Shorten inline base64 so --dry-run and meta.json stay readable."""
    if isinstance(obj, dict):
        return {k: sanitize_payload(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_payload(v) for v in obj]
    if isinstance(obj, str) and obj.startswith("data:") and ";base64," in obj:
        head, b64 = obj.split(";base64,", 1)
        return f"{head};base64,<{len(b64)} chars>"
    return obj


def plan_outputs(out: str, fmt: str, n: int) -> list[Path]:
    base = Path(out)
    expected = EXT_BY_FORMAT[fmt]
    cur = base.suffix.lower()
    suffix_ok = (cur == expected) or (fmt == "jpeg" and cur in (".jpg", ".jpeg"))
    if not suffix_ok:
        fixed = base.with_suffix(expected)
        print(f"[WARN] --out suffix {base.suffix!r} does not match --output-format {fmt}; using {fixed}")
        base = fixed
    if n <= 1:
        return [base]
    return [base.with_name(f"{base.stem}_{i}{base.suffix}") for i in range(1, n + 1)]


def validate_size(size: str) -> None:
    """Warn (not fail) when a custom size falls outside documented GPT-Image 2.5/2.6 limits."""
    if size == "auto":
        return
    m = re.fullmatch(r"(\d+)x(\d+)", size)
    if not m:
        die(f"--size must be 'auto' or WIDTHxHEIGHT (e.g. 1024x1024); got {size!r}")
    w, h = int(m.group(1)), int(m.group(2))
    problems = []
    if w % 16 or h % 16:
        problems.append("edges must be multiples of 16")
    if w > 3840 or h > 3840:
        problems.append("each edge must be <= 3840")
    ratio = w / h
    if not (1 / 3 <= ratio <= 3):
        problems.append("aspect ratio must be between 1:3 and 3:1")
    pixels = w * h
    if not (655_360 <= pixels <= 8_294_400):
        problems.append("total pixels must be within 655,360..8,294,400")
    if problems:
        print(f"[WARN] size {size} is outside GPT-Image 2.5/2.6 documented limits: {'; '.join(problems)}")
        print("       (continuing — some gateways/models accept other sizes)")


def validate_args(args) -> str:
    """Validate cross-option constraints; return resolved mode ('generate' | 'edit')."""
    if args.n < 1 or args.n > 10:
        die("--n must be between 1 and 10")
    if len(args.images) > MAX_IMAGES:
        die(f"at most {MAX_IMAGES} --image inputs are supported")
    if args.mask and args.markup:
        die("--mask and --markup are mutually exclusive")
    if args.output_compression is not None and not (0 <= args.output_compression <= 100):
        die("--output-compression must be within 0..100")
    if args.background == "transparent" and args.output_format not in ("png", "webp"):
        die("--background transparent requires --output-format png or webp (API constraint)")
    if args.output_format == "svg":
        if args.n != 1:
            die("SVG output requires --n 1 (API constraint)")
        if args.output_compression is not None:
            die("SVG output does not support --output-compression")
    if args.output_format != "svg" and (args.svg_model or args.svg_reasoning):
        die("--svg-model / --svg-reasoning require --output-format svg")
    if args.frame_count is not None or args.frame_duration_ms is not None:
        if args.output_format != "gif":
            die("--frame-count / --frame-duration-ms are only valid with --output-format gif")
    if args.frame_count is not None and not (2 <= args.frame_count <= 16):
        die("--frame-count must be between 2 and 16")
    if args.frame_duration_ms is not None and args.frame_duration_ms < 20:
        die("--frame-duration-ms must be >= 20")
    if args.output_format == "gif":
        if args.mask:
            die("GIF output does not support --mask (API constraint)")
        if args.output_compression is not None:
            die("GIF output does not support --output-compression (API constraint)")

    edit_only_signals = bool(
        args.images or args.mask or args.markup or args.previous_request_id
        or args.encrypted_edit_state or args.store
    )
    if args.mode == "auto":
        mode = "edit" if edit_only_signals else "generate"
    else:
        mode = args.mode
        if mode == "generate" and edit_only_signals:
            die("--mode generate cannot be combined with edit options "
                "(--image/--mask/--markup/--previous-request-id/--encrypted-edit-state/--store)")

    if mode == "edit":
        if not args.images and not args.previous_request_id:
            die("edit mode requires at least one --image (or --previous-request-id to reuse a stored edit)")
        if args.encrypted_edit_state and not args.images:
            die("--encrypted-edit-state requires the latest image passed first via --image")
    validate_size(args.size if args.size is not None else ("auto" if mode == "edit" else "1024x1024"))
    return mode


def build_payload(args, mode: str, prompt: str) -> dict:
    payload: dict = {"model": args.model, "prompt": prompt}

    if mode == "edit":
        if args.images:
            payload["images"] = [
                {"image_url": resolve_image_ref(x, "--image")} for x in args.images
            ]
        if args.mask:
            payload["mask"] = {"image_url": resolve_image_ref(args.mask, "--mask")}
        if args.markup:
            payload["markup"] = {"image_url": resolve_image_ref(args.markup, "--markup")}
        if args.previous_request_id:
            payload["previous_request_id"] = args.previous_request_id
        if args.encrypted_edit_state:
            payload["encrypted_edit_state"] = args.encrypted_edit_state
        if args.store:
            payload["store"] = True

    size = args.size if args.size is not None else ("auto" if mode == "edit" else "1024x1024")
    payload["size"] = size
    payload["n"] = args.n

    # Omit API defaults so minimal requests stay compatible with older gateways.
    if args.output_format != "png":
        payload["output_format"] = args.output_format
    if args.output_compression is not None:
        payload["output_compression"] = args.output_compression
    if args.background != "auto":
        payload["background"] = args.background
    if args.quality:
        payload["quality"] = args.quality
    if args.complexity:
        payload["complexity"] = args.complexity
    if args.moderation:
        payload["moderation"] = args.moderation
    if args.safety_identifier:
        payload["safety_identifier"] = args.safety_identifier
    if args.frame_count is not None:
        payload["frame_count"] = args.frame_count
    if args.frame_duration_ms is not None:
        payload["frame_duration_ms"] = args.frame_duration_ms
    if args.svg_model or args.svg_reasoning:
        svg: dict = {}
        if args.svg_model:
            svg["model"] = args.svg_model
        if args.svg_reasoning:
            svg["reasoning"] = args.svg_reasoning
        payload["svg"] = svg
    return payload


def fetch_item_bytes(item: dict) -> bytes:
    if item.get("b64_json"):
        try:
            return base64.b64decode(item["b64_json"])
        except Exception as e:
            die(f"failed to decode b64_json: {e}")
    if item.get("url"):
        req = urllib.request.Request(item["url"], headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.read()
        except Exception as e:
            die(f"failed to download result url: {e}")
    die(f"response item has neither 'b64_json' nor 'url': {str(item)[:300]}")
    return b""


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate or edit a single isolated cover element via an OpenAI-compatible Images API."
    )
    parser.add_argument("--base-url", required=True, help="API base URL, e.g. https://api.openai.com/v1")
    parser.add_argument("--api-key-env", default="IMAGE_API_KEY", help="Environment variable holding the API key.")
    parser.add_argument("--model", required=True, help="Image model ID, e.g. gpt-image-2.6-flare / gpt-image-2.6-sunburst.")
    parser.add_argument("--prompt", required=True, help="Subject description or edit instruction (no whole-cover text).")
    parser.add_argument("--mode", choices=["auto", "generate", "edit"], default="auto",
                        help="auto = edit when any edit option is given, else generate.")
    parser.add_argument("--size", default=None,
                        help="Output size: auto or WIDTHxHEIGHT (e.g. 1024x1024, 1536x864). "
                             "Default: 1024x1024 for generate, auto for edit.")
    parser.add_argument("--out", required=True, help="Output file path (extension is adjusted to match the format).")
    parser.add_argument("--meta-out", default=None, help="Where to write response metadata JSON (default: next to --out).")
    parser.add_argument("--auto-append-isolation", action="store_true",
                        help="Append plain-matte-bg / single-object / no-text guardrails to the prompt.")
    parser.add_argument("--timeout", type=int, default=180, help="HTTP timeout in seconds.")

    # Edit-mode inputs (GPT-Image 2.5/2.6 Images API)
    parser.add_argument("--image", dest="images", action="append", default=[],
                        help="Reference photo for edit mode: local path, http(s) URL, or data URL. Repeatable; max 16.")
    parser.add_argument("--mask", default=None, help="Inpainting mask image (local path / URL / data URL). Cannot combine with --markup.")
    parser.add_argument("--markup", default=None,
                        help="Transparent PNG annotation overlay on the first image (GPT-Image 2.5/2.6). Cannot combine with --mask.")
    parser.add_argument("--previous-request-id", default=None,
                        help="Continue a stored edit (x-request-id of a prior stored edit); omit --image to reuse stored images.")
    parser.add_argument("--encrypted-edit-state", default=None,
                        help="Edit state from a previous response; pass that same image first via --image.")
    parser.add_argument("--store", action="store_true", help="Save this edit for use with --previous-request-id (project-dependent).")

    # Output / model controls
    parser.add_argument("--n", type=int, default=1, help="Number of images, 1-10 (default 1).")
    parser.add_argument("--output-format", choices=["png", "webp", "jpeg", "gif", "svg"], default="png")
    parser.add_argument("--output-compression", type=int, default=None, help="0-100 for webp/jpeg output only.")
    parser.add_argument("--background", choices=["auto", "transparent", "opaque"], default="auto",
                        help="transparent requires png/webp output and a model that supports it (GPT-Image 2.6).")
    parser.add_argument("--quality", choices=["auto", "low", "medium", "high", "xhigh", "max"], default=None)
    parser.add_argument("--complexity", choices=["low", "medium", "high"], default=None,
                        help="Planning effort (GPT-Image 2.6; default high when omitted).")
    parser.add_argument("--moderation", choices=["auto", "low"], default=None)
    parser.add_argument("--safety-identifier", default=None, help="Stable, hashed end-user identifier (<=128 chars).")
    parser.add_argument("--frame-count", type=int, default=None, help="GIF frames, 2-16 (only with --output-format gif).")
    parser.add_argument("--frame-duration-ms", type=int, default=None, help="GIF per-frame delay in ms, >=20.")
    parser.add_argument("--svg-model", default=None,
                        help="SVG author model when SVG model selection is enabled (requires --output-format svg).")
    parser.add_argument("--svg-reasoning", choices=["none", "minimal", "low", "medium", "high", "xhigh", "max"],
                        default=None, help="SVG author reasoning effort (requires --output-format svg).")
    parser.add_argument("--dry-run", action="store_true", help="Print sanitized request JSON without calling the API.")
    args = parser.parse_args()

    prompt = args.prompt.strip()
    if not prompt:
        die("--prompt must not be empty")
    if args.auto_append_isolation:
        prompt = f"{prompt}. {ISOLATION_SUFFIX}"
    if len(prompt) > MAX_PROMPT_CHARS:
        die(f"prompt is {len(prompt)} chars; the API maximum is {MAX_PROMPT_CHARS}")

    mode = validate_args(args)
    endpoint = args.base_url.rstrip("/") + ("/images/edits" if mode == "edit" else "/images/generations")
    payload = build_payload(args, mode, prompt)

    out_paths = plan_outputs(args.out, args.output_format, args.n)
    if args.meta_out:
        meta_path = Path(args.meta_out)
    elif len(out_paths) == 1:
        meta_path = out_paths[0].with_suffix(".meta.json")
    else:
        stem = out_paths[0].stem.rsplit("_", 1)[0]
        meta_path = out_paths[0].with_name(stem + ".meta.json")

    api_key = os.environ.get(args.api_key_env, "")
    print("=== AI Element Generation Pre-Flight ===")
    print(f"Endpoint : {endpoint}")
    print(f"Mode     : {mode}")
    print(f"Auth env : {args.api_key_env} ({mask_key(api_key)})")
    print(f"Output(s): {', '.join(str(p) for p in out_paths)}")
    print(f"Meta     : {meta_path}")
    print(f"Payload  : {json.dumps(sanitize_payload(payload), ensure_ascii=False, indent=2)}")

    if args.dry_run:
        print("[DRY-RUN] No network request was sent.")
        return

    if not api_key:
        die(f"Environment variable '{args.api_key_env}' is not set.")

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
        body = e.read().decode("utf-8", errors="replace")[:800]
        die(f"HTTP {e.code}: {body}")
    except Exception as e:
        die(f"Request failed: {e}")

    data = json.loads(raw)
    items = data.get("data") or []
    if not items:
        die(f"Unexpected API response (missing 'data'): {raw[:400]}")
    if len(items) < len(out_paths):
        print(f"[WARN] requested n={len(out_paths)} but API returned {len(items)} image(s).")

    outputs = []
    for item, path in zip(items, out_paths):
        img_bytes = fetch_item_bytes(item)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(img_bytes)
        if args.output_format == "svg":
            head = img_bytes[:200].lstrip()
            if not head.startswith((b"<", b"<?xml")):
                print(f"[WARN] {path} does not look like SVG text — check the gateway's SVG passthrough.")
        outputs.append({"path": str(path), "bytes": len(img_bytes)})
        print(f"Saved element -> {path} ({len(img_bytes) / 1024:.1f} KB)")

    meta = {
        "endpoint": endpoint,
        "mode": mode,
        "request": sanitize_payload(payload),
        "response": {k: v for k, v in data.items() if k != "data"},
        "items": [{k: v for k, v in it.items() if k not in ("b64_json", "url")} for it in items],
        "outputs": outputs,
    }
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved meta    -> {meta_path}")

    # Next-step hints
    if args.output_format == "png" and args.background == "transparent":
        print("Next step: transparent PNG — no cutout needed; inspect edges and reference it in recipe.json.")
    elif args.output_format == "svg":
        print("Note: SVG is authored from a reference bitmap; glyphs/text are not guaranteed to stay editable. "
              "Keep cover titles in compose_zine_cover.py.")
    elif args.output_format == "gif":
        fc = args.frame_count if args.frame_count is not None else 9
        print(f"Note: animated GIF saved ({fc} frames). Not a cover deliverable — decorative/sticker use.")
    else:
        first = out_paths[0]
        print(f"Next step: run cutout_subject.py --mode solid_bg --input \"{first}\" "
              f"--output \"{first.with_name(first.stem + '_cut.png')}\"")
    for it in items:
        if it.get("encrypted_edit_state"):
            print("Tip: this response returned encrypted_edit_state — pass this image first via --image plus "
                  "--encrypted-edit-state <state> for a consistent next edit.")
            break


if __name__ == "__main__":
    main()
