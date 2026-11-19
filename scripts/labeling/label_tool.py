"""Helper for pre-labelling the selected tiles (class 0 = jessr / check dam).

  sheet N                 -> 2x2 contact sheet of batch N (4 tiles) with a 64 px grid
  zoom FILE x0 y0 x1 y1   -> 2x crop of a tile region with a 32 px grid
  save '<json>'           -> record one batch: [{"file": "...", "boxes": [[x0,y0,x1,y1,conf],...]}]
                             boxes with conf >= 0.8 go to labels/, others to review.json
  preview FILE            -> tile with its saved boxes (red) and review boxes (yellow)
  status                  -> progress

Outputs in dataset/labeling/: labels/<tile>.txt (YOLO format), review.json, done.json
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
LB = ROOT / "dataset" / "labeling"
TILES = ROOT / "dataset" / "highres"
SCRATCH = Path("/tmp/claude-1000/-home-jesser-Bureau-workspace-storage-HACK4Earth-prep/"
               "f179cd5c-00a1-4f92-b394-9ddb395a48a8/scratchpad/sheets")
SCRATCH.mkdir(parents=True, exist_ok=True)
SEL = json.load(open(LB / "selection.json"))
CONF_MIN = 0.6


def load_json(name, default):
    p = LB / name
    return json.load(open(p)) if p.exists() else default


def grid(img, step, off=(0, 0), scale=1, color=(255, 255, 255)):
    d = ImageDraw.Draw(img)
    w, h = img.size
    for v in range(0, 640 + step, step):
        X = (v - off[0]) * scale
        Y = (v - off[1]) * scale
        if 0 <= X < w:
            d.line([(X, 0), (X, h)], fill=color)
            d.text((X + 2, 2), str(v), fill=(255, 255, 0))
        if 0 <= Y < h:
            d.line([(0, Y), (w, Y)], fill=color)
            d.text((2, Y + 2), str(v), fill=(255, 255, 0))
    return img


def sheet(n):
    batch = SEL[n * 4:(n + 1) * 4]
    canvas = Image.new("RGB", (1290, 1290), "white")
    for i, r in enumerate(batch):
        im = grid(Image.open(TILES / r["file"]).convert("RGB"), 64)
        d = ImageDraw.Draw(im)
        d.rectangle([500, 620, 640, 640], fill=(0, 0, 0))
        d.text((504, 624), f"{i}: {Path(r['file']).stem}", fill=(0, 255, 0))
        canvas.paste(im, ((i % 2) * 650, (i // 2) * 650))
    out = SCRATCH / f"sheet_{n:03d}.png"
    canvas.save(out)
    print(out)
    for i, r in enumerate(batch):
        print(i, r["file"], r["role"], "osm_dam" if r["osm_dam"] else "")


def zoom(f, x0, y0, x1, y1):
    im = Image.open(TILES / f).convert("RGB").crop((x0, y0, x1, y1))
    im = im.resize(((x1 - x0) * 2, (y1 - y0) * 2), Image.LANCZOS)
    grid(im, 32, (x0, y0), 2)
    out = SCRATCH / f"zoom_{Path(f).stem}_{y0}.png"
    im.save(out)
    print(out)


def save(payload):
    review = load_json("review.json", {})
    done = load_json("done.json", [])
    (LB / "labels").mkdir(exist_ok=True)
    for item in json.loads(payload):
        f = item["file"]
        stem = Path(f).stem
        sure = [b for b in item.get("boxes", []) if b[4] >= CONF_MIN]
        unsure = [b for b in item.get("boxes", []) if b[4] < CONF_MIN]
        lines = []
        for x0, y0, x1, y1, _ in sure:
            cx, cy = (x0 + x1) / 2 / 640, (y0 + y1) / 2 / 640
            w, h = (x1 - x0) / 640, (y1 - y0) / 640
            lines.append(f"0 {cx:.5f} {cy:.5f} {w:.5f} {h:.5f}")
        if item.get("skip"):
            # Structures visible but too faint to box: exclude the tile from training
            # (an empty label file would teach YOLO that dikes are background).
            (LB / "labels" / f"{stem}.txt").unlink(missing_ok=True)
            skipped = load_json("skipped.json", {})
            skipped[f] = item.get("note", "")
            (LB / "skipped.json").write_text(json.dumps(skipped, indent=1))
            if f not in done:
                done.append(f)
            print(f"{stem}: skipped")
            continue
        (LB / "labels" / f"{stem}.txt").write_text("\n".join(lines) + ("\n" if lines else ""))
        skipped = load_json("skipped.json", {})
        if skipped.pop(f, None) is not None:  # labelled after an earlier skip
            (LB / "skipped.json").write_text(json.dumps(skipped, indent=1))
        if unsure:
            review[f] = {"boxes": unsure, "note": item.get("note", "")}
        else:
            review.pop(f, None)
        if f not in done:
            done.append(f)
        print(f"{stem}: {len(sure)} label(s), {len(unsure)} to review")
    (LB / "review.json").write_text(json.dumps(review, indent=1))
    (LB / "done.json").write_text(json.dumps(done, indent=1))


def preview(f):
    im = Image.open(TILES / f).convert("RGB")
    d = ImageDraw.Draw(im)
    lab = LB / "labels" / f"{Path(f).stem}.txt"
    if lab.exists():
        for line in lab.read_text().split("\n"):
            if line.strip():
                _, cx, cy, w, h = map(float, line.split())
                d.rectangle([(cx - w / 2) * 640, (cy - h / 2) * 640, (cx + w / 2) * 640, (cy + h / 2) * 640],
                            outline=(255, 40, 40), width=3)
    for b in load_json("review.json", {}).get(f, {}).get("boxes", []):
        d.rectangle(b[:4], outline=(255, 220, 0), width=2)
    out = SCRATCH / f"preview_{Path(f).stem}.png"
    im.save(out)
    print(out)


def status():
    done = load_json("done.json", [])
    review = load_json("review.json", {})
    labs = list((LB / "labels").glob("*.txt")) if (LB / "labels").exists() else []
    n_boxes = sum(len([l for l in p.read_text().split("\n") if l.strip()]) for p in labs)
    n_with = sum(1 for p in labs if p.read_text().strip())
    print(f"done {len(done)}/{len(SEL)} tiles | {n_boxes} boxes in {n_with} tiles | "
          f"{len(review)} tiles need review | {len(done) - n_with} tiles without confident boxes")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "sheet":
        sheet(int(sys.argv[2]))
    elif cmd == "zoom":
        zoom(sys.argv[2], *map(int, sys.argv[3:7]))
    elif cmd == "save":
        save(sys.argv[2])
    elif cmd == "preview":
        preview(sys.argv[2])
    elif cmd == "status":
        status()


def halves(f):
    """Both zoomed halves of a tile (top 0-330, bottom 310-640), 2x with a 32 px grid."""
    zoom(f, 0, 0, 640, 330)
    zoom(f, 0, 310, 640, 640)


if __name__ == "__main__" and sys.argv[1] == "halves":
    for f in sys.argv[2:]:
        halves(f)


if __name__ == "__main__" and sys.argv[1] == "next":
    # Zoom the next N unlabelled tiles (best-ranked first) and print their names.
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    done_set = set(load_json("done.json", []))
    todo = [r["file"] for r in SEL if r["file"] not in done_set][:n]
    for f in todo:
        halves(f)
