"""위키 생성물과 원장 검증. Python 3.10 이상."""
import argparse
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
BACKLOG_DIR = ROOT / "backlog"
V2_CHG_START = 1
ID_PATTERN = r"[A-Z]{3,5}-[1-9]\d*"
ID_RE = re.compile(rf"^{ID_PATTERN}$")
MARK = "<!-- 아래는 tools/check_wiki.py --write 가 만든다. 손으로 고치지 않는다 -->"
VALID_STATUSES = {"todo", "done", "cancelled"}

LINK_DESTINATION = r"<([^<>\r\n]*)>|((?:\\[^\r\n]|[^\s<>()]|\([^()\r\n]*\))+)"
LINK_TITLE = r"""(?:"[^"\r\n]*"|'[^'\r\n]*'|\([^()\r\n]*\))"""
INLINE_LINK = re.compile(rf"\]\(\s*(?:{LINK_DESTINATION})(?:\s+{LINK_TITLE})?\s*\)")
LINK_DEFINITION = re.compile(
    rf"^ {{0,3}}\[[^\]\r\n]+\]:[ \t]*(?:\r?\n[ \t]*)?"
    rf"(?:{LINK_DESTINATION})(?:[ \t]+{LINK_TITLE})?[ \t]*\r?$",
    flags=re.M,
)


def markdown_link_targets(text: str):
    text = re.sub(r"(?<!\x60)(\x60+)(?!\x60).*?(?<!\x60)\1(?!\x60)", "", text, flags=re.S)
    for pattern in (INLINE_LINK, LINK_DEFINITION):
        for match in pattern.finditer(text):
            yield match.group(1) if match.group(1) is not None else match.group(2)


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def cells_of(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def load_backlog(errors: list[str]) -> tuple[dict[str, dict], dict[str, Path], dict[Path, tuple[bytes, dict]]]:
    defs: dict[str, dict] = {}
    file_of: dict[str, Path] = {}
    sources: dict[Path, tuple[bytes, dict]] = {}
    if not BACKLOG_DIR.exists():
        errors.append("backlog 폴더가 없음")
        return defs, file_of, sources
    for p in sorted(BACKLOG_DIR.glob("*.json")):
        raw = p.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"{rel(p)}: UTF-8 BOM이 포함됨")
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            errors.append(f"{rel(p)}: JSON 파싱 실패 ({exc})")
            continue
        if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
            errors.append(f"{rel(p)}: tasks 배열 필요")
            continue
        sources[p] = (raw, data)
        for item in data.get("tasks", []):
            if not isinstance(item, dict):
                errors.append(f"{rel(p)}: 작업 객체 필요")
                continue
            tid = item.get("id", "")
            if not all(isinstance(item.get(k), str) and item[k].strip() for k in ("id","doc","title","stage","status")) or not item.get("criteria"):
                errors.append(f"{rel(p)}: 필수 작업 정보 누락 {tid}")
                continue
            if any(not isinstance(item.get(k, []), list) or not all(isinstance(v, str) for v in item.get(k, [])) for k in ("prereq", "related")):
                errors.append(f"{tid}: prereq/related 배열 오류")
                continue
            criteria = item["criteria"]
            if not (isinstance(criteria, str) and criteria.strip() or isinstance(criteria, list) and all(isinstance(v, str) and v.strip() for v in criteria)):
                errors.append(f"{tid}: 완료 기준은 문장 또는 문장 배열이어야 함")
                continue
            if not ID_RE.fullmatch(tid) or tid.startswith("CHG-"):
                errors.append(f"{rel(p)}: 잘못된 작업 ID '{tid}'")
                continue
            if tid in defs:
                errors.append(f"{rel(p)}: {tid}가 두 번 정의됨 ({rel(file_of[tid])})")
                continue
            defs[tid] = item
            file_of[tid] = p
    return defs, file_of, sources


