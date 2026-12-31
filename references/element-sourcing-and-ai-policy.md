# 三渠道素材获取、AI 单元素生成策略与后期衔接

素材收集严格按以下优先级推进，确保封面与成片调性一致、信息真实、伦理得体：

---

## 渠道 1：从视频里提取（最高优先级，零封面欺诈）

使用 [scripts/extract_elements.py](../scripts/extract_elements.py)：

1. **读章节与元信息**：`--chapters` 导出 `chapters.json`，快速看清全片结构与论点转折。
2. **抽样生成联系表**：`--times 10,120,240,...` 或 `--interval 45` 出带时间码网格图，由**人工确认挑选**要用的帧。
3. **精准裁出干净片段**：通过 `--clips-json` 批量裁剪，务必检查并裁掉：
   - 原片底部硬字幕与顶部小标题
   - 电视台/平台角落台标（如 `二期 第7话`）
   - 破坏时代感的现代日历/水印文字（如 `CALENDAR 2020`）
   - 旧报里的**案件受害者姓名/煽动性犯罪副标**（保留时代主报头与象征性档案照片即可）

---

## 渠道 2：上网查找（档案、报刊与相关真人肖像）

仅找与本片论点**直接相关**的真实素材（如文中引用的批评家、学者、历史活动照片）：
- **首选公开授权源**：如 Wikimedia Commons（优先 CC0 / CC BY）。
- **必须记录来源与署名要求**：在交付说明中列出外部图片文件名、链接与协议，提醒用户公开发布时按需署名。
- **肖像处理原则**：是否加审查黑条、统一为黑白网点，按本片视觉母题决定并在 `[确认点 2/3]` 与用户确认；如需精确打码，先输出坐标网格再写 `censor_bar: [x0, y0, x1, y1]`。

---

## 渠道 3：AI 生图（严格限定为“孤立单元素工厂”）

**禁止**让扩散模型直接生成带文字的整张视频封面。只在成片和公开资料里缺少某个**质感/道具/剪影/纹样**时，才用 AI 生成孤立单元素，再拼贴进确定性构图。中文标题永远走 `compose_zine_cover.py`。

### 调用前强制确认清单（未确认前不发任何网络请求）
每次准备调用生图 API 时，Agent 必须先向用户确认：
1. **API 端点 Base URL**（如 `https://api.openai.com/v1` 或某 OpenAI 兼容网关）
2. **鉴权环境变量名**（**绝不把明文 API Key 写死进脚本或 SKILL.md**）
3. **具体模型 ID**（如 `gpt-image-2.6-flare` 快速迭代 / `gpt-image-2.6-sunburst` 精细终稿）
4. **画面风格与背景要求**（默认：纯色哑光浅灰/纯白背景、单个孤立物体、留白充足、无文字无水印无投影）
5. **输出格式、尺寸与张数**（默认 `png`、`1024×1024`、`n=1`）
6. **若使用参考图/标注/遮罩**：列明输入文件、要改什么、必须保留什么

确认前先跑 `--dry-run` 展示脱敏请求体（内联 base64 会折叠成 `<N chars>`，不发网络请求）：
```powershell
python scripts/generate_element.py `
  --base-url "https://api.openai.com/v1" `
  --api-key-env "IMAGE_API_KEY" `
  --model "gpt-image-2.6-sunburst" `
  --prompt "vintage worn Japanese VHS cassette tape, realistic editorial prop" `
  --auto-append-isolation `
  --out assets/vhs_prop.png `
  --dry-run
