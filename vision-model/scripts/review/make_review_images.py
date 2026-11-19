"""Export every labelled tile as a side-by-side JPEG (raw | with boxes) so teammates can
swipe through them in any image viewer and check the labels.

Usage:  ../.venv/bin/python scripts/review/make_review_images.py
Output: "images to review by teammates/"
          01_labelled/   tiles with jessr boxes (numbered boxes, red)
          02_background/ tiles labelled as empty (check that they really hold no dike)
          review_sheet.csv  one line per image: fill in ok / fix + a note
"""
import csv
import json
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
LB = ROOT / "dataset" / "labeling"
TILES = ROOT / "dataset" / "highres"
OUT = ROOT / "images to review by teammates"

try:
    FONT = ImageFont.truetype("DejaVuSans-Bold.ttf", 18)
    SMALL = ImageFont.truetype("DejaVuSans-Bold.ttf", 14)
except OSError:
    FONT = SMALL = ImageFont.load_default()


def boxes_of(lab):
    out = []
    for line in lab.read_text().splitlines():
        if line.strip():
            _, cx, cy, w, h = map(float, line.split())
            out.append(((cx - w / 2) * 640, (cy - h / 2) * 640, (cx + w / 2) * 640, (cy + h / 2) * 640))
    return out


def render(f, boxes):
    raw = Image.open(TILES / f).convert("RGB")
    lab = raw.copy()
    d = ImageDraw.Draw(lab)
    for i, b in enumerate(boxes, 1):
        d.rectangle(b, outline=(255, 40, 40), width=3)
        tx, ty = b[0] + 2, max(b[1] - 17, 0)
        d.rectangle([tx - 2, ty, tx + 8 + 9 * len(str(i)), ty + 16], fill=(255, 40, 40))
        d.text((tx, ty), str(i), fill="white", font=SMALL)
    canvas = Image.new("RGB", (1290, 680), (25, 25, 25))
    canvas.paste(raw, (0, 40))
    canvas.paste(lab, (650, 40))
    d = ImageDraw.Draw(canvas)
    title = f"{Path(f).stem}   |   {len(boxes)} box(es)" if boxes else f"{Path(f).stem}   |   BACKGROUND (should contain no dike)"
    d.text((10, 10), title, fill="white", font=FONT)
    d.text((660, 10), "labels", fill=(255, 120, 120), font=FONT)
    return canvas


def main():
    done = json.load(open(LB / "done.json"))
    skipped = json.load(open(LB / "skipped.json"))
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "01_labelled").mkdir(parents=True)
    (OUT / "02_background").mkdir(parents=True)
    rows = []
    for f in done:
        lab = LB / "labels" / f"{Path(f).stem}.txt"
        if f in skipped or not lab.exists():
            continue
        boxes = boxes_of(lab)
        sub = "01_labelled" if boxes else "02_background"
        n = len(list((OUT / sub).iterdir())) + 1
        name = f"{n:02d}_{Path(f).stem}.jpg"
        render(f, boxes).save(OUT / sub / name, quality=90)
        rows.append({"image": f"{sub}/{name}", "tile": f, "boxes": len(boxes),
                     "verdict (ok / fix)": "", "note (e.g. box 3 wrong, dike missing bottom-left)": ""})
    with open(OUT / "review_sheet.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{sum(r['boxes'] > 0 for r in rows)} labelled + {sum(r['boxes'] == 0 for r in rows)} background -> {OUT}")


if __name__ == "__main__":
    main()
