"""AI 에이전트용 작업 착수 압축 브리프 생성기.

사용:
  python tools/task_brief.py <TASK-ID> [TASK-ID ...]
  python tools/task_brief.py --next [--stage 단계이름]

전체 위키 문서를 통째로 읽는 대신, 지정한 작업 ID(들)의 델타 완료 기준·선행 상태·연결 CHG·명세 본문·구현/검증 위치만
중복 없이 압축해 출력한다. --next는 roadmap.md의 남은 단계 순서대로 착수 가능한 첫 작업을 고른다.
"""
import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
BACKLOG_DIR = ROOT / "backlog"


def load_all_tasks() -> dict[str, dict]:
    tasks: dict[str, dict] = {}
    for p in sorted(BACKLOG_DIR.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        for t in data.get("tasks", []):
            tasks[t["id"]] = t
    return tasks


def load_open_stage_order() -> list[str]:
    readme = (ROOT / "roadmap.md").read_text(encoding="utf-8")
    order = readme.split("## 작업 순서 제안", 1)[-1].split("\n## ", 1)[0]
    stages: list[str] = []
    in_open = False
    for line in order.splitlines():
        if not line.startswith("|"):
            in_open = False
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 2 and cells[0] == "단계":
            in_open = True
        elif len(cells) == 2 and cells[0] in ("나란히 하는 일", "끝난 단계"):
            in_open = False
        elif in_open and len(cells) == 2 and not cells[0].startswith("-"):
            stages.append(cells[0])
    return stages


def pick_next(tasks: dict[str, dict], stage_filter: str | None) -> str | None:
    stage_order = load_open_stage_order()
    rank = {name: i for i, name in enumerate(stage_order)}
    candidates = []
    for tid, d in tasks.items():
        if d["status"] != "todo":
            continue
        if stage_filter and d["stage"] != stage_filter:
            continue
        if all(tasks.get(pr, {}).get("status") == "done" for pr in d.get("prereq", [])):
            candidates.append((rank.get(d["stage"], 999), tid))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("task_ids", nargs="*", help="조회할 작업 ID 하나 이상 (예: CORE-1 BOARD-1)")
    parser.add_argument("--next", dest="pick_next", action="store_true", help="roadmap 단계 순서대로 선행이 완료된 다음 todo 작업을 고른다")
    parser.add_argument("--stage", help="--next와 함께 특정 단계로 한정")
    args = parser.parse_args()

    tasks = load_all_tasks()
    if args.pick_next:
        nxt = pick_next(tasks, args.stage)
        if not nxt:
            print("착수 가능한 다음 todo 작업이 없습니다.")
            return 1
        tids = [nxt]
    else:
        tids = list(dict.fromkeys(args.task_ids))

    if not tids:
        print("오류: 작업 ID를 하나 이상 지정하거나 --next를 사용하세요.")
        return 1

    missing = [tid for tid in tids if tid not in tasks]
    if missing:
        print(f"오류: 작업을 찾을 수 없습니다 ({', '.join(missing)})")
        return 1

    selected = [tasks[tid] for tid in tids]
    header_ids = ", ".join(tids)
    print(f"# TASK BRIEF: {header_ids}")
    print()

    chgs: list[str] = []
    docs: list[str] = []

    for d in selected:
        tid = d["id"]
        chg_display = d.get("chg") or ("버그 수정(FIX)" if tid.startswith("FIX-") else "초기 구현")
        print(f"## [{tid}] {d['title']}")
        print(f"- 단계: {d['stage']} | 상태: {d['status']} | 변경: {chg_display} | 명세: {d['doc']}")
        if d.get("related"):
            print(f"- 관련 과거 작업: {', '.join(d['related'])}")
        print(f"- 완료 기준 (델타): {d['criteria']}")
        prereqs = d.get("prereq", [])
        if prereqs:
            pr_items = [f"[{tasks[pr]['status'] if pr in tasks else 'MISSING'}] {pr}" for pr in prereqs]
            print(f"- 선행 상태: {', '.join(pr_items)}")
        print()
        if d.get("chg") and d["chg"] not in chgs:
            chgs.append(d["chg"])
        if d["doc"] not in docs:
            docs.append(d["doc"])

    for chg in chgs:
        chg_path = ROOT / "changes" / f"{chg}.md"
        if not (chg_path.resolve().is_relative_to(ROOT) and chg_path.is_file()):
            sys.exit(f"변경 결정 확인 필요 {chg}")
        print(f"## 연결 변경 기록 ({chg})")
        print(chg_path.read_text(encoding="utf-8").strip())
        print()

    for doc in docs:
        doc_path = ROOT / doc
        if not (doc_path.resolve().is_relative_to(ROOT) and doc_path.suffix == ".md" and doc_path.is_file()):
            sys.exit(f"명세 경로 확인 필요 {doc}")
        print(f"## 명세 문서 ({doc})")
        print(doc_path.read_text(encoding="utf-8").strip())
        print()

    if any(d["status"] != "todo" for d in selected):
        return 0
    key = json.loads((ROOT / "wiki-config.json").read_text(encoding="utf-8")).get("jira_key")
    jira = " --jira " + key + "-xxx" if key else ""
    print("## 완료 시 실행 명령 (코드와 같은 커밋에 반영)")
    print(f'''python "{ROOT / "tools/check_wiki.py"}" --done {' '.join(tids)}{jira}''')
    change_label = ", ".join(chgs) if chgs else ("FIX" if all(tid.startswith("FIX-") for tid in tids) else "WIKI")
    print(f"# 커밋 메시지 권장 형식: {key + '-xxx ' if key else ''}[{change_label} / {', '.join(tids)}] 한 줄 요약")
    return 0


if __name__ == "__main__":
    sys.exit(main())
