# Demo：《被允许的御宅》影印剪报拼贴封面

这是一个可直接复现的完整示范工程，展示如何用 `zine-video-cover` 的声明式 `recipe.json` 一次性生成 **米白 / 暗桌 × 16:9 / 4:3** 四张封面、6 层透明 PNG 图层、防抢字质检板，以及 B 站手机/电脑首页信息流预览图（无真实截图时自动用内置自绘骨架兜底）。

## 目录结构
- `assets/` — 14 张已完成裁剪与抠图的纯净素材（桐乃无瑕抠图、1969/1989 旧报裁片、Comiket、大塚英志、东浩纪、黑猫局部、手写绿字原帧）
- `recipe.json` — 声明式版式、防抢字参数、双端独立坐标与黑条坐标
- `run_demo.ps1` — Windows 一键渲染与质检脚本
- `output/` — 运行产物（4 张封面 + `layers/` 透明图层 + `audit_*.png` + `preview_bili_feed_*.png`）

## 一键运行

```powershell
powershell -ExecutionPolicy Bypass -File "<repo>/examples/oreimo-demo/run_demo.ps1"
```

## 用在新视频上的做法
1. 复制本目录为 `examples/<new-video>/`；
2. 用 `scripts/extract_elements.py` 和 `scripts/cutout_subject.py` 准备自己的素材放入 `assets/`；
3. 改写 `recipe.json` 里的文案、图层路径、`censor_bar` 和 `16x9` / `4x3` 坐标；
4. 运行合成与审计脚本，在 `preview_bili_feed_*.png` 和 `audit_*.png` 里检查手机双列重心、底栏遮挡与防抢字读数。

## 素材来源说明
- 除 `clip_otsuka_wiki.png` 取自 Wikimedia Commons（[File:大塚英志.jpg](https://commons.wikimedia.org/wiki/File:%E5%A4%A7%E5%A1%9A%E8%8B%B1%E5%BF%97.jpg)）外，其余素材均提取自原示范视频。公开发布时请按 Wikimedia Commons 对应协议留意署名要求。
- 预览底图模式：设 `ZINE_PAIBAN_ASSETS` 指向含 `bili_phone_bg.png`（760×1672）与 `bili_pc_bg.png`（1520×754）真实 B 站截图的文件夹即为真实截图模式；不设则用内置自绘骨架，槽位几何一致。
