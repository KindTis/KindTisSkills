"""Compatibility entry point for the active KindTisSkills Goal Report."""
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys

HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
MARKET = "kindtis-skills"


def installed():
    cli = "codex.cmd" if os.name == "nt" else "codex"
    result = subprocess.run(
        [cli, "plugin", "list", "--marketplace", MARKET, "--json"],
        capture_output=True, encoding="utf-8", timeout=30, check=True,
    )
    return json.loads(result.stdout)["installed"]


def active_root(name, entries):
    matches = [p for p in entries if p["pluginId"] == f"{name}@{MARKET}"
               and p.get("installed") and p.get("enabled")]
    if len(matches) != 1:
        raise ValueError(f"{name} 활성 설치본을 하나로 확인할 수 없습니다")
    version = matches[0]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][\w.-]+)?", version):
        raise ValueError(f"{name} 설치 버전 오류")
    root = HOME / "plugins/cache" / MARKET / name / version
    meta = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    if meta["name"] != name or meta["version"] != version:
        raise ValueError(f"{name} 설치 정보 불일치")
    return root


if __name__ == "__main__":
    try:
        target = active_root("goal-report", installed()) / "runtime/reportctl.py"
        if not target.is_file():
            raise FileNotFoundError(target)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"Goal Report 활성 설치본 확인 실패. codex plugin list를 확인하세요. {exc}")
    os.environ.setdefault("CODEX_REPORT_CONFIG", str(HOME / "goal-report/settings.json"))
    sys.path.insert(0, str(target.parent))
    runpy.run_path(str(target), run_name="__main__")
