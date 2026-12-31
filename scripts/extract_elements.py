#!/usr/bin/env python3
"""Extract chapters, contact sheets, and clean cropped clips from a video file."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def run_ffprobe_json(video_path: str) -> dict:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-show_chapters",
        "-print_format", "json",
        video_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {res.stderr}")
    return json.loads(res.stdout)


def extract_frame(video_path: str, timestamp: float, out_path: Path) -> bool:
    cmd = [
        "ffmpeg",
        "-y",
        "-ss", str(timestamp),
        "-i", video_path,
        "-frames:v", "1",
        str(out_path),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return res.returncode == 0 and out_path.exists()


def build_contact_sheet(video_path: str, times: list[float], out_dir: Path, cols: int = 5,
                        thumb_w: int = 384) -> Path:
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    thumbs = []
    for t in times:
        t_label = f"{t:.0f}" if float(t).is_integer() else f"{t:.1f}"
        fp = frames_dir / f"t_{t_label}s.png"
        if extract_frame(video_path, t, fp):
            im = Image.open(fp).convert("RGB")
            # Preserve the frame's aspect ratio (portrait video no longer squashed).
            th = max(1, int(round(thumb_w * im.height / im.width)))
            im = im.resize((thumb_w, th), Image.Resampling.LANCZOS)
            d = ImageDraw.Draw(im)
            mm, ss = divmod(int(round(t)), 60)
            d.rectangle([0, 0, 108, 22], fill=(0, 0, 0))
            d.text((6, 4), f"{t_label}s ({mm:02d}:{ss:02d})", fill=(255, 228, 70))
            thumbs.append(im)
    if not thumbs:
        raise RuntimeError("No frames were extracted.")
    row_h = max(t.height for t in thumbs)
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * thumb_w, rows * row_h), (20, 20, 24))
    for i, im in enumerate(thumbs):
        sheet.paste(im, ((i % cols) * thumb_w, (i // cols) * row_h))
    sheet_path = out_dir / "contact_sheet.jpg"
    sheet.save(sheet_path, quality=90)
    return sheet_path


def extract_clips(video_path: str, clips_json: Path, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    specs = json.loads(clips_json.read_text(encoding="utf-8"))
    if isinstance(specs, dict) and "clips" in specs:
        specs = specs["clips"]
    saved = []
    tmp_dir = out_dir / "_tmp_frames"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    for item in specs:
        name = item["name"]
        t = float(item["time"])
        crop = item.get("crop")  # [x0, y0, x1, y1]
        fp = tmp_dir / f"{name}.png"
        if not extract_frame(video_path, t, fp):
            print(f"[WARN] failed extracting t={t}s for {name}", file=sys.stderr)
            continue
        im = Image.open(fp).convert("RGB")
        if crop:
            x0, y0, x1, y1 = [int(v) for v in crop]
            im = im.crop((x0, y0, x1, y1))
        dst = out_dir / f"{name}.png"
        im.save(dst)
        saved.append(dst)
        print(f"Saved clip: {dst} ({im.width}x{im.height})")
    return saved


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract chapters, contact sheet, and cropped clips from a video.")
    parser.add_argument("--video", required=True, help="Path to source video file.")
    parser.add_argument("--out-dir", required=True, help="Output directory.")
    parser.add_argument("--chapters", action="store_true", help="Dump video metadata and chapters JSON.")
    parser.add_argument("--times", default="", help="Comma-separated timestamps in seconds for contact sheet.")
    parser.add_argument("--interval", type=float, default=0.0, help="Uniform sampling interval in seconds.")
    parser.add_argument("--cols", type=int, default=5, help="Columns in contact sheet.")
    parser.add_argument("--clips-json", default="", help="JSON file describing [{name, time, crop:[x0,y0,x1,y1]}].")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    meta = run_ffprobe_json(args.video)
    duration = float((meta.get("format") or {}).get("duration") or 0.0)

    if args.chapters:
        info = {
            "duration": duration,
            "format_tags": (meta.get("format") or {}).get("tags", {}),
            "chapters": [
                {
                    "id": c.get("id"),
                    "start_time": float(c.get("start_time", 0.0)),
                    "end_time": float(c.get("end_time", 0.0)),
                    "title": (c.get("tags") or {}).get("title", ""),
                }
                for c in (meta.get("chapters") or [])
            ],
        }
        chap_path = out_dir / "chapters.json"
        chap_path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved chapters ({len(info['chapters'])}) -> {chap_path}")
        for ch in info["chapters"]:
            mm, ss = divmod(int(ch["start_time"]), 60)
            print(f"  {mm:02d}:{ss:02d}  {ch['title']}")

    times: list[float] = []
    if args.times.strip():
        times.extend(float(x.strip()) for x in args.times.split(",") if x.strip())
    elif args.interval > 0 and duration > 0:
        # Include t=0 (opening frame often carries the establishing shot).
        t = 0.0
        while t < duration - 1.0:
            times.append(round(t, 2))
            t += args.interval

    if times:
        sheet = build_contact_sheet(args.video, times, out_dir, cols=args.cols)
        print(f"Saved contact sheet ({len(times)} frames) -> {sheet}")

    if args.clips_json:
        extract_clips(args.video, Path(args.clips_json), out_dir)


if __name__ == "__main__":
    main()
