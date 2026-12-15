"""문서·변경 색인과 선택 데이터 산출물."""
import json
import re
from urllib.parse import quote

MARK = "<!-- wiki:generated -->"


def anchors(text, path, errors):
    ids = re.findall(r"""<[^>]+\bid=["']([^"']+)["']""", text)
    if len(ids) != len(set(ids)):
        errors.append(f"{path.name}: 중복 앵커")
    result = set(ids)
    headings = set()
    for title in re.findall(r"^#{1,6}\s+(.+)$", text, re.M):
        slug = re.sub(r"[^\w -]", "", re.sub("<[^>]*>", "", title.lower())).strip().replace(" ", "-")
        name, n = slug, 1
        while name in headings:
            name = f"{slug}-{n}"
            n += 1
        headings.add(name)
    return result | headings


def generate(root, docs, changes, tasks, cfg, writes, errors, write):
    def emit(name, body):
        path = root / name
        old = path.read_bytes() if path.exists() else None
        text = (old or b"").decode("utf-8").replace("\r\n", "\n")
        if name.endswith(".md"):
            if old and text.count(MARK) != 1:
                errors.append(f"{name}: 자동 생성 경계 확인 필요")
                return
            body = (text.split(MARK)[0] if old else "") + MARK + "\n\n" + body
            docs[path] = body
        if text != body:
            if write:
                writes[path] = (old, body.encode("utf-8"))
            else:
                errors.append(f"{name}: --write 필요")

    if cfg.get("data"):
        docs.setdefault(root / "values.md", "")
    entries = []
    for p, text in sorted(docs.items()):
        if p in (root / "index.md", root / "changes.md") or p.parent == root / "changes":
            continue
        title = re.search(r"^# (.+)$", text, re.M)
        label = title[1] if title else p.stem
        entries.append(f"- [{label}]({quote(p.relative_to(root).as_posix())})")
    emit("index.md", "\n".join(entries) + "\n")
    emit("changes.md", "\n".join(
        f"- [{changes[n].splitlines()[0].removeprefix('# ')}](changes/CHG-{n}.md)"
        for n in sorted(changes, reverse=True)) + "\n")

    data = {}
    if cfg.get("data"):
        for p in sorted((root / "data").glob("*.json")):
            data[p.stem] = json.loads(p.read_text(encoding="utf-8"))
        rows = ["| 도메인 | 원본 값 |", "|---|---|"]
        for name, value in data.items():
            cell = json.dumps(value, ensure_ascii=False, sort_keys=True).replace("|", "&#124;")
            rows.append(f"| {name} | " + chr(96) + cell + chr(96) + " |")
        emit("values.md", "\n".join(rows) + "\n")
    for tid, task in tasks.items():
        target = task.get("oracle_target")
        if target and (not cfg.get("oracle") or target not in data):
            errors.append(f"{tid}: 미설정 오라클 도메인 {target}")
    if cfg.get("oracle"):
        if not cfg.get("data"):
            errors.append("오라클에는 data 설정 필요")
        pending = {d.get("oracle_target") for d in tasks.values() if d["status"] == "todo"}
        oracle = {key: {"locked": key not in pending, "expected": value} for key, value in data.items()}
        emit("wiki-data-oracle.json", json.dumps(oracle, indent=2, ensure_ascii=False) + "\n")
