"""신규 설치와 관리 도구 갱신. 대상 위키에서 가져온 코드를 실행하지 않는다."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets"
VERSION = json.loads((ASSETS.parent / "plugin.json").read_text(encoding="utf-8"))["version"]
MANIFEST = "wiki-tools.json"


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def digest(raw):
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def snapshot(root):
    result = {}
    if root.exists():
        for path in root.rglob("*"):
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError(f"연결 경로는 지원하지 않습니다. {path}")
            if path.is_file() and "__pycache__" not in path.parts:
                result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


def plan(original, args):
    result = original.copy()
    if MANIFEST in original:
        old = json.loads(original[MANIFEST])
        if old["schema_version"] != 1 or tuple(map(int, old["version"].split("."))) > tuple(map(int, VERSION.split("."))):
            raise ValueError("지원하지 않는 구조 또는 더 최신 버전")
        if args.mode == "init" and old["version"] != VERSION:
            raise ValueError("기존 도구 갱신은 upgrade로 실행하세요")
        config = json.loads(original["wiki-config.json"])
        if args.name and args.name != config["project"] or args.jira and args.jira != config.get("jira_key"):
            raise ValueError("기존 프로젝트 식별 정보와 불일치")
        if args.oracle and not config.get("oracle") or args.data and not config.get("data"):
            raise ValueError("기존 설정 변경은 wiki-config.json을 검토한 뒤 upgrade로 반영하세요")
    else:
        if original or args.mode != "init":
            raise ValueError("비관리 위키입니다. 기존 도구와 원장을 보존하고 호환성을 별도로 확인하세요")
        old = {"files": {}}
        config = dict(schema_version=1, project=args.name or args.project.name,
                      jira_key=args.jira, data=args.data or args.oracle, oracle=args.oracle)
        result["wiki-config.json"] = encode(config)
        for path in ASSETS.glob("*.md"):
            result[path.name] = path.read_text(encoding="utf-8").replace("@PROJECT@", config["project"]).encode()
        result["backlog/core.json"] = encode({"tasks": []})
        for folder in ("systems", "content", "changes"):
            result[folder + "/.gitkeep"] = b""
        if config["data"]:
            result["data/.gitkeep"] = b""
    if config.get("jira_key") and not re.fullmatch("[A-Z][A-Z0-9_]*", config["jira_key"]):
        raise ValueError("잘못된 Jira 키")
    files = {}
    for script in sorted((ASSETS / "tools").glob("*.py")):
        if script.name == "wiki_oracle.py" and not config.get("oracle"):
            continue
        key = "tools/" + script.name
        raw = script.read_bytes()
        if key in original and digest(original[key]) != old["files"].get(key):
            raise ValueError(f"사용자 변경 보존, 자동 교체 중단 {key}")
        if key not in original or digest(original[key]) != digest(raw):
            result[key] = raw
        files[key] = digest(raw)
    if set(old["files"]) - set(files):
        raise ValueError("관리 파일 제거에는 별도 이관 계획이 필요합니다")
    result[MANIFEST] = encode(dict(schema_version=1, version=VERSION, files=files))
    return result


def inspect_existing(root):
    """기존 도구를 실행하거나 편집하지 않고 연결에 필요한 진입점만 확인한다."""
    rules = "RULES.md" if (root / "RULES.md").is_file() else "README.md"
    required = {rules, "tasks.md", "tools/check_wiki.py", "tools/task_brief.py"}
    missing = sorted(key for key in required if not (root / key).is_file())
    if missing or not (root / "backlog").is_dir():
        raise ValueError(f"비관리 위키의 규칙·원장·도구 확인 필요 {missing}")
    files = sorted((root / "backlog").glob("*.json"))
    ledger = {}
    for path in files:
        for task in json.loads(path.read_text(encoding="utf-8"))["tasks"]:
            tid = task["id"]
            if tid in ledger:
                raise ValueError(f"중복 ID {tid}")
            ledger[tid] = task
    print(json.dumps({
        "mode": "existing-unmanaged", "rules": rules,
        "backlog_files": len(files), "tasks": len(ledger),
        "ledger_sha256": digest(encode(ledger)),
        "oracle_tool": (root / "tools/wiki_oracle.py").is_file(),
        "changes": [],
    }, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["init", "upgrade"])
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("Docs/wiki"))
    parser.add_argument("--name")
    parser.add_argument("--jira")
    parser.add_argument("--data", action="store_true")
    parser.add_argument("--oracle", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    args.project = args.project.resolve(strict=True)
    root = (args.project / args.root).resolve()
    if args.project not in root.parents or not args.project.is_dir() or ".git" in root.parts:
        parser.error("프로젝트 내부의 위키 전용 경로를 지정하세요")
    if root == (args.project / "Docs").resolve() or root == (args.project / ".agents").resolve():
        parser.error("위키 전용 하위 경로를 지정하세요")
    if root.exists() and not (root / MANIFEST).exists() and any(root.iterdir()):
        if args.apply:
            parser.error("비관리 위키입니다. 기존 자료를 유지합니다. --apply 없이 호환성을 조회하세요")
        inspect_existing(root)
        return
    existing = snapshot(root)
    if not existing and any((args.project / "Docs").glob("*/tools/check_wiki.py")):
        parser.error("기존 위키를 확인하고 --root로 선택하세요")
    proposed = plan(existing, args)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for key, raw in proposed.items():
            path = stage / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        # 임시본의 임의 모듈이 표준 라이브러리보다 먼저 조회되지 않게 한다.
        runner = ("import runpy,sys; sys.path.append('tools'); "
                  "runpy.run_path('tools/check_wiki.py',run_name='__main__')")
        for flags in (["--write"], []):
            subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                            "-c", runner, *flags], check=True, cwd=stage)
        final = snapshot(stage)
        if set(existing) - set(final):
            raise ValueError("검증 중 원본 누락")
        changes = [k for k in sorted(final) if existing.get(k) != final[k]]
        print(root, VERSION, "적용" if args.apply else "미리보기", changes)
        if not args.apply or not changes:
            return
        if snapshot(root) != existing:
            raise ValueError("검사 중 원본 변경")
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as transaction:
            done = []
            try:
                for n, key in enumerate(changes):
                    dest = root / key
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    temp = Path(transaction) / str(n)
                    temp.write_bytes(final[key])
                    if (dest.read_bytes() if dest.exists() else None) != existing.get(key):
                        raise ValueError(f"동시 변경 {key}")
                    temp.replace(dest)
                    done.append(key)
            except BaseException:
                for key in reversed(done):
                    if key in existing:
                        (root / key).write_bytes(existing[key])
                    else:
                        (root / key).unlink()
                raise


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f"위키 변경 중단 — {exc}")
