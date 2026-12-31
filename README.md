# zine-video-cover

Semi-automated, human-in-the-loop workflow for crafting **Bilibili / YouTube** cultural-critique, anime-essay, and zine/collage **video covers** — as a generic, agent-agnostic Skill (usable with any coding agent that reads `SKILL.md`).

- **Dual aspect**: independent 16:9 (1920×1080) and 4:3 (1440×1080) layouts — never a naive center-crop.
- **Anti-抢字 (anti-text-stealing)**: background text is quantitatively audited against the title zone (blur / ink-floor / veil / wash layering).
- **Feed preview**: Bilibili phone/PC feed mockups from real screenshots (bundled in [`paiban-assistant/assets/`](paiban-assistant/assets/) — set `ZINE_PAIBAN_ASSETS` there) or built-in synthetic skeletons.
- **Platform presets**: `--preset bili` (1920×1080 PNG ≤5MB) and `--preset youtube` (1280×720 JPEG ≤2MB, auto quality search).
- **Layered delivery**: 6 aligned transparent RGBA layers for Photoshop/Krita hand finishing.
- **Portable fonts**: bundled Noto Serif SC / Sans SC + art fonts 得意黑 Smiley Sans & 霞鹜文楷 (all SIL OFL — see [assets/fonts/FONT-LICENSES.md](assets/fonts/FONT-LICENSES.md)); falls back to system CJK fonts automatically.
- **Art lettering**: deterministic per-element `font` swap + stroke / gradient / texture-fill typography effects (see [references/design-dimensions-and-presets.md §5](references/design-dimensions-and-presets.md)).
- **AI element helper (optional)**: endpoint-agnostic [`scripts/generate_element.py`](scripts/generate_element.py) — text-to-image or reference-photo edits (mask / transparent-PNG markup), multi-turn edit state, native transparent cutouts, SVG/GIF output, `--dry-run` + `.meta.json`; policy and flags in [references/element-sourcing-and-ai-policy.md](references/element-sourcing-and-ai-policy.md).

## Requirements

- Python 3.10+ with `pillow`, `numpy`, `opencv-python` (headless fine): `pip install -r requirements.txt`
- Optional: `ffmpeg`/`ffprobe` on PATH (video extraction only); `rembg` + `onnxruntime` (complex-background photo matting only)
- Fonts are bundled under [`assets/fonts/`](assets/fonts/) (Noto Serif/Sans SC + art fonts 得意黑 & 霞鹜文楷, all SIL OFL — see [assets/fonts/FONT-LICENSES.md](assets/fonts/FONT-LICENSES.md)). Override per element with `font` in the recipe, per kind with `font_serif` / `font_sans`, or globally with `ZINE_FONT_SERIF` / `ZINE_FONT_SANS`; system CJK fonts are the last-resort fallback.
- Note on repo size: the clone is large (~190MB) because the OFL fonts (~70MB) and the worked-example assets/output are versioned together — the code itself is under 200KB.

## Usage

Entry point for agents: [SKILL.md](SKILL.md) (6-stage workflow with 5 human confirmation gates).
Full worked example: [examples/oreimo-demo/README.md](examples/oreimo-demo/README.md) — reproduce everything with its `run_demo.ps1`.

**Bundled companion tool**: [paiban-assistant/](paiban-assistant/) (智排版) — a local interactive layout & Bilibili-cover-preview web app (A/B compare, dual-device framing, real-screenshot title zones). Offline features work with zero config; AI layout features need your own API key (see its README).

```bash
# render covers + RGBA layers + platform deliverables
python scripts/compose_zine_cover.py --recipe recipe.json --out-dir output --export-layers --preset bili,youtube

# quantitative anti-抢字 audit + Bilibili feed mockup (synthetic fallback if no screenshots)
python scripts/audit_cover.py --cover output/xxx_16x9.png --cover-4x3 output/xxx_4x3.png \
  --recipe recipe.json --aspect 16x9 --out output/audit_16x9.png --bili-out output/preview_bili_feed.png
```

## License

- Code: [MIT](LICENSE)
- Bundled fonts (`assets/fonts/`): SIL Open Font License 1.1 ([OFL.txt](assets/fonts/OFL.txt))
