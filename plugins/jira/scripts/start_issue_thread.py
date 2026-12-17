"""Prepare a fresh local Desktop issue thread. Never start a turn here."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import threading


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, encoding="utf-8").strip()


def validate(repo, work, branch, head):
    for path in (repo, work):
        require(path.is_absolute() and path == path.resolve(strict=True)
                and path == Path(git(path, "rev-parse", "--show-toplevel")), f"Git root mismatch: {path}")
    require(repo != work and (work / ".git").is_file(), "Expected a separate linked checkout")
    common = ["rev-parse", "--path-format=absolute", "--git-common-dir"]
    require(Path(git(repo, *common)).samefile(git(work, *common)), "Different repositories")
    require(branch and git(work, "symbolic-ref", "--short", "HEAD") == branch, "Branch mismatch")
    require(git(work, "rev-parse", "HEAD") == head, "HEAD mismatch")


def project_id(call, repo):
    matches = set()
    params = {}
    while True:
        page = call("project/list", params)
        for project in page["data"]:
            if any(Path(root["path"]) == repo for root in project["roots"]):
                matches.add(project["id"])
        if not page.get("nextCursor"):
            break
        params = {"cursor": page["nextCursor"]}
    require(len(matches) == 1, "Expected one registered local project for the original root")
    return matches.pop()


def prepare(call, repo, work, title):
    call("initialize", {"clientInfo": {"name": "kindtis_jira", "version": "1.0"},
                        "capabilities": {"experimentalApi": True}})
    call("initialized", {}, notify=True)
    project = project_id(call, repo)
    policy = dict(permissions=":workspace", approvalPolicy="on-request", approvalsReviewer="auto_review")
    roots = [str(repo), str(work)]
    result = call("thread/start", dict(cwd=str(repo), projectId=project, ephemeral=False,
                                       runtimeWorkspaceRoots=roots, **policy))
    thread = result["thread"]
    tid = thread["id"]
    print(json.dumps(dict(threadId=tid, title=title, appServerProjectId=project)), flush=True)
    require(thread["projectId"] == project and Path(thread["cwd"]) == repo
            and not thread.get("parentThreadId") and not thread.get("forkedFromId")
            and not thread.get("turns"), "Unexpected project or inherited conversation")
    sandbox = result["sandbox"]
    require({Path(p) for p in result["runtimeWorkspaceRoots"]} == {repo, work}
            and result["activePermissionProfile"]["id"] == ":workspace"
            and result["approvalsReviewer"] == policy["approvalsReviewer"]
            and result["approvalPolicy"] == policy["approvalPolicy"]
            and sandbox["type"] == "workspaceWrite" and sandbox["networkAccess"] is False
            and {Path(p) for p in sandbox["writableRoots"]} == {work}, "Unexpected workspace policy")
    call("thread/name/set", dict(threadId=tid, name=title))
    call("thread/settings/update", dict(threadId=tid, **policy))


def start(repo, work, title):
    exe = os.environ["CODEX_APP_RUNTIME_CLI_PATH"]
    with subprocess.Popen([exe, "app-server", "--listen", "stdio://"], cwd=repo,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        timer = threading.Timer(45, proc.kill)
        timer.start()
        seq = 0

        def call(method, params, notify=False):
            nonlocal seq
            seq += 1
            request = dict(method=method, params=params)
            if not notify:
                request["id"] = seq
            proc.stdin.write((json.dumps(request) + "\n").encode())
            proc.stdin.flush()
            if notify:
                return
            for line in proc.stdout:
                response = json.loads(line)
                if response.get("id") == seq and "method" not in response:
                    if "error" in response:
                        raise ValueError(f"{method}: {response['error']['message']}")
                    return response["result"]
            raise ValueError(f"{method}: timeout or server stopped")

        try:
            prepare(call, repo, work, title)
        finally:
            timer.cancel()
            try:
                proc.stdin.close()
                proc.wait(timeout=5)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                proc.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("repo", "worktree", "branch", "head", "key", "summary"):
        parser.add_argument("--" + field, required=True)
    args = parser.parse_args()
    try:
        repo, work = Path(args.repo), Path(args.worktree)
        validate(repo, work, args.branch, args.head)
        summary = " ".join(args.summary.split())
        require(re.fullmatch(r"[A-Z][A-Z0-9_]*-[1-9]\d*", args.key) and summary
                and not summary.startswith(("기능작업 -", args.key)), "Supply key and short feature separately")
        start(repo, work, f"기능작업 - {args.key} {summary}")
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}. Check existing threads before retrying.\n")
