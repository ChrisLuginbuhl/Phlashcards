"""Draws static/img/icon-180.png (the home-screen icon). Run once: python tools/make_icon.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

out = Path(__file__).resolve().parent.parent / "static" / "img" / "icon-180.png"
out.parent.mkdir(parents=True, exist_ok=True)
S, green, paper = 180, (47, 107, 79), (246, 243, 236)
im = Image.new("RGB", (S, S), green)
d = ImageDraw.Draw(im)
d.rounded_rectangle((38, 46, 142, 134), radius=12, fill=paper)
d.rounded_rectangle((52, 34, 156, 122), radius=12, outline=paper, width=6)
try:
    font = ImageFont.truetype("DejaVuSans-Bold.ttf", 54)
except OSError:
    font = ImageFont.load_default()
d.text((90, 92), "P", font=font, fill=green, anchor="mm")
im.save(out)
print(f"Wrote {out}")
