"""Check the local KindTisSkills checkout against Codex. Requires Python 3.11+."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

sys.dont_write_bytecode = True
from reportctl import HOME, MARKET, active_root, installed

REPO = Path(__file__).resolve().parents[1]
REPORT = HOME / "goal-report"
LAUNCHER = REPORT / "reportctl.py"
SETTINGS = REPORT / "settings.json"


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], encoding="utf-8").strip()


def content(path):
    raw = path.read_bytes()
    return raw.replace(b"\r\n", b"\n") if b"\0" not in raw else raw


def update(path, data, original):
    if path.is_symlink():
        raise ValueError(f"연결 파일 보호 {path}")
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        new = Path(folder) / "new"
        new.write_bytes(data)
        if (path.read_bytes() if path.exists() else None) != original:
            raise ValueError(f"검사 후 변경된 파일 {path}")
        new.replace(path)


def sync_agents(apply):
    pending = []
    for source in sorted((REPO / "agents").glob("*.toml")):
        target = HOME / "agents" / source.name
        current = target.read_bytes() if target.exists() else None
        wanted = tomllib.loads(source.read_text(encoding="utf-8"))
        if current is not None:
            local = tomllib.loads(current.decode())
            if local == wanted:
                continue
            print("차이", source.name)
            if apply:
                prior = git(REPO, "log", "-n", "2", "--format=%H", "--", "agents/" + source.name).splitlines()
                known = [tomllib.loads(git(REPO, "show", rev + ":agents/" + source.name)) for rev in prior]
                if local not in known:
                    raise ValueError(f"사용자 수정 보존 {target}")
        pending.append((target, source.read_bytes(), current))
    if pending and not apply:
        raise ValueError(f"{len(pending)}개 역할 동기화 필요")
    if apply:
        (HOME / "agents").mkdir(exist_ok=True)
        for path, data, old in pending:
            update(path, data, old)
        sync_agents(False)


def verify_report(root, apply):
    raw = SETTINGS.read_bytes()
    cfg = json.loads(raw)
    wrapper = Path(__file__).with_name("reportctl.py")
    current = LAUNCHER.read_bytes() if LAUNCHER.exists() else None
    if current is None or content(LAUNCHER) != content(wrapper):
        if not apply:
            raise ValueError("호환 실행기 갱신 필요")
        if current is not None:
            # 기존 PC에서 배포된 고정 경로 호환 실행기의 LF 기준 해시.
            sha = hashlib.sha256(content(LAUNCHER)).hexdigest()
            previous = git(REPO, "log", "-n", "2", "--format=%H", "--", "scripts/reportctl.py").splitlines()
            if sha != "5f1e4e033517cf9799a16c9094bbdc549036724bee1dd2d34a761de507084727" and not any(
                content(LAUNCHER).decode().strip() == git(REPO, "show", rev + ":scripts/reportctl.py")
                for rev in previous
            ):
                raise ValueError("미등록 호환 실행기 보존. 변경 내용 확인 필요")
        update(LAUNCHER, wrapper.read_bytes(), current)
    if Path(cfg.get("package_root") or "") != root:
        if not apply:
            raise ValueError("settings.json의 호환용 package_root 갱신 필요")
        cfg["package_root"] = str(root)
        update(SETTINGS, (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode(), raw)
    for path in (LAUNCHER, root / "runtime/reportctl.py"):
        subprocess.run([cfg["python"], "-B", "-X", "utf8", path, "--help"],
                       check=True, timeout=45, stdout=subprocess.DEVNULL)


def check_plugin(name, entries):
    root = active_root(name, entries)
    source = REPO / "plugins" / name
    files = git(REPO, "ls-files", "--", "plugins/" + name).splitlines()
    if not files:
        raise ValueError("원본 패키지 없음")
    for item in files:
        path = REPO / item
        if content(path) != content(root / path.relative_to(source)):
            raise ValueError(f"설치 파일 불일치 {item}")
        if path.name == "SKILL.md":
            document = path.read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^) ]+)\)", document):
                ref = link.split("#", 1)[0]
                if ref.startswith(("./", "../", "references/")):
                    installed_file = root / path.relative_to(source)
                    if not (installed_file.parent / ref).is_file():
                        raise ValueError(f"스킬 참조 누락 {item} {ref}")
    if name == "wiki":
        with tempfile.TemporaryDirectory() as tmp:
            for mode in ("init", "upgrade"):
                subprocess.run([sys.executable, "-B", "-X", "utf8", root / "scripts/init_wiki.py",
                                mode, "--project", tmp, "--apply"], check=True, stdout=subprocess.DEVNULL)
    print(name, root.name, len(files))
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync-agents", action="store_true")
    parser.add_argument("--repair-report", action="store_true")
    options = parser.parse_args()
    errors = []

    def check(label, operation):
        try:
            result = operation()
            print("[PASS]", label)
            return result
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            errors.append(label)
            print("[FAIL]", label, exc)

    def marketplace():
        market = HOME / ".tmp/marketplaces" / MARKET
        remote = git(market, "remote", "get-url", "origin")
        if remote.removesuffix(".git").rstrip("/") != "https://github.com/KindTis/KindTisSkills":
            raise ValueError("등록된 Git 마켓 원본을 확인하세요")
        rev = git(market, "rev-parse", "HEAD")
        if rev != git(REPO, "rev-parse", "HEAD"):
            raise ValueError(f"마켓 revision 불일치 {rev}")
        print(MARKET, rev)

    def instructions():
        if content(REPO / "AGENTS.md") != content(HOME / "AGENTS.md"):
            raise ValueError("전역 AGENTS.md 차이. 자동 변경하지 않음")

    check("marketplace", marketplace)
    check("AGENTS.md", instructions)
    check("agents", lambda: sync_agents(options.sync_agents))
    entries = check("Codex CLI", installed)
    if entries is not None:
        manifest = REPO / ".agents/plugins/marketplace.json"
        for plugin in json.loads(manifest.read_bytes())["plugins"]:
            name = plugin["name"]
            root = check(name, lambda: check_plugin(name, entries))
            if name == "goal-report" and root:
                check("reportctl", lambda: verify_report(root, options.repair_report))
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