def update_tasks_status(
    defs: dict[str, dict], tids: list[str], new_status: str, fields: dict[str, str | None], errors: list[str]
) -> list[str]:
    unique_tids = list(dict.fromkeys(tids))
    to_change: list[str] = []
    for tid in unique_tids:
        if tid not in defs:
            errors.append(f"작업 ID '{tid}'를 backlog/*.json에서 찾을 수 없습니다.")
            continue
        cur = defs[tid]["status"]
        if cur != "todo" and cur != new_status:
            errors.append(f"'{tid}'는 {cur} 상태이므로 {new_status}로 바꿀 수 없습니다.")
            continue
        if cur == new_status:
            for field, value in fields.items():
                old = defs[tid].get(field)
                if value and value != old:
                    if old:
                        errors.append(f"'{tid}'는 이미 {cur}이며 {field}={old}를 {value}로 덮어쓸 수 없습니다.")
                    else:
                        errors.append(f"'{tid}'는 이미 {cur}이며 비어 있는 {field}를 {value}로 나중에 채울 수 없습니다.")
            continue
        to_change.append(tid)

    for tid in to_change:
        defs[tid]["status"] = new_status
        defs[tid].update({field: value for field, value in fields.items() if value})
    return to_change


def write_outputs(writes: dict[Path, tuple[bytes | None, bytes]]) -> None:
    changes = [(path, old, new) for path, (old, new) in writes.items() if old != new]
    if not changes:
        return
    with TemporaryDirectory(prefix=".check-wiki-", dir=ROOT) as directory:
        staging = Path(directory)
        staged = []
        for index, (path, old, new) in enumerate(changes):
            replacement = staging / f"{index}.new"
            replacement.write_bytes(new)
            backup = staging / f"{index}.old"
            if old is not None:
                backup.write_bytes(old)
            staged.append((path, old, replacement, backup))

        applied = []
        try:
            for path, old, replacement, backup in staged:
                current = path.read_bytes() if path.exists() else None
                if current != old:
                    raise OSError(f"{rel(path)}: 검사 중 파일이 바뀌었습니다. 최신 상태에서 다시 실행하세요.")
                replacement.replace(path)
                applied.append((path, backup))
        except OSError:
            for path, backup in reversed(applied):
                if backup.exists():
                    backup.replace(path)
                else:
                    path.unlink()
            raise


