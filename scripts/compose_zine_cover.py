#!/usr/bin/env python3
"""Declarative mixed-media zine video cover engine with Anti-抢字 layering.

Renders crisp multi-aspect (16:9, 4:3) and multi-theme (light newsprint, dark archival desk)
covers from a JSON recipe, with optional full-canvas RGBA layer export for Photoshop/Krita.
"""

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from font_resolver import resolve_font


# Platform output presets: (width, height, format, max_bytes).
# - bili:    Bilibili 投稿封面，1920x1080 PNG（官方上限 5MB 宽裕达标）。
# - youtube: YouTube 封面，1280x720 JPG（官方上限 2MB，脚本自动压质到限内）。
PLATFORM_PRESETS = {
    "bili": {"size": (1920, 1080), "format": "PNG", "max_bytes": 5 * 1024 * 1024},
    "youtube": {"size": (1280, 720), "format": "JPEG", "max_bytes": 2 * 1024 * 1024 - 32 * 1024},
}


def validate_recipe(recipe: dict, recipe_path: Path) -> None:
    """Fail early with an actionable message instead of a bare KeyError."""
    def need(obj: dict, key: str, where: str) -> None:
        if key not in obj:
            raise SystemExit(
                f"[recipe error] {recipe_path.name}: missing key '{key}' in {where}.\n"
                f"See examples/oreimo-demo/recipe.json for a complete reference."
            )
    need(recipe, "canvas", "top level (dict of aspect -> [w, h])")
    need(recipe, "themes", "top level")
    need(recipe, "hero", "top level")
    need(recipe, "typography", "top level")
    need(recipe["typography"], "primary_strip", "typography")
    need(recipe["typography"], "primary_main", "typography")
    for aspect, size in recipe["canvas"].items():
        if not (isinstance(size, (list, tuple)) and len(size) == 2):
            raise SystemExit(f"[recipe error] canvas['{aspect}'] must be [w, h], got {size!r}")
    for theme, cfg in recipe["themes"].items():
        for key in ("bg_color", "veil_color", "paper_tint", "hero_rim_color",
                    "strip_text_color", "strip_bg_color", "main_ink_color"):
            need(cfg, key, f"themes['{theme}']")


def resolve_path(recipe_dir: Path, raw_path: str) -> Path:
    p = Path(raw_path)
    return p if p.is_absolute() else (recipe_dir / p).resolve()


def load_font(path: str, size: int, weight: int) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(path, size)
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    return f


