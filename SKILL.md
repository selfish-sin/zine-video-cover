---
name: zine-video-cover
description: >-
  Semi-automated, human-in-the-loop workflow for crafting Bilibili / YouTube cultural-critique,
  anime-essay, and zine/collage video covers (16:9 and 4:3). Use when the user asks to design or
  iterate a 视频封面, 漫评/杂谈/文化评论封面, 拼贴风/杂志剪报风封面, 防抢字排版, 抠图摆正打黑条,
  or build/audit multi-aspect covers with separated RGBA layers and real Bilibili feed previews.
---

# Zine Video Cover (半自动拼贴封面协作工作流)

A **human-in-the-loop (半自动化)** cover-making workflow. Never run it as a blind one-click pipeline: the **human** owns tone, metaphor, asset selection, stop-calls, and final feed balance; the **Agent** executes extraction, cutouts, declarative JSON collage, Anti-抢字 separation, dual-aspect re-layout, and real Bilibili feed audits.

**Core Policy on Diffusion Models**: Never generate a complete video cover with baked text. When AI image generation is needed, generate **single isolated elements on a plain matte solid background only**, after confirming the API endpoint, model, and prompt with the user.

---

## 6-Stage Workflow (5 Mandatory Confirmation Gates)

### Stage 1 — 读片与范式定调 → `[确认点 1]`
1. Inspect chapters, subtitles, or script notes (use [scripts/extract_elements.py](./scripts/extract_elements.py) `--chapters`; if the video has burned-in subtitles only and no script, optionally run the `hard-subtitle-extract` skill).
2. Summarize the video's core tension and propose 1–2 directions from the 4 paradigms in [references/design-dimensions-and-presets.md](./references/design-dimensions-and-presets.md).
3. Lock the chosen paradigm and an explicit **"绝不要"黑名单** (e.g., no PPT cards/lines, no poster-style vertical English labels, no hollow watermarks, no pandering oversized smiles).

### Stage 2 — 文案瘦身与视觉母题锁定 → `[确认点 2]`
1. Trim the **main title** (ideally 2–6 chars split into 2 contrasting tiers) and a **mobile-readable subtitle** (wrap to 2 lines if needed; avoid hollow `XX与XX` slogans).
2. Lock one recurring **visual motif** across the cover (e.g., straightened faces + stark black censor bars).
3. Confirm final copy before laying out pixels.

### Stage 3 — 三渠道素材收集 → `[确认点 3]`
Follow the sourcing priority and guardrails in [references/element-sourcing-and-ai-policy.md](./references/element-sourcing-and-ai-policy.md):
1. **视频抽帧（首选）**: Run [scripts/extract_elements.py](./scripts/extract_elements.py) `--times` or `--interval` to build a contact sheet; extract clean crops via `--clips-json` removing burned-in subtitles, TV badges, calendar dates, and sensitive/victim text.
2. **上网检索（档案与真人）**: Fetch relevant historical materials or public portraits (e.g., Wikimedia Commons). Record source URLs and attribution notes.
3. **AI 生成孤立单元素（按需补缺）**: **MUST confirm API Base URL, auth env var, model ID, size, and prompt BEFORE calling.** Use [scripts/generate_element.py](./scripts/generate_element.py) `--dry-run` first to show the sanitized payload. When the endpoint supports it (e.g. `gpt-image-2.6-flare` / `gpt-image-2.6-sunburst`), the helper can also take reference photos (`--image`, ≤16), `--mask` / `--markup` annotation edits, multi-turn edit state (`--encrypted-edit-state` / `--previous-request-id`), and return native transparent PNGs (`--background transparent`), SVG or GIF — see the sourcing reference for exact flags and caveats.

### Stage 4 — 抠图摆正与独立验图 → `[确认点 4]`
1. Run [scripts/cutout_subject.py](./scripts/cutout_subject.py) (`--mode white_bg` for illustrations/book covers, `--mode solid_bg` for diffusion-generated elements, or `--mode complex_bg` for photos with busy backgrounds — the latter needs the optional `rembg` package). Supports `--remove-hue-range`, `--roi-poly`, `--patch-poly`, `--rotate-deg`, `--censor-bar` / `--auto-eyes-bar`, and `--sticker-rim`.
2. **Always inspect the checkerboard/dark preview image** (`--preview`) with `read_file` before compositing — check sleeves, hair strands, stray specks, halo, eye levelness, and censor bar placement. If `--auto-eyes-bar` fails to find eyes, do NOT ship the portrait: pass an explicit `--censor-bar` or drop the element.

