#!/usr/local/bin/python3
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from pipeline import tick as pipeline_tick

HOME = Path("/Users/user/.local/share/jewelai-dispatcher")
REPO = HOME / "repo"
CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
STATUS_WT = HOME / "status-repo"
BRANCH = "automation/jewelai-functional-status"
STATE = HOME / "state.json"
QUEUE = HOME / "queue.json"
LOCK = HOME / "dispatcher.lock"

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

def run(command, cwd=None, timeout=60, check=True):
    if command and command[0] == "git":
        command = ["/usr/bin/git"] + command[1:]
    result = subprocess.run(command, cwd=cwd, text=True, capture_output=True, timeout=timeout, check=False)
    if check and result.returncode:
        raise RuntimeError("command failed (exit " + str(result.returncode) + "): " + " ".join(command[:3]) + " :: " + result.stderr[-1200:])
    return result

def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)

def load(path, fallback):
    return json.loads(path.read_text()) if path.exists() else fallback

def publish(state, tasks):
    lines = [
        "# JewelAI Functional Dispatcher — Live Status",
        "",
        "**Updated UTC:** " + now(),
        "**Runner:** macOS launchd, every 5 minutes while Mac online and awake.",
        "**Source:** approved SHA-pinned local queue; canonical Backlog remains Google Docs.",
        "**Execution:** one approved development/review task at a time. Independent acceptance gates Draft PR updates; no auto-merge or deploy.",
        "",
        "| Task | Status | Exact SHA | Result |",
        "|---|---|---|---|",
    ]
    for task in tasks:
        item = state.get("tasks", {}).get(task["id"], {})
        sha = task["sha"][:12]
        status = item.get("status", "QUEUED")
        result = item.get("result", "—").replace("|", "/")
        lines.append("| " + task["id"] + " | " + status + " | " + sha + " | " + result + " |")
    development = load(HOME / "development_state.json", {"tasks":{}}).get("tasks", {})
    if development:
        lines += ["", "## Functional development and review pipeline", "", "| Story / task | Phase | Exact SHA | Result |", "|---|---|---|---|"]
        for task_id, detail in development.items():
            phase = detail.get("phase", "QUEUED")
            sha = detail["sha"][:12] if detail.get("sha") else "—"
            result = detail.get("result", "—").replace("|", "/").replace("\\n", " ")
            lines.append("| " + task_id + " | " + phase + " | " + sha + " | " + result + " |")
    active_development = next((key for key, detail in development.items() if detail.get("phase") in ("DEV_RUNNING", "REWORK_RUNNING", "REVIEW_RUNNING")), None)
    lines += ["", "**Current:** " + (active_development or state.get("current", "none")), "**Last event:** " + state.get("event", "none"), "", "REVIEW_READY means a report awaits coordinator review, not merged or deployed. PUSHED_DRAFT also needs GitHub exact-head CI and coordinator acceptance.", "Google Cloud DevOps Task is separate and not accessed.", ""]
    content = "\n".join(lines)
    (HOME / "STATUS.md").write_text(content)
    if not STATUS_WT.is_dir():
        return
    (STATUS_WT / "STATUS.md").write_text(content)
    run(["git", "add", "STATUS.md"], STATUS_WT)
    if run(["git", "diff", "--cached", "--quiet"], STATUS_WT, check=False).returncode == 0:
        return
    run(["git", "commit", "-m", "chore(status): functional dispatcher status"], STATUS_WT)
    outcome = run(["git", "push", "origin", "HEAD:refs/heads/" + BRANCH], STATUS_WT, timeout=90, check=False)
    if outcome.returncode != 0:
        (HOME / "logs" / "push-error.log").write_text(outcome.stderr[-2000:])

def main():
    with LOCK.open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        pipeline_state = pipeline_tick()
        pipeline_summary = json.dumps({k:(v.get("phase"),v.get("sha"),v.get("result")) for k,v in pipeline_state.get("tasks",{}).items()},sort_keys=True)
        tasks = load(QUEUE, {"tasks": []})["tasks"]
        state = load(STATE, {"tasks": {}, "current": "none", "event": "created"})
        state["last_tick"] = now()
        task = next((t for t in tasks if state["tasks"].get(t["id"], {}).get("status") not in ("REVIEW_READY", "BLOCKED")), None)
        if task is None:
            state["current"] = "none"
            state["event"] = "idle; no approved pending tasks"
            last_published = state.get("idle_published_hour")
            hour = now()[:13]
            state["idle_published_hour"] = hour
            save(STATE, state)
            if last_published != hour or state.get("last_pipeline_summary") != pipeline_summary:
                state["last_pipeline_summary"] = pipeline_summary
                save(STATE, state)
                publish(state, tasks)
            return 0
        key = task["id"]
        state["current"] = key
        state["event"] = key + ": preparing isolated worktree"
        state["tasks"][key] = {"status": "STARTING", "result": "Preparing", "started_at": now()}
        save(STATE, state)
        publish(state, tasks)
        try:
            if task["mode"] != "read-only" or task["repo"] != "mlevin09/mmjewelai" or len(task["sha"]) != 40:
                raise RuntimeError("Invalid task contract")
            worktree = HOME / "worktrees" / key
            if not worktree.exists():
                run(["git", "worktree", "add", "--detach", str(worktree), task["sha"]], REPO, timeout=90)
            actual = run(["git", "rev-parse", "HEAD"], worktree).stdout.strip()
            if actual != task["sha"]:
                raise RuntimeError("SHA mismatch: " + actual)
            if run(["git", "status", "--porcelain"], worktree).stdout.strip():
                raise RuntimeError("Unexpected dirty worktree")
            state["tasks"][key] = {"status": "RUNNING", "result": "Codex analyzing exact SHA", "started_at": now()}
            state["event"] = key + ": Codex running"
            save(STATE, state)
            publish(state, tasks)
            prompt = task["prompt"] + "\nSafety: read only, no source edits, tests, cloud access, credentials, push, merge, deployment or other worktrees. Report exact evidence, limitations and next functional gate."
            log = HOME / "logs" / (key + ".log")
            with log.open("w") as out:
                result = subprocess.run([CODEX, "exec", "-s", "read-only", "-C", str(worktree), "-"], input=prompt, text=True, stdout=out, stderr=subprocess.STDOUT, timeout=1500, check=False)
            (HOME / "reports" / (key + ".txt")).write_text(log.read_text(errors="replace")[-50000:])
            if run(["git", "status", "--porcelain"], worktree).stdout.strip():
                raise RuntimeError("Source mutation detected")
            if result.returncode:
                raise RuntimeError("Codex exit " + str(result.returncode))
            state["tasks"][key] = {"status": "REVIEW_READY", "result": "Local report reports/" + key + ".txt", "ended_at": now()}
            state["event"] = key + ": report produced, awaiting coordinator"
        except Exception as exc:
            state["tasks"][key] = {"status": "BLOCKED", "result": str(exc)[:120], "ended_at": now()}
            state["event"] = key + ": blocked"
        finally:
            state["current"] = "none"
            state["last_tick"] = now()
            save(STATE, state)
            publish(state, tasks)
        return 0

if __name__ == "__main__":
    sys.exit(main())
