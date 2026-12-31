#!/usr/bin/env python3
"""Visual & quantitative Anti-抢字 audit board + Bilibili feed mockup.

Bili mockup background sources, in order:
  1. Real screenshots passed via --paiban-assets (bili_phone_bg.png / bili_pc_bg.png)
     or the ZINE_PAIBAN_ASSETS environment variable (read-only borrow).
  2. Built-in synthetic UI skeletons drawn programmatically (always available,
     geometry matches the borrowed-screenshot slots exactly).

Views rendered by --bili-out:
  1. B站 手机端双列首页（4:3 槽位 + 两行标题 + [UP] 行）
  2. B站 电脑端首页（16:9 槽位 + 两行标题 + [UP]·日期 行）
  3. B站 手机端 UP 主投稿列表（16:9 横排小卡）
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from font_resolver import load_font as load_cjk_font


# Set ZINE_PAIBAN_ASSETS to a directory containing real Bilibili screenshots
# (bili_phone_bg.png 760x1672 / bili_pc_bg.png 1520x754) for photorealistic
# mockups; otherwise a synthetic skeleton is drawn automatically.
DEFAULT_PAIBAN_ASSETS = os.environ.get("ZINE_PAIBAN_ASSETS", "")

# Exact slot & title-box geometry (from a real Bilibili screenshot capture;
# the synthetic fallback draws the same geometry).
BILI_PHONE_SLOT = {
    "bg": "bili_phone_bg.png", "W": 760, "H": 1672,
    "x": 8, "y": 688, "w": 369, "h": 274, "r_top": 10,
    "vt": {"x": 8, "y": 962, "w": 369, "h": 150, "r_bot": 10},
}
BILI_PC_SLOT = {
    "bg": "bili_pc_bg.png", "W": 1520, "H": 754,
    "x": 642, "y": 219, "w": 227, "h": 128, "r": 6,
    "vt": {"x": 642, "y": 348, "w": 227, "h": 56},
}

# Neutral placeholders; real values should come from recipe.json "bili_preview"
# or the --video-title / --up-name ... CLI overrides.
DEFAULT_BILI_META = {
    "title": "示例视频标题——在这里填入你的真实标题以获得准确的折行预览",
    "up": "UP主名称",
    "plays": "1.2万",
    "danmaku": "88",
    "duration": "12:34",
    "date": "3小时前",
}


def load_font(size: int, weight: int = 500) -> ImageFont.FreeTypeFont:
    return load_cjk_font("sans", size, weight)


def wrap_two_lines(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """Wrap CJK/mixed text into at most 2 lines with trailing ellipsis on line 2 overflow."""
    d = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    lines: list[str] = []
    cur = ""
    i = 0
    while i < len(text) and len(lines) < 2:
        ch = text[i]
        cand = cur + ch
        if d.textlength(cand, font=font) <= max_w or not cur:
            cur = cand
            i += 1
        else:
            if len(lines) == 0:
                lines.append(cur)
                cur = ""
            else:
                break
    if cur:
        # Truncate line 2 with ellipsis if remaining characters exist
        if i < len(text):
            while cur and d.textlength(cur + "…", font=font) > max_w:
                cur = cur[:-1]
            cur = cur + "…"
        lines.append(cur)
    return lines[:2]


def draw_up_badge(draw: ImageDraw.ImageDraw, x: int, y: int, h: int, color: tuple[int, int, int]) -> int:
    """Draw a tiny crisp Bilibili-style rounded [UP] outline badge and return its width."""
    w = int(round(h * 1.45))
    draw.rounded_rectangle([x, y, x + w, y + h], radius=max(2, h // 5), outline=color, width=max(1, h // 13))
    f = load_font(max(7, int(h * 0.62)), 600)
    tw = draw.textlength("UP", font=f)
    tx = x + (w - tw) / 2
    ty = y + (h - f.size) / 2 - 1
    draw.text((tx, ty), "UP", font=f, fill=color)
    return w


def draw_more_dots(draw: ImageDraw.ImageDraw, cx: int, cy: int, dot_r: int, gap: int, color: tuple[int, int, int]) -> None:
    for dy in (-gap, 0, gap):
        draw.ellipse([cx - dot_r, cy + dy - dot_r, cx + dot_r, cy + dy + dot_r], fill=color)


def edge_energy_masked(gray: np.ndarray, valid_mask: np.ndarray) -> float:
    gx = np.abs(np.diff(gray, axis=1))
    mx = valid_mask[:, :-1] & valid_mask[:, 1:]
    gy = np.abs(np.diff(gray, axis=0))
    my = valid_mask[:-1, :] & valid_mask[1:, :]
    ex = float(gx[mx].mean()) if mx.any() else 0.0
    ey = float(gy[my].mean()) if my.any() else 0.0
    return (ex + ey) * 0.5


def _typo_element_box(cfg: dict, aspect: str, pad_x_def: int, pad_y_def: int,
                      h_mul: float) -> tuple[int, int, int, int] | None:
    """Rough bounding box of a typography element from its recipe coordinates."""
    c = dict(cfg)
    c.update(cfg.get(aspect) or {})
    x, y = c.get("x"), c.get("y")
    if x is None or y is None:
        return None
    text = str(c.get("text", ""))
    size = int(c.get("size", 100))
    tracking = float(c.get("tracking", 0))
    pad_x = int(c.get("pad_x", pad_x_def))
    pad_y = int(c.get("pad_y", pad_y_def))
    n = max(1, len(text))
    wpx = int(n * (size + tracking) * 1.06) + 2 * pad_x  # CJK glyph advance ~= size
    hpx = int(size * h_mul) + 2 * pad_y
    ang = abs(float(c.get("angle", 0)))
    m = int((wpx + hpx) * 0.012 * ang)  # rotation expansion margin
    return (int(x) - pad_x - m, int(y) - pad_y - m, int(x) + wpx + pad_x + m, int(y) + hpx + pad_y + m)


def derive_title_box(typo_cfg: dict, aspect: str, w: int, h: int) -> tuple[int, int, int, int]:
    """Derive the title monitoring zone from recipe typography geometry.

    Falls back to the classic left-column heuristic when coordinates are absent.
    """
    boxes = []
    ps = typo_cfg.get("primary_strip")
    if ps:
        b = _typo_element_box(ps, aspect, pad_x_def=36, pad_y_def=24, h_mul=1.2)
        if b:
            boxes.append(b)
    pm = typo_cfg.get("primary_main")
    if pm:
        b = _typo_element_box(pm, aspect, pad_x_def=0, pad_y_def=0, h_mul=1.5)
        if b:
            boxes.append(b)
    for sub in typo_cfg.get("subtitle_lines", []) or []:
        b = _typo_element_box(sub, aspect, pad_x_def=24, pad_y_def=15, h_mul=1.2)
        if b:
            boxes.append(b)
    if not boxes:
        return (int(w * 0.03), int(h * 0.12), int(w * 0.56), int(h * 0.90))
    x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
    x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)
    mx, my = int((x1 - x0) * 0.06), int((y1 - y0) * 0.10)
    return (max(0, x0 - mx), max(0, y0 - my), min(w, x1 + mx), min(h, y1 + my))


def measure_region_stats(arr_rgb: np.ndarray, box: tuple[int, int, int, int],
                         exclude_mask: np.ndarray | None = None) -> dict:
    h, w = arr_rgb.shape[:2]
    x0 = max(0, min(w - 1, int(box[0])))
    y0 = max(0, min(h - 1, int(box[1])))
    x1 = max(x0 + 1, min(w, int(box[2])))
    y1 = max(y0 + 1, min(h, int(box[3])))
    sub = arr_rgb[y0:y1, x0:x1].astype(np.float32)
    lum = 0.299 * sub[:, :, 0] + 0.587 * sub[:, :, 1] + 0.114 * sub[:, :, 2]

    valid = ~exclude_mask[y0:y1, x0:x1] if exclude_mask is not None else np.ones(lum.shape, dtype=bool)
    valid_count = int(valid.sum())
    total_count = int(valid.size)
    if valid_count < 64:
        return {
            "lum_std": 0.0,
            "contrast_span": 0.0,
            "edge": 0.0,
            "area_pct": (x1 - x0) * (y1 - y0) / float(w * h) * 100.0,
            "visible_pct": valid_count / max(1, total_count) * 100.0,
            "skipped": True,
        }

    vals = lum[valid]
    return {
        "lum_std": float(vals.std()),
        "contrast_span": float(np.percentile(vals, 95) - np.percentile(vals, 5)),
        "edge": edge_energy_masked(lum, valid),
        "area_pct": (x1 - x0) * (y1 - y0) / float(w * h) * 100.0,
        "visible_pct": valid_count / max(1, total_count) * 100.0,
        "skipped": False,
    }


def load_foreground_mask(layers_dir: Path | None, w: int, h: int) -> tuple[np.ndarray | None, str]:
    if not layers_dir or not layers_dir.exists():
        return None, ""
    mask = np.zeros((h, w), dtype=bool)
    used = []
    for name in ("05_hero_subject.png", "06_typography.png"):
        p = layers_dir / name
        if p.exists():
            im = Image.open(p).convert("RGBA")
            if im.size != (w, h):
                im = im.resize((w, h), Image.Resampling.NEAREST)
            mask |= (np.array(im.split()[3]) > 20)
            used.append(name)
    return (mask, " + ".join(used)) if used else (None, "")


def rounded_rect_mask(w: int, h: int, r_tl: int, r_tr: int, r_br: int, r_bl: int) -> Image.Image:
    s = 2
    m = Image.new("L", (w * s, h * s), 0)
    d = ImageDraw.Draw(m)
    d.rectangle([r_tl * s, 0, (w - r_tr) * s, h * s], fill=255)
    d.rectangle([0, r_tl * s, w * s, (h - r_bl) * s], fill=255)
    if r_tl > 0:
        d.pieslice([0, 0, r_tl * 2 * s, r_tl * 2 * s], 180, 270, fill=255)
    if r_tr > 0:
        d.pieslice([(w - r_tr * 2) * s, 0, w * s, r_tr * 2 * s], 270, 360, fill=255)
    if r_br > 0:
        d.pieslice([(w - r_br * 2) * s, (h - r_br * 2) * s, w * s, h * s], 0, 90, fill=255)
    if r_bl > 0:
        d.pieslice([0, (h - r_bl * 2) * s, r_bl * 2 * s, h * s], 90, 180, fill=255)
    d.rectangle([0, r_tl * s, r_tl * s, (h - r_bl) * s], fill=255)
    d.rectangle([(w - r_tr) * s, r_tr * s, w * s, (h - r_br) * s], fill=255)
    d.rectangle([r_tl * s, (h - max(r_bl, r_br)) * s, (w - r_tr) * s, h * s], fill=255)
    d.rectangle([r_tl * s, 0, (w - r_tr) * s, max(r_tl, r_tr) * s], fill=255)
    return m.resize((w, h), Image.Resampling.LANCZOS)


def fit_cover_crop(im: Image.Image, tw: int, th: int) -> Image.Image:
    sw, sh = im.size
    sc = max(tw / sw, th / sh)
    nw, nh = int(round(sw * sc)), int(round(sh * sc))
    r = im.resize((nw, nh), Image.Resampling.LANCZOS)
    return r.crop(((nw - tw) // 2, (nh - th) // 2, (nw - tw) // 2 + tw, (nh - th) // 2 + th))


def add_bili_bottom_badges(card_rgba: Image.Image, plays: str, danmaku: str,
                           duration: str, font_sz: int = 16) -> Image.Image:
    w, h = card_rgba.size
    gh = max(24, int(h * 0.22))
    grad = np.zeros((gh, w, 4), dtype=np.uint8)
    grad[:, :, 3] = (np.linspace(0.0, 0.72, gh)[:, None] * 255).astype(np.uint8)
    out = card_rgba.copy()
    out.alpha_composite(Image.fromarray(grad, "RGBA"), (0, h - gh))
    d = ImageDraw.Draw(out)
    f = load_font(font_sz, 500)
    by = h - font_sz - max(5, int(h * 0.032))
    d.text((max(8, int(w * 0.03)), by), f"▶ {plays}   ≡ {danmaku}", font=f, fill=(255, 255, 255, 238))
    dw = d.textlength(duration, font=f)
    d.text((w - dw - max(8, int(w * 0.03)), by), duration, font=f, fill=(255, 255, 255, 238))
    return out


def render_phone_title_box(w: int, h: int, r_bot: int, meta: dict) -> Image.Image:
    box = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(box)
    pad_x = 14
    t_font = load_font(23, 450)
    lines = wrap_two_lines(meta["title"], t_font, w - pad_x * 2)
    ty = 13
    for ln in lines:
        d.text((pad_x, ty), ln, font=t_font, fill=(24, 25, 28, 255))
        ty += 34

    # Bottom UP metadata row (matches neighboring ReAveMujica card)
    row_y = h - 38
    muted = (148, 153, 160)
    bw = draw_up_badge(d, pad_x, row_y + 2, 18, muted)
    u_font = load_font(18, 420)
    up_txt = meta["up"]
    max_up_w = w - pad_x * 2 - bw - 28
    if d.textlength(up_txt, font=u_font) > max_up_w:
        while up_txt and d.textlength(up_txt + "…", font=u_font) > max_up_w:
            up_txt = up_txt[:-1]
        up_txt += "…"
    d.text((pad_x + bw + 8, row_y - 1), up_txt, font=u_font, fill=muted + (255,))
    draw_more_dots(d, w - 16, row_y + 10, dot_r=2, gap=6, color=muted + (255,))

    mask = rounded_rect_mask(w, h, 0, 0, r_bot, r_bot)
    box.putalpha(mask)
    return box


def render_pc_title_box(w: int, h: int, meta: dict) -> Image.Image:
    box = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    d = ImageDraw.Draw(box)
    pad_x = 3
    t_font = load_font(12, 460)
    lines = wrap_two_lines(meta["title"], t_font, w - pad_x * 2)
    ty = 3
    for ln in lines:
        d.text((pad_x, ty), ln, font=t_font, fill=(24, 25, 28, 255))
        ty += 16

    row_y = h - 16
    muted = (148, 153, 160)
    bw = draw_up_badge(d, pad_x, row_y + 1, 11, muted)
    u_font = load_font(10, 420)
    sub = f"{meta['up']} · {meta['date']}"
    max_sw = w - pad_x * 2 - bw - 6
    if d.textlength(sub, font=u_font) > max_sw:
        while sub and d.textlength(sub + "…", font=u_font) > max_sw:
            sub = sub[:-1]
        sub += "…"
    d.text((pad_x + bw + 5, row_y), sub, font=u_font, fill=muted + (255,))
    return box


def render_up_space_list_card(cover_16x9: Image.Image, width: int, meta: dict) -> Image.Image:
    """Authentic mobile Bilibili UP-space 投稿列表 horizontal 16:9 compact card view."""
    h = 282
    card = Image.new("RGB", (width, h), (255, 255, 255))
    d = ImageDraw.Draw(card)

    # Subtle top bar ("播放全部" / "最新发布") matching mobile UP-space投稿 tab
    hdr_h = 50
    hf = load_font(18, 500)
    d.ellipse([24, 15, 44, 35], outline=(251, 114, 153), width=2)
    d.polygon([(31, 20), (31, 30), (39, 25)], fill=(251, 114, 153))
    d.text((54, 14), "播放全部", font=hf, fill=(24, 25, 28))
    sort_txt = "≡ 最新发布"
    sw = d.textlength(sort_txt, font=load_font(16, 420))
    d.text((width - sw - 24, 16), sort_txt, font=load_font(16, 420), fill=(110, 114, 120))
    d.line([(24, hdr_h), (width - 24, hdr_h)], fill=(240, 241, 243), width=1)

    # Active video row (16:9 compact thumbnail + 2-line title + date + play/danmaku)
    tw, th = 264, 148
    tx, ty = 24, hdr_h + 18
    thumb = fit_cover_crop(cover_16x9, tw, th).convert("RGBA")
    # Dark translucent duration pill in bottom-right corner
    df = load_font(14, 500)
    dur_txt = meta["duration"]
    dw = int(d.textlength(dur_txt, font=df))
    pill_w, pill_h = dw + 14, 22
    px0, py0 = tw - pill_w - 8, th - pill_h - 8
    ImageDraw.Draw(thumb).rounded_rectangle([px0, py0, px0 + pill_w, py0 + pill_h], radius=4, fill=(10, 12, 16, 178))
    ImageDraw.Draw(thumb).text((px0 + 7, py0 + 2), dur_txt, font=df, fill=(255, 255, 255, 245))
    tmask = rounded_rect_mask(tw, th, 8, 8, 8, 8)
    card.paste(thumb.convert("RGB"), (tx, ty), tmask)

    # Right text column
    rx = tx + tw + 20
    max_tw = width - rx - 28
    t_font = load_font(23, 460)
    lines = wrap_two_lines(meta["title"], t_font, max_tw)
    ly = ty + 4
    for ln in lines:
        d.text((rx, ly), ln, font=t_font, fill=(24, 25, 28))
        ly += 33

    muted = (148, 153, 160)
    d.text((rx, ty + th - 58), meta["date"], font=load_font(17, 420), fill=muted)
    d.text((rx, ty + th - 26), f"▶ {meta['plays']}      ≡ {meta['danmaku']}", font=load_font(16, 420), fill=muted)
    draw_more_dots(d, width - 30, ty + th - 14, dot_r=2, gap=5, color=muted)

    # Divider + muted skeleton row underneath (mirrors user reference)
    ry2 = ty + th + 18
    d.line([(24, ry2), (width - 24, ry2)], fill=(240, 241, 243), width=1)
    d.rounded_rectangle([24, ry2 + 16, 24 + tw, ry2 + 46], radius=6, fill=(229, 231, 235))
    d.text((rx, ry2 + 18), "干杯！去做喜欢的一切", font=load_font(20, 420), fill=(155, 160, 166))

    return card


def _skeleton_card(d: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int, r: int = 8) -> None:
    """Draw one gray skeleton video card (image area + two title lines)."""
    d.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=(229, 231, 235))
    d.rounded_rectangle([x, y + h + 10, x + w * 0.92, y + h + 26], radius=4, fill=(203, 208, 214))
    d.rounded_rectangle([x, y + h + 34, x + w * 0.62, y + h + 46], radius=4, fill=(224, 227, 231))


def draw_phone_home_bg() -> Image.Image:
    """Synthetic Bilibili phone home-feed skeleton (760x1672, same slot geometry)."""
    W, H = BILI_PHONE_SLOT["W"], BILI_PHONE_SLOT["H"]
    im = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(im)
    # Status bar + search pill + category tabs
    d.rectangle([0, 0, W, 46], fill=(252, 252, 253))
    d.text((20, 14), "9:41", font=load_font(20, 500), fill=(24, 25, 28))
    d.rounded_rectangle([W // 2 - 130, 8, W // 2 + 130, 38], radius=15, fill=(244, 245, 247))
    d.text((W // 2 - 106, 13), "搜索视频、UP主", font=load_font(16, 420), fill=(160, 164, 170))
    tabs = ["关注", "推荐", "热门", "影视", "知识"]
    tx = 24
    for i, t in enumerate(tabs):
        f = load_font(22, 620 if i == 1 else 420)
        d.text((tx, 62), t, font=f, fill=(251, 114, 153) if i == 1 else (120, 124, 130))
        tw = d.textlength(t, font=f)
        if i == 1:
            d.rounded_rectangle([tx, 92, tx + tw, 96], radius=2, fill=(251, 114, 153))
        tx += tw + 34
    d.line([(0, 106), (W, 106)], fill=(240, 241, 243), width=1)
    # Uniform skeleton card grid (active card overdraws its slot later)
    cw, ch = BILI_PHONE_SLOT["w"], BILI_PHONE_SLOT["h"]
    for row in range(4):
        y = 128 + row * (ch + 170)
        if y > H:
            break
        for col in range(2):
            _skeleton_card(d, 8 + col * (cw + 6), y, cw, min(ch, H - y - 60))
    return im


def draw_pc_home_bg() -> Image.Image:
    """Synthetic Bilibili PC home-page skeleton (1520x754, same slot geometry)."""
    W, H = 1520, 754
    im = Image.new("RGB", (W, H), (246, 247, 249))
    d = ImageDraw.Draw(im)
    # Top nav bar
    d.rectangle([0, 0, W, 56], fill=(255, 255, 255))
    d.ellipse([24, 14, 44, 42], fill=(251, 114, 153))
    d.polygon([(30, 21), (30, 35), (42, 28)], fill=(255, 255, 255))
    navs = ["首页", "番剧", "直播", "游戏中心", "会员购", "漫画", "赛事"]
    nx = 72
    for i, t in enumerate(navs):
        f = load_font(20, 560 if i == 0 else 420)
        d.text((nx, 18), t, font=f, fill=(251, 114, 153) if i == 0 else (80, 84, 90))
        nx += d.textlength(t, font=f) + 30
    d.rounded_rectangle([W - 320, 12, W - 24, 44], radius=16, fill=(244, 245, 247))
    d.text((W - 300, 18), "搜索视频、番剧、UP主", font=load_font(16, 420), fill=(160, 164, 170))
    d.line([(0, 56), (W, 56)], fill=(235, 237, 240), width=1)
    # Skeleton grid: 4 columns of 16:9 cards, pitch matches PC slot
    cw, chh = BILI_PC_SLOT["w"], BILI_PC_SLOT["h"]
    for row in range(4):
        y = 88 + row * (chh + 88)
        if y + chh > H:
            break
        for col in range(5):
            x = 100 + col * 300
            if x + cw > W:
                continue
            _skeleton_card(d, x, y, cw, chh, r=6)
    return im


def build_bili_feed_mockup(cover_16x9: Image.Image, cover_4x3: Image.Image,
                           paiban_assets: Path | None, out_path: Path, meta: dict) -> bool:
    """Try real screenshot assets first; fall back to synthetic skeletons."""
    phone_p = paiban_assets / BILI_PHONE_SLOT["bg"] if paiban_assets else None
    pc_p = paiban_assets / BILI_PC_SLOT["bg"] if paiban_assets else None
    mode = "real-screenshot"
    if (not phone_p or not phone_p.exists() or not pc_p or not pc_p.exists()):
        phone_bg, pc_bg = draw_phone_home_bg().convert("RGBA"), draw_pc_home_bg().convert("RGBA")
        mode = "synthetic-fallback"
        if paiban_assets:
            print(f"[INFO] Using SYNTHETIC Bilibili mockup backgrounds "
                  f"(missing bili_phone_bg.png / bili_pc_bg.png under {paiban_assets})")
        else:
            print("[INFO] Using SYNTHETIC Bilibili mockup backgrounds "
                  "(no --paiban-assets given; set ZINE_PAIBAN_ASSETS for real screenshots)")
    else:
        phone_bg = Image.open(phone_p).convert("RGBA")
        pc_bg = Image.open(pc_p).convert("RGBA")
        if phone_bg.size != (BILI_PHONE_SLOT["W"], BILI_PHONE_SLOT["H"]):
            print(f"[WARN] phone bg size {phone_bg.size} != expected {(BILI_PHONE_SLOT['W'], BILI_PHONE_SLOT['H'])}; using synthetic fallback.")
            phone_bg = draw_phone_home_bg().convert("RGBA")
            mode = "synthetic-fallback"
        if pc_bg.size != (BILI_PC_SLOT["W"], BILI_PC_SLOT["H"]):
            print(f"[WARN] pc bg size {pc_bg.size} != expected {(BILI_PC_SLOT['W'], BILI_PC_SLOT['H'])}; using synthetic fallback.")
            pc_bg = draw_pc_home_bg().convert("RGBA")
            mode = "synthetic-fallback"

    # 1. Phone Home 4:3 card + real title box
    ps = BILI_PHONE_SLOT
    ph_card = fit_cover_crop(cover_4x3, ps["w"], ps["h"]).convert("RGBA")
    ph_card = add_bili_bottom_badges(ph_card, meta["plays"], meta["danmaku"], meta["duration"], font_sz=15)
    ph_mask = rounded_rect_mask(ps["w"], ps["h"], ps["r_top"], ps["r_top"], 0, 0)
    ph_card.putalpha(Image.fromarray(np.minimum(np.array(ph_card.split()[3]), np.array(ph_mask)), "L"))
    phone_bg.alpha_composite(ph_card, (ps["x"], ps["y"]))

    pvt = ps["vt"]
    phone_bg.alpha_composite(render_phone_title_box(pvt["w"], pvt["h"], pvt["r_bot"], meta), (pvt["x"], pvt["y"]))

    # 2. PC Home 16:9 card + real title box
    cs = BILI_PC_SLOT
    pc_card = fit_cover_crop(cover_16x9, cs["w"], cs["h"]).convert("RGBA")
    pc_card = add_bili_bottom_badges(pc_card, meta["plays"], meta["danmaku"], meta["duration"], font_sz=11)
    pc_mask = rounded_rect_mask(cs["w"], cs["h"], cs["r"], cs["r"], cs["r"], cs["r"])
    pc_card.putalpha(Image.fromarray(np.minimum(np.array(pc_card.split()[3]), np.array(pc_mask)), "L"))
    pc_bg.alpha_composite(pc_card, (cs["x"], cs["y"]))

    cvt = cs["vt"]
    pc_bg.alpha_composite(render_pc_title_box(cvt["w"], cvt["h"], meta), (cvt["x"], cvt["y"]))

    # Crop tightly around active cards
    phone_crop = phone_bg.crop((0, 560, 760, 1340)).convert("RGB")
    pc_crop = pc_bg.crop((320, 120, 1200, 620)).convert("RGB")

    # Assemble 3-view comparison board
    cw, ch = 1760, 920
    sheet = Image.new("RGB", (cw, ch), (28, 30, 35))
    sd = ImageDraw.Draw(sheet)
    lf = load_font(22, 600)
    sf = load_font(15, 420)

    # Left: Phone 4:3 homepage
    ph_h = 790
    ph_disp = phone_crop.resize((int(round(phone_crop.width * ph_h / phone_crop.height)), ph_h), Image.Resampling.LANCZOS)
    sheet.paste(ph_disp, (36, 76))
    sd.text((36, 34), "1. B站 手机端双列首页实景（4:3 槽位 + 真实标题）", font=lf, fill=(245, 243, 238))

    # Top-right: PC 16:9 homepage
    rx = 36 + ph_disp.width + 48
    right_w = cw - rx - 36
    pc_h = int(round(pc_crop.height * right_w / pc_crop.width))
    pc_h = min(pc_h, 468)
    pc_w = int(round(pc_crop.width * pc_h / pc_crop.height))
    pc_disp = pc_crop.resize((pc_w, pc_h), Image.Resampling.LANCZOS)
    sheet.paste(pc_disp, (rx, 76))
    sd.text((rx, 34), "2. B站 电脑端首页实景（16:9 槽位 + 真实标题）", font=lf, fill=(245, 243, 238))

    # Bottom-right: Mobile UP-space 投稿列表 (16:9 compact horizontal card)
    uy = 76 + pc_h + 52
    sd.text((rx, uy - 36), "3. B站 手机端 UP 主投稿列表（16:9 横排小卡）", font=lf, fill=(255, 224, 100))
    up_card = render_up_space_list_card(cover_16x9, right_w, meta)
    up_mask = rounded_rect_mask(up_card.width, up_card.height, 12, 12, 12, 12)
    sheet.paste(up_card, (rx, uy), up_mask)

    sd.text((36, ch - 32), f"底图来源: {mode}"
                            + (f"（{paiban_assets}）" if mode == "real-screenshot" else "（程序化骨架，几何与真实截图一致）")
                            + "  |  标题/UP信息来自 recipe.json bili_preview", font=sf, fill=(145, 148, 156))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    print(f"Saved 3-view Bilibili feed preview -> {out_path}")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit cover readability, Bilibili safe zones, Anti-抢字, and 3-view feed mockups.")
    parser.add_argument("--cover", required=True, help="Primary rendered cover PNG path.")
    parser.add_argument("--cover-4x3", default="", help="Optional 4:3 cover PNG path for Phone homepage mockup.")
    parser.add_argument("--recipe", default="", help="Optional recipe.json path for text_scrap checks and bili_preview.")
    parser.add_argument("--aspect", default="16x9", help="Aspect key in recipe (default: 16x9).")
    parser.add_argument("--layers-dir", default="", help="Optional layers dir containing 05_hero_subject.png & 06_typography.png.")
    parser.add_argument("--paiban-assets", default=DEFAULT_PAIBAN_ASSETS,
                        help="Optional dir with real Bilibili screenshots bili_phone_bg.png / "
                             "bili_pc_bg.png (read-only). Defaults to $ZINE_PAIBAN_ASSETS; "
                             "omitted -> synthetic skeleton fallback.")
    parser.add_argument("--bili-out", default="", help="Optional output PNG for 3-view Bilibili feed mockup.")
    parser.add_argument("--contrast-warn-ratio", type=float, default=0.65, help="Warn if unoccluded text_scrap contrast >= ratio * title.")
    parser.add_argument("--video-title", default="", help="Override video title for Bilibili mockup.")
    parser.add_argument("--up-name", default="", help="Override UP name for Bilibili mockup.")
    parser.add_argument("--plays", default="", help="Override play count string.")
    parser.add_argument("--danmaku", default="", help="Override danmaku count string.")
    parser.add_argument("--duration", default="", help="Override duration string.")
    parser.add_argument("--date", default="", help="Override publish date string.")
    parser.add_argument("--out", required=True, help="Output audit board PNG path.")
    args = parser.parse_args()

    cover_path = Path(args.cover).resolve()
    cover = Image.open(cover_path).convert("RGB")
    w, h = cover.size
    arr = np.array(cover)

    layers_dir = Path(args.layers_dir).resolve() if args.layers_dir else (cover_path.parent / "layers" / cover_path.stem)
    fg_mask, fg_src = load_foreground_mask(layers_dir, w, h)

    bili_meta = dict(DEFAULT_BILI_META)
    title_box = (int(w * 0.03), int(h * 0.12), int(w * 0.56), int(h * 0.90))
    scrap_boxes = []
    warnings = []
    if args.recipe:
        recipe = json.loads(Path(args.recipe).read_text(encoding="utf-8"))
        bili_meta.update(recipe.get("bili_preview") or {})
        title_box = derive_title_box(recipe.get("typography", {}), args.aspect, w, h)
        for layer in recipe.get("layers", []):
            if layer.get("role") == "text_scrap":
                ov = (layer.get("aspects") or {}).get(args.aspect) or {}
                lx = int(ov.get("x", layer.get("x", 0)))
                ly = int(ov.get("y", layer.get("y", 0)))
                lw = int(ov.get("w", layer.get("w", 400)))
                lh = int(ov.get("h", layer.get("h", round(lw * float(layer.get("audit_h_ratio", 0.28))))))
                scrap_boxes.append((layer.get("id", "text_scrap"), (lx, ly, lx + lw, ly + lh), lw / w))
                if lw / w > 0.34:
                    warnings.append(f"text_scrap '{layer.get('id')}' width={lw}px ({lw/w*100:.1f}% of canvas) > 34% guardrail")

    for k, v in [("title", args.video_title), ("up", args.up_name), ("plays", args.plays),
                 ("danmaku", args.danmaku), ("duration", args.duration), ("date", args.date)]:
        if v:
            bili_meta[k] = v

    t_stats = measure_region_stats(arr, title_box, exclude_mask=None)
    print(f"=== AUDIT: {cover_path.name} ({w}x{h}) ===")
    if fg_mask is not None:
        print(f"Foreground mask active: {fg_src} (measuring unoccluded background pixels only)")
    else:
        print("Foreground mask: none (measuring raw bounding boxes)")
    print(f"Title zone: contrast_span={t_stats['contrast_span']:.1f}, lum_std={t_stats['lum_std']:.1f}, edge={t_stats['edge']:.2f}")

    scrap_results = []
    for name, sbox, w_frac in scrap_boxes:
        ss = measure_region_stats(arr, sbox, exclude_mask=fg_mask)
        if ss["skipped"]:
            print(f"  text_scrap '{name}': w={w_frac*100:.1f}%, visible={ss['visible_pct']:.0f}% -> SKIPPED (mostly occluded)")
            scrap_results.append((name, w_frac, ss, 0.0, "SKIPPED"))
            continue
        ratio = ss["contrast_span"] / max(t_stats["contrast_span"], 1.0)
        flag = "OK" if ratio < args.contrast_warn_ratio else "CHECK (possible 抢字)"
        print(f"  text_scrap '{name}': w={w_frac*100:.1f}%, visible={ss['visible_pct']:.0f}%, contrast={ss['contrast_span']:.1f} ({ratio*100:.0f}% of title), edge={ss['edge']:.2f} -> {flag}")
        if ratio >= args.contrast_warn_ratio:
            warnings.append(f"text_scrap '{name}' unoccluded contrast is {ratio*100:.0f}% of title zone (target < {args.contrast_warn_ratio*100:.0f}%)")
        scrap_results.append((name, w_frac, ss, ratio, flag))

    if warnings:
        print("WARNINGS:")
        for wn in warnings:
            print("  -", wn)
    else:
        print("All Anti-抢字 guardrails PASSED.")

    # Diagnostic board (1920 x 980)
    board = Image.new("RGB", (1920, 980), (22, 22, 26))
    bd = ImageDraw.Draw(board)
    lf = load_font(20, 600)
    sf = load_font(16, 450)

    p1 = cover.copy()
    p1_ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(p1_ov)
    mx, my = int(w * 0.04), int(h * 0.04)
    od.rectangle([mx, my, w - mx, h - my], outline=(90, 210, 255, 190), width=4)
    # Bottom occlusion red zone: 15% of height (conservative across phone/PC feed
    # cards; actual play/danmaku/duration bar sits around 12-22% depending on UI
    # state — keep important content above this line).
    by0 = int(h * 0.85)
    od.rectangle([0, by0, w, h], fill=(255, 60, 80, 62))
    od.line([(0, by0), (w, by0)], fill=(255, 70, 90, 235), width=4)
    if args.aspect == "16x9" or abs(w / h - 16 / 9) < 0.05:
        cx0, cx1 = int(w * 0.125), int(w * 0.875)
        od.rectangle([cx0, 0, cx1, h], outline=(50, 220, 120, 195), width=4)
    od.rectangle(title_box, outline=(110, 240, 200, 175), width=3)
    for _, sbox, _ in scrap_boxes:
        od.rectangle([max(0, sbox[0]), max(0, sbox[1]), min(w, sbox[2]), min(h, sbox[3])], outline=(255, 200, 50, 210), width=3)

    p1 = Image.alpha_composite(p1.convert("RGBA"), p1_ov).convert("RGB")
    p1_r = p1.resize((920, int(round(920 * h / w))), Image.Resampling.LANCZOS)
    if p1_r.height > 520:
        p1_r = p1_r.resize((int(round(520 * w / h)), 520), Image.Resampling.LANCZOS)
    board.paste(p1_r, (24, 48))
    bd.text((24, 18), "1. 安全区(蓝) / 4:3裁切(绿) / 辅字框(黄) / 底栏遮挡(红)", font=lf, fill=(242, 240, 234))

    squint = cover.convert("L").filter(ImageFilter.GaussianBlur(radius=18))
    sq_arr = np.array(squint, dtype=np.float32)
    sq_norm = (sq_arr - sq_arr.min()) / max(1.0, sq_arr.max() - sq_arr.min())
    p2_r = Image.fromarray(np.stack([sq_norm * 255] * 3, axis=-1).astype(np.uint8), "RGB").resize(p1_r.size, Image.Resampling.LANCZOS)
    board.paste(p2_r, (976, 48))
    bd.text((976, 18), "2. 眯眼测试 (Blur 18px)：第一眼焦点应只在主标题与主体", font=lf, fill=(242, 240, 234))

    ty = 610
    bd.text((24, ty - 34), "3. 手机端信息流缩略图盲测：", font=lf, fill=(255, 224, 96))
    t320 = cover.resize((320, int(round(320 * h / w))), Image.Resampling.LANCZOS)
    t180 = cover.resize((180, int(round(180 * h / w))), Image.Resampling.LANCZOS)
    board.paste(t320, (24, ty))
    bd.text((24, ty + t320.height + 8), f"320×{t320.height}（首页双列）", font=sf, fill=(210, 208, 202))
    board.paste(t180, (374, ty))
    bd.text((374, ty + t180.height + 8), f"180×{t180.height}（侧栏/推荐）", font=sf, fill=(210, 208, 202))

    sy = ty
    mask_tag = "前景掩码已启用" if fg_mask is not None else "原始框测"
    bd.text((620, sy), f"Title contrast: {t_stats['contrast_span']:.1f}  |  edge: {t_stats['edge']:.2f}  ({mask_tag})", font=lf, fill=(130, 240, 175))
    sy += 38
    for name, w_frac, ss, ratio, flag in scrap_results:
        if ss["skipped"]:
            bd.text((620, sy), f"• {name}: width={w_frac*100:.1f}%, visible={ss['visible_pct']:.0f}% (前景遮挡，跳过)", font=sf, fill=(170, 172, 180))
        else:
            ok = ratio < args.contrast_warn_ratio
            bd.text((620, sy), f"• {name}: width={w_frac*100:.1f}%, vis={ss['visible_pct']:.0f}%, contrast={ss['contrast_span']:.1f} ({ratio*100:.0f}% of title)", font=sf, fill=(140, 230, 170) if ok else (255, 110, 110))
        sy += 28
    sy += 12
    bd.text((620, sy), "PASS — 防抢字检测通过（无告警）" if not warnings else f"WARNINGS: {len(warnings)} 项建议收紧",
            font=lf, fill=(130, 240, 175) if not warnings else (255, 180, 70))

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    board.save(out_path)
    print(f"Saved audit board -> {out_path}")

    if args.bili_out:
        cover_4x3 = Image.open(args.cover_4x3).convert("RGB") if args.cover_4x3 else cover
        paiban = Path(args.paiban_assets) if args.paiban_assets else None
        build_bili_feed_mockup(cover, cover_4x3, paiban, Path(args.bili_out), bili_meta)


if __name__ == "__main__":
    main()