def make_paper_bg(w: int, h: int, base_rgb: tuple[int, int, int], fiber_strength: float = 8.5,
                  grain_sigma: float = 4.0, seed: int = 21) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.ones((h, w, 3), dtype=np.float32) * np.array(base_rgb, dtype=np.float32)
    low = rng.normal(0, 1.0, (max(2, h // 24 + 1), max(2, w // 24 + 1))).astype(np.float32)
    low = cv2.GaussianBlur(cv2.resize(low, (w, h), interpolation=cv2.INTER_CUBIC), (0, 0), 36)
    arr += low[:, :, None] * fiber_strength
    streak = cv2.resize(rng.normal(0, 0.7, (h, max(2, w // 8))).astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    arr += streak[:, :, None] * (fiber_strength * 0.35)
    arr += rng.normal(0, grain_sigma, (h, w, 1))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx - w * 0.5) / (w * 0.5)
    ny = (yy - h * 0.5) / (h * 0.5)
    arr *= (1.0 - np.clip((nx ** 2 + ny ** 2) * 0.085, 0, 0.16)[:, :, None])
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def torn_paper_mask(w: int, h: int, edge_amp: float = 5.0, seed: int = 1, border_sides: str = "all") -> Image.Image:
    if edge_amp <= 0 or border_sides == "none":
        return Image.new("L", (w, h), 255)
    rng = np.random.default_rng(seed)
    pts = []
    step = 9
    for x in range(0, w + 1, step):
        y = abs(rng.normal(edge_amp, edge_amp * 0.65)) if ("t" in border_sides or border_sides == "all") else 0
        pts.append((x, min(h // 4, y)))
    for y in range(0, h + 1, step):
        x = w - abs(rng.normal(edge_amp, edge_amp * 0.65)) if ("r" in border_sides or border_sides == "all") else w
        pts.append((max(w * 3 // 4, x), y))
    for x in range(w, -1, -step):
        y = h - abs(rng.normal(edge_amp, edge_amp * 0.65)) if ("b" in border_sides or border_sides == "all") else h
        pts.append((x, max(h * 3 // 4, y)))
    for y in range(h, -1, -step):
        x = abs(rng.normal(edge_amp, edge_amp * 0.65)) if ("l" in border_sides or border_sides == "all") else 0
        pts.append((min(w // 4, x), y))
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    return m.filter(ImageFilter.GaussianBlur(radius=0.5))


def apply_drop_shadow(target: Image.Image, element: Image.Image, pos: tuple[int, int],
                      offset: tuple[int, int] = (5, 8), radius: float = 9.0, alpha_scale: float = 0.35) -> None:
    sh = Image.new("RGBA", element.size, (0, 0, 0, 0))
    sh_a = (np.array(element.split()[3], dtype=np.float32) * alpha_scale).astype(np.uint8)
    sh.paste(Image.new("RGBA", element.size, (10, 10, 12, 255)), (0, 0), Image.fromarray(sh_a, "L"))
    sh_blur = sh.filter(ImageFilter.GaussianBlur(radius=radius))
    target.alpha_composite(sh_blur, (pos[0] + offset[0], pos[1] + offset[1]))


def merge_aspect_cfg(item: dict, aspect: str) -> dict:
    merged = {k: v for k, v in item.items() if k != "aspects"}
    ov = (item.get("aspects") or {}).get(aspect) or {}
    merged.update(ov)
    return merged


def apply_role_defaults(role: str, theme_cfg: dict, anti_steal: dict) -> dict:
    defaults = {
        "text_scrap": {
            "blur": float(anti_steal.get("text_scrap_blur", 3.0)),
            "contrast": float(anti_steal.get("text_scrap_contrast", 0.90)),
            "opacity": float(anti_steal.get("text_scrap_opacity", 0.62)),
            "ink_floor": int(theme_cfg.get("text_scrap_ink_floor", 92)),
            "sat": 0.36,
            "shadow_scale": 0.20,
        },
        "photo_scrap": {
            "blur": float(anti_steal.get("photo_scrap_blur", 1.9)),
            "contrast": float(anti_steal.get("photo_scrap_contrast", 1.06)),
            "opacity": float(anti_steal.get("photo_scrap_opacity", 0.78)),
            "ink_floor": int(theme_cfg.get("photo_ink_floor", 24)),
            "sat": float(anti_steal.get("photo_scrap_sat", 0.44)),
            "shadow_scale": 0.28,
        },
        "portrait": {
            "blur": float(anti_steal.get("portrait_blur", 1.0)),
            "contrast": 1.16,
            "opacity": 0.94,
            "ink_floor": 20,
            "sat": 0.0,
            "shadow_scale": 0.38,
        },
        "accent_strip": {
            "blur": float(anti_steal.get("accent_blur", 1.0)),
            "contrast": 1.08,
            "opacity": 0.92,
            "ink_floor": 18,
            "sat": 0.68,
            "shadow_scale": 0.38,
        },
    }
    return defaults.get(role, defaults["photo_scrap"])


def render_ghost_brush(canvas_rgba: Image.Image, cfg: dict, recipe_dir: Path, theme_cfg: dict) -> None:
    src = Image.open(resolve_path(recipe_dir, cfg["path"])).convert("RGB")
    hue_range = cfg.get("hue_range", [28, 65, 85, 100])
    h0, h1, s_min, v_min = [int(v) for v in hue_range]
    hsv = cv2.cvtColor(np.array(src), cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, (h0, s_min, v_min), (h1, 255, 255))
    mask = cv2.GaussianBlur(mask, (5, 5), 1.5)
    brush_rgb = tuple(cfg.get("color", [118, 184, 58]))
    opacity = float(cfg.get("opacity", theme_cfg.get("ghost_opacity", 0.22)))
    rgba = Image.new("RGBA", src.size, brush_rgb + (0,))
    rgba.putalpha(Image.fromarray((mask.astype(np.float32) * opacity).astype(np.uint8), "L"))
    tw = int(cfg["w"])
    th = int(cfg.get("h", round(src.height * (tw / src.width))))
    rgba = rgba.resize((tw, th), Image.Resampling.LANCZOS).rotate(float(cfg.get("angle", 0)), resample=Image.Resampling.BICUBIC, expand=True)
    canvas_rgba.alpha_composite(rgba, (int(cfg["x"]), int(cfg["y"])))


def render_tape(canvas_rgba: Image.Image, cfg: dict) -> None:
    tw, th = int(cfg.get("w", 120)), int(cfg.get("h", 30))
    seed = int(cfg.get("seed", 31))
    rng = np.random.default_rng(seed)
    rgb = np.array(cfg.get("color", [232, 224, 194]), dtype=np.float32)
    arr = np.ones((th, tw, 3), dtype=np.float32) * rgb + rng.normal(0, 4.2, (th, tw, 1))
    mask = torn_paper_mask(tw, th, edge_amp=3.5, seed=seed, border_sides="lr")
    opacity = float(cfg.get("opacity", 0.48))
    tape = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    tape.putalpha(Image.fromarray((np.array(mask, dtype=np.float32) * opacity).astype(np.uint8), "L"))
    tape = tape.rotate(float(cfg.get("angle", 0)), resample=Image.Resampling.BICUBIC, expand=True)
    canvas_rgba.alpha_composite(tape, (int(cfg["x"]), int(cfg["y"])))


def render_clip_layer(canvas_rgba: Image.Image, cfg: dict, recipe_dir: Path, theme_cfg: dict, anti_steal: dict) -> None:
    role = cfg.get("role", "photo_scrap")
    rd = apply_role_defaults(role, theme_cfg, anti_steal)
    im = Image.open(resolve_path(recipe_dir, cfg["path"])).convert("RGB")

    # Apply parametric censor bar on original unresized source before halftone/resize
    if cfg.get("censor_bar"):
        bx0, by0, bx1, by1 = [float(v) for v in cfg["censor_bar"]]
        bar_rgb = tuple(cfg.get("censor_bar_color", [9, 9, 11]))
        ImageDraw.Draw(im).rectangle([bx0, by0, bx1, by1], fill=bar_rgb)

    tw = int(cfg["w"])
    th = int(round(im.height * (tw / im.width)))
    im = im.resize((tw, th), Image.Resampling.LANCZOS)

    bw = bool(cfg.get("bw", role in ("text_scrap", "portrait")))
    contrast = float(cfg.get("contrast", rd["contrast"]))
    bright = float(cfg.get("bright", 0.94))
    sat = float(cfg.get("sat", rd["sat"]))
    blur = float(cfg.get("blur", rd["blur"]))
    opacity = float(cfg.get("opacity", rd["opacity"])) * float(theme_cfg.get("clip_opacity_mul", 1.0))
    ink_floor = int(cfg.get("ink_floor", rd["ink_floor"]))
    paper_tint = tuple(cfg.get("paper_tint", theme_cfg["paper_tint"]))
    shadow_scale = float(cfg.get("shadow_scale", rd["shadow_scale"])) * float(theme_cfg.get("shadow_mul", 1.0))

    if bw:
        g = ImageEnhance.Brightness(ImageEnhance.Contrast(im.convert("L")).enhance(contrast)).enhance(bright)
        arr = np.array(g, dtype=np.float32) / 255.0
        if cfg.get("halftone", False):
            yy, xx = np.mgrid[0:th, 0:tw].astype(np.float32)
            arr = np.clip(arr + (np.sin(xx * 1.15) * np.sin(yy * 1.15)) * 0.05, 0, 1)
        ink = np.array([ink_floor, ink_floor - 1, ink_floor - 2], dtype=np.float32)
        paper = np.array(paper_tint, dtype=np.float32)
        im_arr = ink[None, None, :] * (1.0 - arr[:, :, None]) + paper[None, None, :] * arr[:, :, None]
        im = Image.fromarray(np.clip(im_arr, 0, 255).astype(np.uint8), "RGB")
    else:
        im = ImageEnhance.Color(im).enhance(sat)
        im = ImageEnhance.Contrast(im).enhance(contrast)
        im = ImageEnhance.Brightness(im).enhance(bright)
        if role == "text_scrap":
            # Gently lift blacks on colored text-heavy scraps too
            arr = np.array(im, dtype=np.float32)
            floor_rgb = np.array([ink_floor, ink_floor - 1, ink_floor - 2], dtype=np.float32)
            im = Image.fromarray(np.clip(np.maximum(arr, floor_rgb), 0, 255).astype(np.uint8), "RGB")

    if blur > 0:
        im = im.filter(ImageFilter.GaussianBlur(radius=blur))

    white_border = int(cfg.get("white_border", 0))
    if white_border > 0:
        b_im = Image.new("RGB", (tw + white_border * 2, th + white_border * 2), paper_tint)
        b_im.paste(im, (white_border, white_border))
        im = b_im
        tw, th = im.size

    torn_sides = cfg.get("torn_edges", "all")
    edge_amp = float(cfg.get("edge_amp", 4.5))
    seed = int(cfg.get("seed", 1))
    mask = torn_paper_mask(tw, th, edge_amp=edge_amp, seed=seed, border_sides=torn_sides)
    clip_rgba = im.convert("RGBA")
    clip_rgba.putalpha(Image.fromarray((np.array(mask, dtype=np.float32) * np.clip(opacity, 0.0, 1.0)).astype(np.uint8), "L"))
    clip_rot = clip_rgba.rotate(float(cfg.get("angle", 0)), resample=Image.Resampling.BICUBIC, expand=True)

    pos = (int(cfg["x"]), int(cfg["y"]))
    if shadow_scale > 0.01:
        apply_drop_shadow(canvas_rgba, clip_rot, pos, offset=(5, 8), radius=9.0, alpha_scale=min(0.85, shadow_scale))
    canvas_rgba.alpha_composite(clip_rot, pos)


def render_hero(w: int, h: int, hero_cfg: dict, recipe_dir: Path, theme_cfg: dict) -> Image.Image:
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    k = Image.open(resolve_path(recipe_dir, hero_cfg["path"])).convert("RGBA")
    if hero_cfg.get("censor_bar"):
        bx0, by0, bx1, by1 = [float(v) for v in hero_cfg["censor_bar"]]
        bar_rgb = tuple(hero_cfg.get("censor_bar_color", [8, 8, 10]))
        ImageDraw.Draw(k).rectangle([bx0, by0, bx1, by1], fill=bar_rgb + (255,))

    scale_h = int(hero_cfg["scale_h"])
    tw = int(round(k.width * (scale_h / k.height)))
    k_r = k.resize((tw, scale_h), Image.Resampling.LANCZOS)

    rim_px = int(hero_cfg.get("sticker_rim", 9))
    if rim_px > 0:
        rim_c = tuple(theme_cfg["hero_rim_color"])
        pad = rim_px + 10
        big = Image.new("RGBA", (tw + pad * 2, scale_h + pad * 2), (0, 0, 0, 0))
        big.paste(k_r, (pad, pad))
        a = np.array(big.split()[3])
        kern_m = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rim_px * 2 + 1, rim_px * 2 + 1))
        dil = cv2.GaussianBlur(cv2.dilate((a > 120).astype(np.uint8) * 255, kern_m), (3, 3), 0.65)
        sticker = Image.new("RGBA", big.size, rim_c + (255,))
        sticker.putalpha(Image.fromarray(dil, "L"))
        sticker.alpha_composite(big)
    else:
        sticker = k_r

    pos = (int(hero_cfg["x"]), int(hero_cfg["y"]))
    apply_drop_shadow(layer, sticker, pos, offset=(-14, 12), radius=20.0, alpha_scale=float(theme_cfg["hero_shadow_alpha"]))
    layer.alpha_composite(sticker, pos)
    return layer


def linear_gradient_rgba(w: int, h: int, c_from, c_to, angle_deg: float = 90.0) -> Image.Image:
    """Linear two-stop gradient across (w, h); angle 90 = top->bottom."""
    ang = math.radians(angle_deg)
    dx, dy = math.cos(ang), math.sin(ang)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = xx * dx + yy * dy
    t = (t - t.min()) / max(1e-3, float(t.max() - t.min()))
    arr = np.zeros((h, w, 3), dtype=np.float32)
    for i in range(3):
        arr[:, :, i] = c_from[i] * (1.0 - t) + c_to[i] * t
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")


def draw_tracked_ink(text: str, font_path: str, size: int, weight: int, color: tuple[int, int, int],
                     tracking: float = 0.0, kern: dict | None = None, rough: bool = False, seed: int = 3,
                     style: dict | None = None, texture_dir: Path | None = None) -> Image.Image:
    """Render tracked text; optional art-lettering style:

    style.stroke   = {"width": px, "color": [r,g,b]}            -> outlined text (fill kept)
    style.gradient = {"from": [r,g,b], "to": [r,g,b], "angle": deg} -> gradient fill (overrides color)
    style.texture  = {"path": "img (abs or vs texture_dir)", "opacity": 0-1} -> image-through-glyphs fill
    """
    s = 2
    font = load_font(font_path, int(size * s), weight)
    tr = tracking * s
    kern = kern or {}
    d0 = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    glyphs = [(ch, d0.textlength(ch, font=font)) for ch in text]
    xs, x, prev = [], 0.0, None
    for i, (ch, adv) in enumerate(glyphs):
        if i > 0:
            x += tr + float(kern.get(f"{prev}{ch}", kern.get((prev, ch), 0.0))) * size * s
        xs.append(x)
        x += adv
        prev = ch
    pad = 50 * s
    W, H = int(x) + pad * 2, int(size * s * 2.0) + pad
    style = style or {}
    stroke = style.get("stroke") or {}
    sw = int(round(float(stroke.get("width", 0)) * s))
    sc = tuple(stroke.get("color", color))
    gradient = style.get("gradient")
    texture = style.get("texture")

    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)

    def _draw_all(draw_fn, **kw):
        for (ch, _), gx in zip(glyphs, xs):
            draw_fn((pad + gx, pad // 2), ch, **kw)

    if gradient or texture:
        # Stroke layer (glyph body painted in stroke color so no gap under fill)
        base_col = tuple(sc) if sw > 0 else tuple(color)
        if sw > 0:
            _draw_all(dr.text, font=font, fill=base_col + (255,),
                      stroke_width=sw, stroke_fill=base_col + (255,))
        else:
            _draw_all(dr.text, font=font, fill=base_col + (255,))
        # Fill content clipped through glyph alpha
        alpha = Image.new("L", (W, H), 0)
        _draw_all(ImageDraw.Draw(alpha).text, font=font, fill=255)
        bbox = alpha.getbbox()
        if bbox:
            bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
            if texture:
                tp = Path(texture["path"])
                if not tp.is_file() and texture_dir is not None:
                    tp = texture_dir / texture["path"]
                if not tp.is_file():
                    raise SystemExit(f"[style error] texture image not found: {texture['path']} "
                                     f"(resolved: {tp})")
                tex = Image.open(tp).convert("RGB")
                cover = max(bw / tex.width, bh / tex.height)
                tex = tex.resize((int(tex.width * cover) + 1, int(tex.height * cover) + 1),
                                 Image.Resampling.LANCZOS)
                mx, my = (tex.width - bw) // 2, (tex.height - bh) // 2
                tex = tex.crop((mx, my, mx + bw, my + bh)).convert("RGBA")
                if "opacity" in texture:
                    a = np.array(tex)[:, :, 3].astype(np.float32) * float(texture["opacity"])
                    tex.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
            else:
                tex = linear_gradient_rgba(bw, bh, gradient.get("from", color),
                                           gradient.get("to", color), float(gradient.get("angle", 90.0)))
            fill_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            fill_layer.paste(tex, bbox[:2])
            # Multiply glyph alpha by the fill's own alpha (e.g. texture opacity)
            # so style.texture.opacity actually blends with the layer beneath.
            ga = np.array(alpha, dtype=np.float32) / 255.0
            ta = np.array(fill_layer)[:, :, 3].astype(np.float32) / 255.0
            fill_layer.putalpha(Image.fromarray((ga * ta * 255.0).round().astype(np.uint8), "L"))
            img.alpha_composite(fill_layer)
    else:
        if sw > 0:
            _draw_all(dr.text, font=font, fill=tuple(color) + (255,),
                      stroke_width=sw, stroke_fill=tuple(sc) + (255,))
        else:
            _draw_all(dr.text, font=font, fill=tuple(color) + (255,))

    img = img.resize((max(1, img.width // s), max(1, img.height // s)), Image.Resampling.LANCZOS)
    if rough:
        rng = np.random.default_rng(seed)
        arr = np.array(img, dtype=np.float32)
        tex = cv2.GaussianBlur(rng.normal(1.0, 0.065, arr.shape[:2]), (3, 3), 0.6)
        arr[:, :, 3] = np.clip(arr[:, :, 3] * np.where(arr[:, :, 3] > 20, tex, 1.0), 0, 255)
        img = Image.fromarray(arr.astype(np.uint8), "RGBA")
    a = np.array(img)[:, :, 3]
    ys_i, xs_i = np.where(a > 12)
    return img.crop((int(xs_i.min()), int(ys_i.min()), int(xs_i.max()) + 1, int(ys_i.max()) + 1))


def make_label_strip(text: str, font_path: str, size: int, weight: int, text_rgb: tuple[int, int, int],
                     bg_rgb: tuple[int, int, int], pad_x: int = 28, pad_y: int = 16, angle: float = 0.0,
                     tracking: float = 2.0, kern: dict | None = None, torn_edges: str = "lr",
                     edge_amp: float = 2.8, seed: int = 5, style: dict | None = None,
                     texture_dir: Path | None = None) -> Image.Image:
    txt_im = draw_tracked_ink(text, font_path, size, weight, text_rgb, tracking=tracking, kern=kern,
                              style=style, texture_dir=texture_dir)
    bw, bh = txt_im.width + pad_x * 2, txt_im.height + pad_y * 2
    box = Image.new("RGBA", (bw, bh), bg_rgb + (255,))
    box.alpha_composite(txt_im, (pad_x, pad_y))
    if torn_edges != "none":
        box.putalpha(torn_paper_mask(bw, bh, edge_amp=edge_amp, seed=seed, border_sides=torn_edges))
    return box.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)


def _font_for(el_cfg: dict, default_kind: str, typo_cfg: dict | None = None) -> str:
    """Per-element font: 'serif'/'sans' kind, or a bare bundled filename / path.

    Resolution order: element `font` -> typography `font_serif` / `font_sans`
    -> the kind default (bundled Noto via font_resolver).
    """
    f = el_cfg.get("font")
    if not f and typo_cfg:
        f = typo_cfg.get("font_serif" if default_kind == "serif" else "font_sans")
    if not f:
        f = default_kind
    if f in ("serif", "sans"):
        return resolve_font(f)
    return resolve_font(default_kind, explicit=str(f))


def render_typography(w: int, h: int, typo_cfg: dict, aspect: str, theme_cfg: dict,
                      recipe_dir: Path | None = None) -> Image.Image:
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    # Per-element fonts come from _font_for(); top-level font_serif/font_sans
    # fields act as per-kind defaults inside _font_for.
    # kern stays empty by default; per-project pair tracking belongs in recipe.json
    kern = typo_cfg.get("kern", {})
    tdir = recipe_dir

    # Optional micro_tag (disabled by default to prevent PPT clutter)
    micro = typo_cfg.get("micro_tag")
    if micro:
        mc = merge_aspect_cfg(micro, aspect)
        mt = draw_tracked_ink(
            mc["text"], _font_for(mc, "sans", typo_cfg), int(mc.get("size", 22)), int(mc.get("weight", 550)),
            tuple(theme_cfg["micro_color"]), tracking=float(mc.get("tracking", 3.0)),
            style=mc.get("style"), texture_dir=tdir,
        )
        layer.alpha_composite(mt, (int(mc["x"]), int(mc["y"])))

    # Primary strip (e.g. "被允许" white on crimson torn strip)
    ps = merge_aspect_cfg(typo_cfg["primary_strip"], aspect)
    ps_im = make_label_strip(
        ps["text"], _font_for(ps, "serif", typo_cfg), int(ps["size"]), int(ps.get("weight", 880)),
        tuple(theme_cfg["strip_text_color"]), tuple(theme_cfg["strip_bg_color"]),
        pad_x=int(ps.get("pad_x", 36)), pad_y=int(ps.get("pad_y", 24)),
        angle=float(ps.get("angle", -1.8)), tracking=float(ps.get("tracking", 12)),
        torn_edges=ps.get("torn_edges", "all"), edge_amp=float(ps.get("edge_amp", 3.0)),
        seed=int(ps.get("seed", 51)), style=ps.get("style"), texture_dir=tdir,
    )
    ps_pos = (int(ps["x"]), int(ps["y"]))
    apply_drop_shadow(layer, ps_im, ps_pos, offset=(7, 9), radius=8.0, alpha_scale=0.46)
    layer.alpha_composite(ps_im, ps_pos)

    # Primary main (e.g. "的御宅" raw heavy ink)
    pm = merge_aspect_cfg(typo_cfg["primary_main"], aspect)
    pm_im = draw_tracked_ink(
        pm["text"], _font_for(pm, "serif", typo_cfg), int(pm["size"]), int(pm.get("weight", 900)),
        tuple(theme_cfg["main_ink_color"]), tracking=float(pm.get("tracking", 10)),
        rough=bool(pm.get("rough", True)), seed=int(pm.get("seed", 52)),
        style=pm.get("style"), texture_dir=tdir,
    )
    pm_pos = (int(pm["x"]), int(pm["y"]))
    if theme_cfg.get("main_text_shadow", False):
        apply_drop_shadow(layer, pm_im, pm_pos, offset=(4, 6), radius=10.0, alpha_scale=0.78)
    layer.alpha_composite(pm_im, pm_pos)

    # Subtitle inverse ribbons
    for idx, sub in enumerate(typo_cfg.get("subtitle_lines", [])):
        sc = merge_aspect_cfg(sub, aspect)
        s_im = make_label_strip(
            sc["text"], _font_for(sc, "serif", typo_cfg), int(sc["size"]), int(sc.get("weight", 720)),
            tuple(theme_cfg["sub_text_color"]), tuple(theme_cfg["sub_bg_color"]),
            pad_x=int(sc.get("pad_x", 24)), pad_y=int(sc.get("pad_y", 15)),
            angle=float(sc.get("angle", 0.0)), tracking=float(sc.get("tracking", 2.0)),
            kern=kern, torn_edges=sc.get("torn_edges", "lr"),
            edge_amp=float(sc.get("edge_amp", 2.8)), seed=int(sc.get("seed", 53 + idx)),
            style=sc.get("style"), texture_dir=tdir,
        )
        s_pos = (int(sc["x"]), int(sc["y"]))
        apply_drop_shadow(layer, s_im, s_pos, offset=(5, 7), radius=7.5, alpha_scale=0.48)
        layer.alpha_composite(s_im, s_pos)

    return layer


def fit_crop(im: Image.Image, tw: int, th: int) -> Image.Image:
    """Center-crop cover-fit to (tw, th) without distortion."""
    sw, sh = im.size
    sc = max(tw / sw, th / sh)
    nw, nh = int(round(sw * sc)), int(round(sh * sc))
    r = im.resize((nw, nh), Image.Resampling.LANCZOS)
    x0, y0 = (nw - tw) // 2, (nh - th) // 2
    return r.crop((x0, y0, x0 + tw, y0 + th))


def export_platform_variants(final_im: Image.Image, stem: str, out_dir: Path,
                             presets: list[str]) -> list[Path]:
    """Export platform-specific deliverables with hard size ceilings enforced."""
    paths = []
    for name in presets:
        cfg = PLATFORM_PRESETS[name]
        tw, th = cfg["size"]
        variant = fit_crop(final_im, tw, th)
        fmt, ext = cfg["format"], (".jpg" if cfg["format"] == "JPEG" else ".png")
        out = out_dir / f"{stem}_{name}{ext}"
        if fmt == "JPEG":
            lo, hi, best = 30, 95, None
            while lo <= hi:
                q = (lo + hi) // 2
                variant.save(out, "JPEG", quality=q, optimize=True)
                if out.stat().st_size <= cfg["max_bytes"]:
                    best, lo = q, q + 1
                else:
                    hi = q - 1
            if best is None:
                variant.save(out, "JPEG", quality=30, optimize=True)
        else:
            variant.save(out, "PNG", optimize=True)
        kb = out.stat().st_size / 1024
        budget = cfg["max_bytes"] / 1024
        flag = "" if out.stat().st_size <= cfg["max_bytes"] else "  [OVER LIMIT!]"
        print(f"Saved platform preset [{name}]: {out} ({tw}x{th}, {kb:.0f}/{budget:.0f} KB){flag}")
        paths.append(out)
    return paths


def render_one(recipe: dict, recipe_dir: Path, theme: str, aspect: str,
               out_dir: Path, export_layers: bool = False,
               presets: list[str] | None = None) -> Path:
    w, h = [int(v) for v in recipe["canvas"][aspect]]
    theme_cfg = recipe["themes"][theme]
    anti_steal = recipe.get("anti_steal", {})

    # 01 Background paper
    l_bg = make_paper_bg(
        w, h, tuple(theme_cfg["bg_color"]),
        fiber_strength=float(theme_cfg.get("fiber_strength", 8.0)),
        grain_sigma=float(theme_cfg.get("grain_sigma", 3.8)),
        seed=int(theme_cfg.get("seed", 21)),
    ).convert("RGBA")

    # 02 Back collage + 03 Mid-ground portraits / accents
    l_back = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    l_mid = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    for item in recipe.get("layers", []):
        cfg = merge_aspect_cfg(item, aspect)
        if cfg.get("hidden", False):
            continue
        role = cfg.get("role", "photo_scrap")
        target = l_mid if role in ("portrait", "accent_strip") else l_back
        if role == "ghost_brush":
            render_ghost_brush(target, cfg, recipe_dir, theme_cfg)
        elif role == "tape":
            tape_target = l_mid if cfg.get("plane") == "mid" else l_back
            render_tape(tape_target, cfg)
        else:
            render_clip_layer(target, cfg, recipe_dir, theme_cfg, anti_steal)

    # 04 Atmosphere veil + invisible title-safe quiet wash (core Anti-抢字 engine!)
    veil_rgb = tuple(theme_cfg["veil_color"])
    veil_op = float(theme_cfg.get("veil_opacity", anti_steal.get("veil_opacity", 0.22)))
    l_veil = Image.new("RGBA", (w, h), veil_rgb + (int(np.clip(veil_op, 0, 1) * 255),))

    wash_op = float(theme_cfg.get("title_safe_wash", anti_steal.get("title_safe_wash", 0.56)))
    wash_span = float(anti_steal.get("title_safe_width_frac", 0.58))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    lx = np.clip(1.0 - (xx / (w * wash_span)), 0.0, 1.0) ** 1.25
    ly = np.exp(-((yy - h * 0.50) / (h * 0.39)) ** 2)
    wash_arr = np.zeros((h, w, 4), dtype=np.uint8)
    wash_arr[:, :, :3] = veil_rgb
    wash_arr[:, :, 3] = (np.clip(lx * ly * wash_op, 0.0, 1.0) * 255).astype(np.uint8)
    l_veil = Image.alpha_composite(l_veil, Image.fromarray(wash_arr, "RGBA"))

    # 05 Foreground hero subject (0% blur, razor sharp!)
    hero_cfg = merge_aspect_cfg(recipe["hero"], aspect)
    l_hero = render_hero(w, h, hero_cfg, recipe_dir, theme_cfg)

    # 06 Foreground typography (0% blur, maximum contrast!)
    l_typo = render_typography(w, h, recipe["typography"], aspect, theme_cfg, recipe_dir=recipe_dir)

    # Composite final stack
    comp = l_bg.copy()
    comp = Image.alpha_composite(comp, l_back)
    comp = Image.alpha_composite(comp, l_mid)
    comp = Image.alpha_composite(comp, l_veil)
    comp = Image.alpha_composite(comp, l_hero)
    comp = Image.alpha_composite(comp, l_typo)

    # Subtle unifying print grain across final sheet
    grain_out = float(anti_steal.get("final_grain_sigma", 1.7))
    arr_out = np.array(comp.convert("RGB"), dtype=np.float32)
    if grain_out > 0:
        arr_out += np.random.default_rng(77).normal(0, grain_out, (h, w, 1))
    final_im = Image.fromarray(np.clip(arr_out, 0, 255).astype(np.uint8), "RGB")

    prefix = recipe.get("output_prefix", "cover")
    theme_label = theme_cfg.get("file_label", theme)
    stem = f"{prefix}_{theme_label}_{aspect}"
    out_path = out_dir / f"{stem}.png"
    final_im.save(out_path, optimize=True)
    print(f"Saved cover: {out_path} ({w}x{h}, {out_path.stat().st_size / 1024:.1f} KB)")

    if export_layers:
        ldir = out_dir / "layers" / stem
        ldir.mkdir(parents=True, exist_ok=True)
        l_bg.save(ldir / "01_bg_paper.png")
        l_back.save(ldir / "02_collage_back.png")
        l_mid.save(ldir / "03_portraits_mid.png")
        l_veil.save(ldir / "04_atmosphere_veil.png")
        l_hero.save(ldir / "05_hero_subject.png")
        l_typo.save(ldir / "06_typography.png")
        print(f"Exported 6 RGBA layers -> {ldir}")

    if presets:
        export_platform_variants(final_im, stem, out_dir, presets)

    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Compose mixed-media zine video covers from a JSON recipe.")
    parser.add_argument("--recipe", required=True, help="Path to recipe.json.")
    parser.add_argument("--out-dir", required=True, help="Directory for output PNGs.")
    parser.add_argument("--themes", default="", help="Comma-separated theme keys (default: all in recipe).")
    parser.add_argument("--aspects", default="", help="Comma-separated aspects (default: all in recipe).")
    parser.add_argument("--export-layers", action="store_true", help="Also export 6 separated RGBA layer PNGs.")
    parser.add_argument("--preset", default="",
                        help="Comma list of platform presets: " + ", ".join(PLATFORM_PRESETS) +
                             ". Exports size/size-limit compliant variants (bili: 1920x1080 PNG <=5MB; "
                             "youtube: 1280x720 JPEG <=2MB with auto quality search).")
    args = parser.parse_args()

    recipe_path = Path(args.recipe).resolve()
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    validate_recipe(recipe, recipe_path)
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    themes = [t.strip() for t in args.themes.split(",") if t.strip()] or list(recipe["themes"].keys())
    aspects = [a.strip() for a in args.aspects.split(",") if a.strip()] or list(recipe["canvas"].keys())
    presets = [p.strip() for p in args.preset.split(",") if p.strip()]
    for p in presets:
        if p not in PLATFORM_PRESETS:
            raise SystemExit(f"Unknown --preset '{p}'. Valid: {', '.join(PLATFORM_PRESETS)}")

    for theme in themes:
        for aspect in aspects:
            render_one(recipe, recipe_path.parent, theme, aspect, out_dir,
                       export_layers=args.export_layers, presets=presets)


if __name__ == "__main__":
    main()
