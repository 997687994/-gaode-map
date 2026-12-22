# -*- coding: utf-8 -*-
"""临时：27 张核查图缩略图拼成网格 overview.png，带序号。"""
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(r"D:\叠图智能地图")
OUT = ROOT / "data" / "reports" / "sample_check"
meta = json.loads((OUT / "_meta.json").read_text(encoding="utf-8"))

VERDICT = {
    1: "通过", 2: "存疑", 3: "通过", 4: "通过", 5: "存疑", 6: "存疑", 7: "通过",
    8: "通过", 9: "通过", 10: "通过", 11: "通过", 12: "存疑", 13: "通过", 14: "不通过",
    15: "通过", 16: "通过", 17: "通过", 18: "通过", 19: "通过", 20: "通过", 21: "通过",
    22: "通过", 23: "通过", 24: "通过", 25: "通过", 26: "存疑", 27: "通过",
}
for m in meta:
    m["verdict"] = VERDICT[m["idx"]]

COLS = 5
CELL_W, CELL_H = 280, 350
PAD = 10
FONT_PATH = "C:/Windows/Fonts/msyh.ttc"
badge = ImageFont.truetype(FONT_PATH, 20)

rows = (len(meta) + COLS - 1) // COLS
W = COLS * CELL_W + (COLS + 1) * PAD
H = rows * CELL_H + (rows + 1) * PAD + 40
canvas = Image.new("RGB", (W, H), "white")
d = ImageDraw.Draw(canvas)
d.text((PAD, 10), "四至划片块人工核查 · 27 块缩略图（序号对应 report.md）",
        font=ImageFont.truetype(FONT_PATH, 22), fill="black")

for i, m in enumerate(meta):
    img = Image.open(OUT / m["file"]).convert("RGB")
    img.thumbnail((CELL_W - 8, CELL_H - 34))
    r, c = divmod(i, COLS)
    x = PAD + c * (CELL_W + PAD)
    y = 40 + PAD + r * (CELL_H + PAD)
    canvas.paste(img, (x + 4, y + 26))
    # 序号徽章
    d.rectangle([x, y, x + 44, y + 26], fill="#1E88E5")
    d.text((x + 8, y + 3), f"{m['idx']:02d}", font=badge, fill="white")
    # 判定色点
    verdict_color = {"通过": "#2E7D32", "存疑": "#F9A825", "不通过": "#C62828"}[m.get("verdict", "存疑")]
    d.ellipse([x + CELL_W - 26, y + 6, x + CELL_W - 10, y + 22], fill=verdict_color)

canvas.save(OUT / "overview.png")
print("saved", OUT / "overview.png", canvas.size)