def detect_cycles(defs: dict[str, dict]) -> list[str]:
    state: dict[str, int] = {}
    cycles: list[str] = []

    def dfs(u: str, path: list[str]) -> None:
        state[u] = 1
        for v in defs[u].get("prereq", []):
            if v not in defs:
                continue
            st = state.get(v, 0)
            if st == 1:
                idx = path.index(v)
                cycles.append(" -> ".join(path[idx:] + [v]))
            elif st == 0:
                dfs(v, path + [v])
        state[u] = 2

    for tid in defs:
        if state.get(tid, 0) == 0:
            dfs(tid, [tid])
    return cycles


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="tasks.md를 다시 만든다")
    status_args = parser.add_mutually_exclusive_group()
    status_args.add_argument("--done", nargs="+", metavar="TASK_ID", help="하나 이상의 작업을 done으로 표시하고 --write를 실행한다")
    status_args.add_argument("--cancel", nargs="+", metavar="TASK_ID", help="하나 이상의 미완료 작업을 cancelled로 종결하고 --write를 실행한다")
    parser.add_argument("--jira", help="연결된 Jira 키 (예: APP-71)")
    parser.add_argument("--commit", help="(선택) 코드 커밋과 분리해 뒤늦게 todo→done을 기록할 때만 코드 커밋 해시를 지정한다. 코드와 같은 커밋에 넣을 때는 생략한다")
    parser.add_argument("--by", help=f"취소 사유 CHG 번호 (예: CHG-{V2_CHG_START})")
    status_args.add_argument("--refs", metavar="ID", help="명세와 원장 참조 조회")
    args = parser.parse_args()
    cfg = json.loads((ROOT / "wiki-config.json").read_text(encoding="utf-8"))
    if cfg["schema_version"] != 1:
        parser.error("지원하지 않는 위키 구조")
    for p in ROOT.rglob("*"):
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            raise ValueError(f"연결 경로 확인 필요 {p}")
    if args.refs:
        if args.write or args.jira or args.commit or args.by:
            parser.error("--refs는 조회 전용")
        for p in sorted(ROOT.rglob("*")):
            if p.suffix in (".md", ".json") and p.is_file():
                for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                    if args.refs in line:
                        print(f"{rel(p)}:{n} {line[:200]}")
        return 0
    if (args.jira or args.commit) and not args.done:
        parser.error("--jira와 --commit은 --done 전용")
    if args.jira and (not cfg.get("jira_key") or not re.fullmatch(re.escape(cfg["jira_key"]) + "-[1-9][0-9]*", args.jira)):
        parser.error("프로젝트 Jira 키 확인")

    if args.cancel and (not args.by or not re.fullmatch(r"CHG-[1-9]\d*", args.by) or int(args.by[4:]) < V2_CHG_START):
        parser.error(f"--cancel에는 v2 변경 기록(--by CHG-{V2_CHG_START} 이상)이 필요합니다.")
    if args.by and not args.cancel:
        parser.error("--by는 --cancel과 함께 사용하세요.")

    errors: list[str] = []
    warnings: list[str] = []
    writes: dict[Path, tuple[bytes | None, bytes]] = {}

    docs: dict[Path, str] = {}
    for p in sorted(ROOT.rglob("*.md")):
        raw = p.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"{rel(p)}: UTF-8 BOM이 포함됨")
        docs[p] = re.sub(r"```.*?```", "", raw.decode("utf-8"), flags=re.S)

    for name in ("README.md", "RULES.md", "roadmap.md", "tasks.md"):
        if ROOT / name not in docs:
            errors.append(f"필수 문서 누락 {name}")
    if errors:
        sys.exit("\n".join(errors))

    # 1. Stages from roadmap.md
    order = docs[ROOT / "roadmap.md"].split("## 작업 순서 제안", 1)[-1].split("\n## ", 1)[0]
    KINDS = {"단계": "open", "나란히 하는 일": "parallel", "끝난 단계": "closed"}
    stages: dict[str, tuple[str, str, str]] = {}
    kind = None
    for line in order.splitlines():
        cells = cells_of(line)
        if not line.startswith("|"):
            kind = None
        elif len(cells) == 2 and cells[0] in KINDS:
            kind = KINDS[cells[0]]
        elif kind and len(cells) == 2 and not cells[0].startswith("-"):
            if cells[0] in stages:
                errors.append(f"단계 중복 {cells[0]}")
            stages[cells[0]] = (cells[0], cells[1], kind)
    ranked = [k for k, s in stages.items() if s[2] == "closed"] + [k for k, s in stages.items() if s[2] == "open"]
    rank = {key: n for n, key in enumerate(ranked)}

    # 2. Load backlog/*.json
    defs, file_of, sources = load_backlog(errors)
    if errors:
        print("\n".join(errors))
        return 1
    status = "done" if args.done else "cancelled"
    selected = args.done or args.cancel
    changed: list[str] = []
    if selected:
        if args.done and cfg.get("jira_key") and not args.jira and any(
            defs.get(tid, {}).get("status") == "todo" for tid in selected
        ):
            parser.error("연동된 프로젝트의 최초 완료에는 --jira가 필요합니다")
        fields = {"jira": args.jira, "commit": args.commit, "cancelled_by": args.by}
        changed = update_tasks_status(defs, selected, status, fields, errors)
        for path in sorted({file_of[tid] for tid in changed}):
            raw, data = sources[path]
            writes[path] = (raw, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        args.write = True

    # 3. Validate backlog entries
    for tid, d in defs.items():
        doc_path = ROOT / d.get("doc", "")
        if doc_path.resolve() not in docs or not doc_path.resolve().is_relative_to(ROOT):
            errors.append(f"{tid}: 위키 내부 명세 문서 필요")
        if any(x not in defs for x in d.get("related", [])):
            errors.append(f"{tid}: 관련 작업 누락")
        if Path(d["doc"]).is_absolute():
            errors.append(f"{tid}: 명세 경로는 위키 상대 경로로 지정")
        if d.get("jira") and (not cfg.get("jira_key") or not re.fullmatch(re.escape(cfg["jira_key"]) + "-[1-9][0-9]*", d["jira"])):
            errors.append(f"{tid}: Jira 프로젝트 불일치")
        if d.get("stage") not in stages:
            errors.append(f"{rel(file_of[tid])}: {tid}의 단계 '{d.get('stage')}'가 roadmap.md 작업 순서 표에 없음")
        if d.get("status") not in VALID_STATUSES:
            errors.append(f"{rel(file_of[tid])}: {tid}의 상태 '{d.get('status')}'는 todo/done/cancelled 가운데 하나여야 함")
        for pr in d.get("prereq", []):
            if pr not in defs:
                errors.append(f"{rel(file_of[tid])}: {tid}의 선행 '{pr}'가 backlog에 정의되지 않음")
                continue
            prereq_status = defs[pr].get("status")
            if d.get("status") == "done" and prereq_status != "done":
                errors.append(f"{rel(file_of[tid])}: {tid}는 완료되지 않은 선행 {pr}({prereq_status}) 때문에 done으로 기록할 수 없음")
            elif d.get("status") == "todo" and prereq_status == "cancelled":
                errors.append(f"{rel(file_of[tid])}: {tid}가 취소된 선행 {pr}에 의존함. 남은 작업의 선행을 정리하세요.")
        if d.get("status") == "todo":
            if stages.get(d["stage"], ("", "", ""))[2] == "closed":
                errors.append(f"{rel(file_of[tid])}: {tid}가 todo인데 끝난 단계 '{d['stage']}'에 있음")
            for pr in d.get("prereq", []):
                if pr in defs and d["stage"] in rank and defs[pr]["stage"] in rank and rank[defs[pr]["stage"]] > rank[d["stage"]]:
                    errors.append(f"{rel(file_of[tid])}: {tid}(단계 '{d['stage']}')의 선행 {pr}가 뒤 단계 '{defs[pr]['stage']}'에 있음")

    for cyc in detect_cycles(defs):
        errors.append(f"backlog: 선행 순환 의존 발견 ({cyc})")

    # FIX-* bug tasks are not spec changes: no CHG, kept in backlog/fix.json
    for tid, d in defs.items():
        if tid.startswith("FIX-"):
            if d.get("chg"):
                errors.append(f"{rel(file_of[tid])}: {tid}는 버그 작업이라 chg를 두지 않음 (현재 {d['chg']})")
            if file_of[tid].name != "fix.json":
                errors.append(f"{rel(file_of[tid])}: {tid}는 backlog/fix.json에 둠")

    # 4. Validate CHG files
    changes = {
        int(p.stem[4:]): t
        for p, t in docs.items()
        if p.parent.name == "changes" and re.fullmatch(r"CHG-\d+", p.stem)
    }
    if sorted(changes) != list(range(1, len(changes) + 1)):
        errors.append(f"changes: CHG 번호가 1부터 차례가 아님 {sorted(changes)}")

    change_ids = {f"CHG-{n}" for n in changes}
    for tid, d in defs.items():
        if not tid.startswith("FIX-") and d.get("chg") not in change_ids:
            errors.append(f"{tid}: 변경 기록 누락")
    chg_tasks_map: dict[int, list[str]] = {}
    cancelled_by_chg: dict[str, set[str]] = {}
    for tid, d in defs.items():
        if d.get("status") == "cancelled":
            chg = d.get("cancelled_by")
            if not chg or not re.fullmatch(r"CHG-[1-9]\d*", chg) or int(chg[4:]) not in changes:
                errors.append(f"{rel(file_of[tid])}: {tid}의 취소 근거 '{chg}'가 변경 기록에 없음")
            else:
                cancelled_by_chg.setdefault(chg, set()).add(tid)

    for n, t in sorted(changes.items()):
        if not t.startswith(f"# CHG-{n} "):
            errors.append(f"changes/CHG-{n}.md: 첫 줄이 '# CHG-{n} · 날짜 · 제목'이 아님")
        chg_key = f"CHG-{n}"
        if "채운 것 (확인 필요)" in t:
            warnings.append(f"경고: changes/{chg_key}.md에 미확정 '채운 것 (확인 필요)' 항목이 남아 있음")
        m = re.search(r"^- 발행 작업: (.*)$", t, flags=re.M)
        if not m:
            errors.append(f"{chg_key}: 발행 작업 목록 누락")
        listed = set(re.findall(ID_PATTERN, m.group(1))) if m else set()
        actual = {tid for tid, d in defs.items() if d.get("chg") == chg_key}
        chg_tasks_map[n] = sorted(actual)
        if listed != actual:
            errors.append(
                f"changes/{chg_key}.md: '발행 작업' 불일치 (문서에만 있음={sorted(listed - actual)}, backlog에만 있음={sorted(actual - listed)})"
            )
        cancelled = re.search(r"^- 취소 작업: (.*)$", t, flags=re.M)
        if not cancelled:
            errors.append(f"{chg_key}: 취소 작업 목록 누락")
        listed_cancelled = set(re.findall(ID_PATTERN, cancelled.group(1))) if cancelled else set()
        actual_cancelled = cancelled_by_chg.get(chg_key, set())
        if listed_cancelled != actual_cancelled:
            errors.append(
                f"changes/{chg_key}.md: '취소 작업' 불일치 (문서에만 있음={sorted(listed_cancelled - actual_cancelled)}, backlog에만 있음={sorted(actual_cancelled - listed_cancelled)})"
            )
        if re.search(r"^- 다시 연 작업:", t, flags=re.M):
            errors.append(f"changes/{chg_key}.md: v2 규칙(CHG-{V2_CHG_START}+)에서는 '다시 연 작업'을 쓰지 않고 '발행 작업'만 사용함")

    # 5. Generate tasks.md (with CHG progress dashboard)
    def build_tasks_md() -> str:
        todo_all = [tid for tid, d in defs.items() if d.get("status") == "todo"]
        out = [MARK, "", f"남은 작업 {len(todo_all)}개", ""]

        def format_chg_ranges(nums: list[int]) -> str:
            ranges: list[str] = []
            start = prev = nums[0]
            for num in nums[1:]:
                if num == prev + 1:
                    prev = num
                else:
                    ranges.append(f"CHG-{start}" if start == prev else f"CHG-{start}~{prev}")
                    start = prev = num
            ranges.append(f"CHG-{start}" if start == prev else f"CHG-{start}~{prev}")
            return ", ".join(ranges)

        if chg_tasks_map:
            active_rows: list[str] = []
            closed_chgs: list[int] = []
            for n, tids in sorted(chg_tasks_map.items()):
                done_c = sum(1 for i in tids if defs[i]["status"] == "done")
                todo_c = sum(1 for i in tids if defs[i]["status"] == "todo")
                cancel_c = sum(1 for i in tids if defs[i]["status"] == "cancelled")
                active_c = len(tids) - cancel_c
                if todo_c == 0:
                    closed_chgs.append(n)
                    continue
                ratio = f"{done_c} / {active_c} (취소 {cancel_c})" if cancel_c > 0 else f"{done_c} / {active_c}"
                st = "진행 중" if done_c > 0 else "대기"
                active_rows.append(f"| [CHG-{n}](changes/CHG-{n}.md) | {ratio} | {todo_c}개 | {st} |")

            out += ["## CHG 진행률 (v2)", ""]
            if active_rows:
                out += ["| CHG | 완료 / 전체 | 남은 작업 | 상태 |", "|---|---|---|---|", *active_rows, ""]
            elif closed_chgs:
                out += ["진행 중인 CHG 없음", ""]
            if closed_chgs:
                out += [f"종결된 v2 CHG: {len(closed_chgs)}건 ({format_chg_ranges(closed_chgs)}) · [변경 기록](changes.md)", ""]

        if not todo_all:
            out += ["남은 작업이 없습니다.", ""]
            return "\n".join(out)

        left = {key: sorted([i for i, d in defs.items() if d["stage"] == key and d["status"] == "todo"]) for key in stages}
        number = 0
        for key, (title, goal, k) in stages.items():
            if not left[key]:
                continue
            if k == "parallel":
                heading = f"{title} (나란히 진행)"
            else:
                number += 1
                heading = f"{number}. {title}"
            out += [f"## {heading}", "", f"목표: {goal}", ""]
            for i in left[key]:
                d = defs[i]
                tag_str = f" `{d['chg']}`" if d.get("chg") else ""
                out.append(f"- [{i}](<{d['doc']}>) {d['title']}{tag_str}")
            out.append("")
        return "\n".join(out)

    tasks_path = ROOT / "tasks.md"
    raw_tasks_bytes = tasks_path.read_bytes()
    raw_tasks = raw_tasks_bytes.decode("utf-8")
    norm_tasks = raw_tasks.replace("\r\n", "\n")
    fresh_tasks = norm_tasks.split(MARK, 1)[0] + build_tasks_md() if MARK in norm_tasks else ""
    if norm_tasks.count(MARK) != 1:
        errors.append("tasks.md: 목록 생성 경계가 하나여야 함")
    elif norm_tasks != fresh_tasks:
        if args.write:
            writes[tasks_path] = (raw_tasks_bytes, fresh_tasks.replace("\n", "\r\n" if "\r\n" in raw_tasks else "\n").encode("utf-8"))
            docs[tasks_path] = fresh_tasks
        else:
            errors.append("tasks.md: backlog/*.json과 다름. python tools/check_wiki.py --write 로 다시 만든다")

    from wiki_md import generate, anchors
    generate(ROOT, docs, changes, defs, cfg, writes, errors, args.write)
    targets = {p: anchors(t, p, errors) for p, t in docs.items()}
    # 6. Links, mentions, CHG references
    prefixes = sorted({i.split("-")[0] for i in defs})
    mention_re = re.compile(
        rf"(?<![A-Za-z])({'|'.join(prefixes) or '(?!)'})-(A?)(\d+|[A-Z]+)(?:~A?(\d+))?(?![A-Za-z0-9])"
    )

    def mentions(text: str) -> list[str]:
        out = []
        for prefix, a, first, last in mention_re.findall(text):
            nums = range(int(first), int(last) + 1) if last and first.isdigit() else [first]
            out += [f"{prefix}-{a}{n}" for n in nums]
        return out

    for p, t in docs.items():
        for target in markdown_link_targets(t):
            if re.match(r"https?://", target, flags=re.I):
                continue
            path = unquote(re.split(r"[?#]", target, maxsplit=1)[0])
            fragment = unquote(target.partition("#")[2])
            if not path:
                if fragment and fragment not in targets[p]:
                    errors.append(f"{rel(p)}: 없는 앵커 {target}")
                continue
            if path.startswith(("/", "\\")) or re.match(r"[a-z][a-z0-9+.-]*:", path, flags=re.I):
                errors.append(f"{rel(p)}: 위키 외부 링크 금지 ({target}) — 인터넷 URL(http/https) 외 외부 문서 링크는 허용하지 않음")
                continue
            resolved = (p.parent / path).resolve()
            if not resolved.is_relative_to(ROOT):
                errors.append(f"{rel(p)}: 위키 바깥 로컬 문서 링크 금지 ({target}) — 필요한 내용은 위키 내부에 직접 포함하세요")
            elif not resolved.exists() and resolved not in writes:
                errors.append(f"{rel(p)}: 없는 링크 {target}")
            elif fragment and fragment not in targets.get(resolved, set()):
                errors.append(f"{rel(p)}: 없는 앵커 {target}")
        for i in sorted(set(mentions(t)) - set(defs)):
            errors.append(f"{rel(p)}: 정의되지 않은 작업 ID {i}")
        for n in sorted({int(n) for n in re.findall(r"CHG-(\d+)", t)} - set(changes)):
            errors.append(f"{rel(p)}: 변경 기록에 없는 CHG-{n}")

    for w in warnings:
        print(w)
    if errors:
        print("\n".join(errors))
        return 1
    try:
        write_outputs(writes)
    except OSError as exc:
        print(f"위키 갱신 실패: {exc}")
        return 1
    if selected:
        print(f"갱신 완료: {', '.join(changed)} -> {status}" if changed else "변경할 작업 없음")
    done_c = sum(1 for d in defs.values() if d["status"] == "done")
    todo_c = sum(1 for d in defs.values() if d["status"] == "todo")
    cancel_c = sum(1 for d in defs.values() if d["status"] == "cancelled")
    print(
        f"문서 {len(docs)}장, backlog 작업 {len(defs)}개 (done {done_c}, todo {todo_c}, cancelled {cancel_c}), "
        f"변경 기록 {len(changes)}건"
    )
    print("문제 없음")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(f"위키 입력 오류: {exc}")