```

### 生成 / 编辑能力（`generate_element.py`，需端点支持）

参数按 `gpt-image-2.6-*`（Flare / Sunburst）文档设计；旧模型或网关不支持某参数时会报 400，按报错逐项去掉即可。

| 需求 | CLI | 说明 |
|---|---|---|
| 文生图 | 默认 | `POST /images/generations`；`--prompt` ≤32000 字符 |
| 参考照片编辑 | `--image <path>`（可重复，≤16） | 自动切 `POST /images/edits`；本地文件转 base64 data URL，也接受 URL |
| 局部重绘 | `--mask <path>` | 与 `--markup` 互斥 |
| 标注引导编辑 | `--markup <透明 PNG>` | 叠在第一张图上标出要改处；GPT-Image 2.5/2.6 支持，不能与 `--mask` 同用 |
| 多轮一致编辑 | `--encrypted-edit-state <state>`（并把上一张图放在 `--image` 第一位）；或 `--previous-request-id <id>` + `--store` | 后者依赖项目的 stored-edit 权限 |
| 透明底直出 | `--background transparent --output-format png`（或 `webp`） | 2.6 原生支持；**可直接进 `recipe.json`，跳过抠图** |
| SVG 输出 | `--output-format svg`（可选 `--svg-model` / `--svg-reasoning`） | 文档写明：顶层模型先生成**参考位图**，再由 SVG 作者模型产出 SVG；需 SVG 权限、`n=1`。**不保证文字可编辑**，别拿它排中文主标题；适合装饰纹样/图标 |
| GIF 输出 | `--output-format gif --frame-count 2..16 --frame-duration-ms ≥20` | 动态贴纸/装饰，不是封面交付物 |
| 其它参数 | `--quality low..max`、`--complexity low/medium/high`、`--moderation`、`--n 1..10`、`--size WxH`、`--safety-identifier` | 自定义尺寸文档限制：16 的倍数、边 ≤3840、比例 1:3–3:1、总像素 65.5 万–829 万（超界只告警不拦截） |
| 元数据 | 自动写 `<out>.meta.json`（或 `--meta-out`） | 含脱敏请求、响应 usage、每张的 `encrypted_edit_state` 等 |

注意：GPT 图模型只回 `b64_json`；第三方网关对 JSON `images` 数组 / `markup` / SVG 透传参差不齐，新参数首次使用务必实跑一张验证。官方 API 可能要求组织验证。

参考图编辑示例（先 dry-run，key 从环境变量读）：
```powershell
python scripts/generate_element.py `
  --base-url "https://api.openai.com/v1" --api-key-env "IMAGE_API_KEY" `
  --model "gpt-image-2.6-sunburst" `
  --prompt "Keep the subject's face and clothes; replace the background with a plain flat matte light-gray studio sweep; no text." `
  --image assets/ref_photo.jpg --markup assets/markup.png `
  --out assets/refined.png --dry-run
```

拿到图后：
- **非透明底** → 交给抠图脚本转为透明 PNG，再写进 `recipe.json`：
```powershell
python scripts/cutout_subject.py `
  --mode solid_bg `
  --input assets/vhs_prop.png `
  --output assets/vhs_prop_cut.png `
  --preview assets/vhs_prop_check.png
```
- **透明底（`--background transparent`）** → 目检边缘后**直接**写进 `recipe.json`，无需抠图。
- SVG / GIF 不进主封面流程；SVG 只作装饰件或图标，需要时自行 raster 化。

> 若走本机 ComfyUI（如已有 `comfyui-anime2real-prompt`），同样遵循“纯色哑光底 + 单元素 + 无文字”原则。

---

## 手工后期衔接（Photoshop / Krita / Affinity）

运行 `compose_zine_cover.py --export-layers` 后，`output/layers/<stem>/` 下会生成 6 张完全对齐画布尺寸的透明 RGBA PNG：
1. `01_bg_paper.png` — 哑光纸纹/暗桌底材
2. `02_collage_back.png` — 淡绿笔触幽灵层、背景旧报/照片/胶带（已分级微虚化）
3. `03_portraits_mid.png` — 中景真人肖像（含黑条）与副角色眼神条
4. `04_atmosphere_veil.png` — 全局薄雾压层 + 标题区柔化底垫
5. `05_hero_subject.png` — 前景锐利主角抠图（含白边与投影）
6. `06_typography.png` — 前景主标纸条、粗墨大字与反白副标

直接拖进 PS/Krita 即可单独调某一层的不透明度、位置、色调或替换字体，无需推倒重做。
