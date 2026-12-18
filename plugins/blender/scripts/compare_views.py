"""Build a local side-by-side HTML report for matching clay views."""
import argparse
import base64
import hashlib
from html import escape
import json
from pathlib import Path
import re
import struct


def panel(folder, meta, name, label):
    image = (folder / (name + ".png")).read_bytes()
    if hashlib.sha256(image).hexdigest() != meta["images"][name]["sha256"]:
        raise ValueError(f"Image changed: {folder}/{name}.png")
    size = struct.unpack(">II", image[16:24])
    pixels = base64.b64encode(image).decode("ascii")
    caption = escape(f'{label} · {meta["source"]} · {meta["sha256"][:12]}')
    return size, (f'<figure><figcaption>{caption}</figcaption>'
                  f'<img alt="{caption}" src="data:image/png;base64,{pixels}"></figure>')


def compare(before, after, out, views=None):
    if out.suffix.lower() != ".html" or out.exists():
        raise ValueError("Choose a new .html output")
    a, b = [json.loads((p / "views.json").read_text(encoding="utf-8")) for p in (before, after)]
    for key in ("blender", "rig", "frame", "units", "scale_length", "target", "scale", "size", "crop", "samples"):
        if a[key] != b[key]:
            raise ValueError(f"Different {key}: {a[key]} / {b[key]}")
    sections = []
    for name in views or b["images"]:
        if not re.fullmatch("[a-z0-9_-]+", name) or any(name not in m["images"] for m in (a, b)):
            raise ValueError(f"Missing or invalid view: {name}")
        if a["images"][name]["basis"] != b["images"][name]["basis"]:
            raise ValueError(f"Different view directions: {name}")
        if a["images"][name].get("settings") != b["images"][name].get("settings"):
            raise ValueError(f"Different view settings: {name}")
        w1, left = panel(before, a, name, "이전")
        w2, right = panel(after, b, name, "수정")
        if w1 != w2:
            raise ValueError(f"Different render dimensions: {name}")
        sections.append(f'<h2>{name} · {w1[0]} × {w1[1]}</h2><section>{left}{right}</section>')
    if not sections:
        raise ValueError("No views")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as stream:
        stream.write("""<!doctype html><html lang="ko"><meta charset="utf-8">
    <title>Blender 조형 비교</title><style>
    body{background:#151a20;color:#edf1f4;font:16px system-ui;margin:2vw}
    section{display:grid;grid-template-columns:1fr 1fr;gap:1vw}
    figure{margin:0;min-width:0;text-align:center;overflow-wrap:anywhere}
    img{max-width:100%;display:block;margin:10px auto}
    #zoom:checked~section{grid-template-columns:max-content max-content}
    #zoom:checked~section img{max-width:none}
    </style><h1>무채색 조형 비교</h1><input id="zoom" type="checkbox"><label for="zoom">원본 크기</label>""")
        stream.write("".join(sections) + "</html>")
    print("Report:", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--views", nargs="+", help="Subset to compare, defaults to all new views")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    compare(args.before, args.after, args.out, args.views)
