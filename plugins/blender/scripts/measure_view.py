"""Compare ordered landmarks with a saved orthographic review view, without re-rendering."""
import argparse
import base64
import hashlib
import json
import math
from pathlib import Path
import re
import struct


def points(seq, dimension):
    if not isinstance(seq, list) or len(seq) < 3:
        raise ValueError("Choose at least three ordered points")
    for p in seq:
        if not isinstance(p, list) or len(p) != dimension or not all(
                type(x) in (int, float) and math.isfinite(x) for x in p):
            raise ValueError(f"Expected finite {dimension}D points")
    return seq


def project(p, image):
    settings = image["settings"]
    width, height = settings["size"]
    x, y = (settings["crop"] or [0, 0])[:2]
    delta = [v - t for v, t in zip(p, settings["target"])]
    scale = max(width, height) / settings["scale"]
    right, up, _ = zip(*image["basis"])
    return [width / 2 - x + scale * dot(delta, right),
            height / 2 - y - scale * dot(delta, up)]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def describe(path, epsilon):
    edges = [[y - x for x, y in zip(a, b)] for a, b in zip(path, path[1:])]
    lengths = [math.hypot(*edge) for edge in edges]
    turns = []
    for i, (a, b) in enumerate(zip(edges, edges[1:])):
        u, v = lengths[i:i+2]
        if min(u, v) <= epsilon:
            turns.append(None)  # End-on segments have no reliable screen direction.
            continue
        cosine = dot(a, b) / (u * v)
        angle = math.degrees(math.acos(max(-1, min(1, cosine))))
        if len(a) == 2 and a[0]*b[1] < a[1]*b[0]:
            angle = -angle
        turns.append(angle)
    return dict(points=path, lengths=lengths, turns_deg=turns)


def measure(folder, name, spec):
    meta = json.loads((folder / "views.json").read_text(encoding="utf8"))
    if spec["sha256"] != meta["sha256"] or not re.fullmatch("[a-z0-9_-]+", name):
        raise ValueError("Check the source .blend hash and view ID")
    image = meta["images"][name]
    png = (folder / (name + ".png")).read_bytes()
    if hashlib.sha256(png).hexdigest() != image["sha256"]:
        raise ValueError("Changed render")
    width, height = struct.unpack(">II", png[16:24])
    world = points(spec["world"], 3)
    screen = [project(p, image) for p in world]
    result = dict(sha256=meta["sha256"], view=name, basis=spec["basis"],
                  world=describe(world, 0), pixels=describe(screen, 1),
                  outside=[i for i, (x, y) in enumerate(screen) if not (0 <= x < width and 0 <= y < height)])
    layers = [("#00e4ef", screen)]
    if "reference" in spec:
        ref = points(spec["reference"], 2)
        if len(ref) != len(world):
            raise ValueError("Reference and model points must correspond")
        src = math.dist(ref[0], ref[1])
        dst = math.dist(screen[0], screen[1])
        if min(src, dst) <= 1:
            raise ValueError("Choose distinct visible scale anchors")
        # Fit only size and origin. Rotation and relative deviations must remain visible.
        aligned = [[s + (x - r) * dst / src for s, x, r in zip(screen[0], p, ref[0])] for p in ref]
        layers.append(("#ffaf38", aligned))
        result.update(reference=describe(ref, 1), scale=dst/src,
                      gaps_px=[math.dist(a, b) for a, b in zip(screen, aligned)])
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
           f'<image width="{width}" height="{height}" href="data:image/png;base64,{base64.b64encode(png).decode()}"/>']
    for color, line in layers:
        coords = " ".join(f"{x:.3f},{y:.3f}" for x, y in line)
        svg.append(f'<polyline points="{coords}" stroke="{color}" stroke-width="2" fill="none"/>')
        svg.extend(f'<circle cx="{x}" cy="{y}" r="3" fill="{color}"/>' for x, y in line)
    return result, "".join(svg) + "</svg>"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("views", type=Path)
    parser.add_argument("view")
    parser.add_argument("marks", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data, overlay = measure(args.views, args.view, json.loads(args.marks.read_text(encoding="utf8")))
    report = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
    args.out.mkdir(parents=True)
    (args.out / "measure.json").write_text(report, encoding="utf8")
    (args.out / "overlay.svg").write_text(overlay, encoding="utf8")
    print("World turns", data["world"]["turns_deg"], "Screen turns", data["pixels"]["turns_deg"])