### Stage 5 — 声明式拼贴 + 防抢字 + 真实双端质检 → `[确认点 5]`
1. Author a `recipe.json` referencing the 8 dimensions in [references/design-dimensions-and-presets.md](./references/design-dimensions-and-presets.md) and Anti-抢字 defaults in [references/anti-steal-and-audit.md](./references/anti-steal-and-audit.md). Optional art lettering: per-element `font` swap plus `style` (`stroke` / `gradient` / `texture`) — see §5 of the design reference.
2. Render covers **and** separated RGBA layers:
   ```powershell
   python scripts/compose_zine_cover.py --recipe recipe.json --out-dir output --export-layers
   ```
3. Run quantitative Anti-抢字 + safe-zone + Bilibili feed mockup audit. The mockup uses real screenshot assets when available — set `ZINE_PAIBAN_ASSETS` to the bundled [`paiban-assistant/assets/`](./paiban-assistant/assets/) folder (contains `bili_phone_bg.png` 760×1672 and `bili_pc_bg.png` 1520×754) — otherwise it draws built-in synthetic UI skeletons with identical slot geometry:
   ```powershell
   python scripts/audit_cover.py `
     --cover output/<stem>_16x9.png `
     --cover-4x3 output/<stem>_4x3.png `
     --recipe recipe.json --aspect 16x9 `
     --out output/audit_16x9.png `
     --bili-out output/preview_bili_feed.png
   ```
4. Visually inspect the rendered covers, `audit_16x9.png`, and `preview_bili_feed.png` via `read_file`. Optionally load candidates into the bundled interactive tool [`paiban-assistant/`](./paiban-assistant/) (`python paiban-assistant/server.py`, then open `http://127.0.0.1:8777/` — keys `1–6` switch candidates) for A/B comparison. Iterate `recipe.json` until text balance, center weight, and Anti-抢字 checks all pass.

### Stage 6 — 双比例独立重排与分层交付
- Deliver **independent `16:9` (`1920×1080`) and `4:3` (`1440×1080`)** PNGs (never naive center-crop 16:9 into 4:3).
- Add **platform presets** when the target site is known: `--preset bili` exports 1920×1080 PNG (≤5MB) and `--preset youtube` exports 1280×720 JPEG squeezed under the 2MB limit by automatic quality search.
- Deliver **6 aligned transparent RGBA layers** (`01_bg_paper.png` … `06_typography.png`) under `output/layers/<stem>/` for optional Photoshop/Krita/Affinity hand finishing.
- Report any external Wikimedia/third-party attribution notes clearly.

---

## 8-Dimension Quick Checklist
See [references/design-dimensions-and-presets.md](./references/design-dimensions-and-presets.md) for details:
1. **文案 (Copy)** · 2. **构图与重心 (Composition)** · 3. **背景与底材 (Backdrop)** · 4. **主体与元素 (Subjects/Props)** · 5. **字体与防抢字 (Typography & Anti-抢字)** · 6. **色彩与影调 (Color/Grade)** · 7. **平台与小图可读性 (Platform/Thumbnails)** · 8. **手工衔接与合规 (Handoff & Ethics)**

## 5 Iron Anti-Patterns
1. **No PPT / AI-template clutter** — no default eyebrow dashes, vertical dividers, rounded info cards, or poster-style vertical English labels.
2. **No clickbait pandering** — serious essays keep dignity; don't slap giant grinning faces or neon slashes over half the frame.
3. **Anti-抢字 before piling elements** — photos can be dense; background *text* must be shrunk, ink-lifted, softened, and veiled.
4. **Never skip real-feed preview** — desktop fullscreen lies; check Bilibili Phone (4:3) and PC (16:9) slots + bottom play/duration bar.
5. **No full-cover diffusion output** — AI generates isolated single elements only; composition stays deterministic and editable.

---

## Scripts & Worked Example
- [scripts/extract_elements.py](./scripts/extract_elements.py) — chapters, contact sheets, cropped clips
- [scripts/cutout_subject.py](./scripts/cutout_subject.py) — `white_bg`/`solid_bg` cutouts, straightening, censor bars, sticker rims
- [scripts/generate_element.py](./scripts/generate_element.py) — endpoint-agnostic AI single-element helper: generate/edit, reference photos, markup/mask, transparent PNG, SVG/GIF, `--dry-run`, `.meta.json`
- [scripts/compose_zine_cover.py](./scripts/compose_zine_cover.py) — declarative JSON collage engine + `--export-layers`
- [scripts/audit_cover.py](./scripts/audit_cover.py) — foreground-masked Anti-抢字 audit + real Bilibili feed mockup
- [scripts/font_resolver.py](./scripts/font_resolver.py) — shared CJK font lookup (bundled → system fallback) used by compose/audit
- [examples/oreimo-demo/README.md](./examples/oreimo-demo/README.md) — full 《被允许的御宅》 worked demo (`recipe.json`, assets, `run_demo.ps1`)
