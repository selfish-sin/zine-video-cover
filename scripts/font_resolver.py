#!/usr/bin/env python3
"""Cross-platform CJK font resolution shared by compose / audit scripts.

Search order (first hit wins):
  1. Explicit path passed by the caller (CLI arg or recipe field).
  2. ``ZINE_FONT_SERIF`` / ``ZINE_FONT_SANS`` environment variables.
  3. Bundled fonts shipped in this repo at ``<repo>/assets/fonts/``.
  4. Well-known system font directories (Windows / macOS / Linux).

Raise a ``FontNotFoundError`` with actionable install hints when nothing usable
is found, instead of a bare Pillow traceback.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BUNDLED_FONT_DIR = REPO_ROOT / "assets" / "fonts"

# Candidate file names per role, in preference order. Variable fonts (VF) are
# preferred because the scripts drive the weight axis via set_variation_by_axes.
_SERIF_CANDIDATES = [
    "NotoSerifSC-VF.ttf", "NotoSerifSC-VF.otf", "NotoSerifSC[wght].ttf",
    "NotoSerifSC-Regular.otf", "NotoSerifSC-Bold.otf",
    "SourceHanSerifSC-VF.otf", "SourceHanSerifSC-Regular.otf",
]
_SANS_CANDIDATES = [
    "NotoSansSC-VF.ttf", "NotoSansSC-VF.otf", "NotoSansSC[wght].ttf",
    "NotoSansSC-Regular.otf", "NotoSansSC-Bold.otf",
    "SourceHanSansSC-VF.otf", "SourceHanSansSC-Regular.otf",
]

# Well-known directories that may contain a usable CJK font.
_SYSTEM_FONT_DIRS = [
    Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts",
    Path("/System/Library/Fonts"),
    Path("/Library/Fonts"),
    Path.home() / "Library" / "Fonts",
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
    Path.home() / ".fonts",
    Path.home() / ".local" / "share" / "fonts",
]

# Loose name patterns for the last-resort scan (any CJK-capable font).
_ANY_CJK_PATTERNS = [
    "notoserifsc*", "notosanssc*", "sourcehan*", "notoserifcjk*", "notosanscjk*",
    "msyh*", "simsun*", "simhei*", "simkai*", "deng*", "stkaiti*", "stsong*",
    "pingfang*", "hiragino*sans*", "wqy*", "ukai*", "uming*", "sarasa*",
]


class FontNotFoundError(RuntimeError):
    pass


def _iter_font_dirs() -> list[Path]:
    dirs = []
    if BUNDLED_FONT_DIR.is_dir():
        dirs.append(BUNDLED_FONT_DIR)
    env_dir = os.environ.get("ZINE_FONT_DIR")
    if env_dir:
        dirs.append(Path(env_dir))
    dirs.extend(d for d in _SYSTEM_FONT_DIRS if d.is_dir())
    return dirs


def _candidates_for(kind: str) -> list[str]:
    return _SERIF_CANDIDATES if kind == "serif" else _SANS_CANDIDATES


def resolve_font(kind: str, explicit: str = "") -> str:
    """Return an absolute path to a CJK-capable font file.

    kind: "serif" or "sans". explicit: caller-supplied path or bare file name;
    a bare name (e.g. "SmileySans-Oblique.ttf") is looked up in the bundled
    assets/fonts directory first, then treated as a path.
    """
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return str(p.resolve())
        bundled = BUNDLED_FONT_DIR / p.name
        if bundled.is_file():
            return str(bundled.resolve())
        print(f"[WARN] requested font not found: {explicit}; falling back to auto-detect ({kind}).")

    env_var = "ZINE_FONT_SERIF" if kind == "serif" else "ZINE_FONT_SANS"
    env_path = os.environ.get(env_var)
    if env_path and Path(env_path).is_file():
        return str(Path(env_path).resolve())

    for d in _iter_font_dirs():
        for name in _candidates_for(kind):
            p = d / name
            if p.is_file():
                return str(p.resolve())

    # Last resort: scan all font dirs for any CJK-looking font file.
    import fnmatch
    for d in _iter_font_dirs():
        try:
            files = list(d.rglob("*.[to]tf")) + list(d.rglob("*.ttc")) + list(d.rglob("*.otf"))
        except OSError:
            continue
        lowered = {f: f.name.lower() for f in files}
        for pattern in _ANY_CJK_PATTERNS:
            for f, low in lowered.items():
                if fnmatch.fnmatch(low, pattern):
                    return str(f.resolve())

    raise FontNotFoundError(
        f"No usable CJK {'serif' if kind == 'serif' else 'sans'} font found.\n"
        "Fix any ONE of:\n"
        "  1. Put NotoSerifSC-VF.ttf / NotoSansSC-VF.ttf into assets/fonts/ "
        "(download: https://fonts.google.com/noto, SIL OFL license).\n"
        "  2. Set ZINE_FONT_SERIF / ZINE_FONT_SANS to a .ttf/.otf path.\n"
        "  3. Install any CJK system font (e.g. Windows: msyh; macOS: PingFang; "
        "Linux: fonts-noto-cjk)."
    )


def load_font(kind: str, size: int, weight: int = 500, explicit: str = "") -> "ImageFont.FreeTypeFont":
    """Resolve + load a font, applying the weight axis when the file is variable."""
    from PIL import ImageFont

    path = resolve_font(kind, explicit)
    try:
        f = ImageFont.truetype(path, size)
    except Exception as e:  # corrupt/unreadable font file
        raise FontNotFoundError(f"Font file exists but cannot be loaded: {path}\n  {e}") from e
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass  # static font: weight axis unsupported, keep as-is
    return f


if __name__ == "__main__":
    for k in ("serif", "sans"):
        try:
            print(f"{k}: {resolve_font(k)}")
        except FontNotFoundError as e:
            print(f"{k}: NOT FOUND\n{e}")
            sys.exit(1)
