#!/usr/bin/python3
"""Approved-task development followthrough for JewelAI. Never merges or deploys."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess

HOME = Path("/Users/user/.local/share/jewelai-dispatcher")
CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
CONFIG = HOME / "development_queue.json"
STATE = HOME / "development_state.json"
LOGS = HOME / "logs"
WORKTREES = HOME / "worktrees"

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

def call(args, cwd=None, timeout=90, check=True, input=None):
    if args[0] == "git":
        args = ["/usr/bin/git"] + args[1:]
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, input=input, timeout=timeout, check=False)
    if check and p.returncode:
        raise RuntimeError("cmd exit " + str(p.returncode) + ": " + " ".join(args[:3]) + " " + p.stderr[-900:])
    return p

def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default

def save(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    os.replace(temp, path)

def active_codex(worktree):
    p = call(["pgrep", "-fl", "codex exec"], check=False)
    return any(" -C " + str(worktree) + " " in line and "workspace-write" in line for line in p.stdout.splitlines())

def git(worktree, *args, check=True):
    return call(["git", "-C", str(worktree), *args], check=check)

def execute_codex(task, prompt, worktree, logname, sandbox="workspace-write"):
    logpath = LOGS / logname
    last_message = HOME / "reports" / (logname + ".last-message.txt")
    with logpath.open("w") as out:
        command = [CODEX, "exec", "-s", sandbox, "-C", str(worktree), "-o", str(last_message)]
        if sandbox == "read-only":
            command += ["-c", "model_reasoning_effort=high"]
        process = subprocess.run(command + ["-"], input=prompt, text=True, stdout=out, stderr=subprocess.STDOUT, timeout=900 if sandbox == "read-only" else 1800, check=False)
    return process.returncode, logpath

def run_review(task, sha, local, st, state):
    review_wt = WORKTREES / (task["id"] + "-REVIEW-" + sha[:10])
    if not review_wt.exists():
        git(HOME / "repo", "worktree", "add", "--detach", str(review_wt), sha)
    if git(review_wt, "rev-parse", "HEAD").stdout.strip() != sha:
        raise RuntimeError("review SHA mismatch")
    if git(review_wt, "status", "--porcelain").stdout.strip():
        raise RuntimeError("review worktree dirty")
    st["phase"] = "REVIEW_RUNNING"
    st["sha"] = sha
    st["updated"] = now()
    save(STATE, state)
    prompt = (
        "INDEPENDENT Codex functional acceptance for exact SHA " + sha + " on a separate read-only worktree. "
        + task["review_prompt"] + "\nInspect actual diff since baseline " + task["baseline_sha"]
        + ". Do not modify or test against a shared database, push, merge, deploy or change cloud. "
        + "Verify code behavior, focused tests/evidence and security invariants. "
        + "End the FINAL answer with a single exact last line: INDEPENDENT_VERDICT=PASS only if no material blockers; "
        + "otherwise end with INDEPENDENT_VERDICT=CHANGES_REQUIRED, with precise code/line findings. No other verdict."
    )
    returncode, logfile = execute_codex(task, prompt, review_wt, task["id"] + "-REVIEW-" + sha[:8] + ".log", sandbox="read-only")
    content = logfile.read_text(errors="replace")
    result_file = HOME / "reports" / (task["id"] + "-review-" + sha[:8] + ".txt")
    result_file.write_text(content[-60000:])
    if returncode:
        raise RuntimeError("reviewer process failed: " + str(returncode))
    # Only trust the final answer separately written by Codex; ignore echoed prompts and logs.
    last_message = HOME / "reports" / (logfile.name + ".last-message.txt")
    final_text = last_message.read_text(errors="replace") if last_message.exists() else ""
    tail = final_text.rstrip().splitlines()[-1].strip() if final_text.strip() else ""
    if tail not in ("INDEPENDENT_VERDICT=PASS", "INDEPENDENT_VERDICT=CHANGES_REQUIRED"):
        st["phase"] = "REVIEW_BLOCKED"
        st["result"] = "Review report missing explicit verdict"
        st["review_log"] = str(result_file)
        return
    st["review_log"] = str(result_file)
    if tail == "INDEPENDENT_VERDICT=CHANGES_REQUIRED":
        st["phase"] = "REWORK_REQUIRED"
        st["result"] = "Independent reviewer found changes required"
        return
    st["phase"] = "REVIEW_PASS"
    st["result"] = "Independent review PASS; checking exact-head push safeguards"

def tick():
    tasks = load(CONFIG, {"tasks":[]})["tasks"]
    state = load(STATE, {"tasks":{}})
    for task in tasks:
        key = task["id"]
        st = state["tasks"].setdefault(key, {"phase":"QUEUED"})
        if st["phase"] in ("PUSHED_DRAFT", "BRANCH_PUBLISHED", "BLOCKED", "REVIEW_BLOCKED"):
            continue
        worktree = WORKTREES / task["worktree"]
        try:
            phase = st["phase"]
            if phase == "REVIEW_RUNNING":
                review_wt = WORKTREES / (key + "-REVIEW-" + st["sha"][:10])
                active = call(["pgrep", "-fl", "codex exec"], check=False).stdout
                if str(review_wt) in active:
                    st["result"] = "Independent exact-SHA reviewer is actively running"
                    st["updated"] = now()
                    save(STATE, state)
                    break
                last_msg = HOME / "reports" / (key + "-REVIEW-" + st["sha"][:8] + ".log.last-message.txt")
                final = last_msg.read_text(errors="replace") if last_msg.exists() else ""
                verdict = final.rstrip().splitlines()[-1].strip() if final.strip() else ""
                if verdict == "INDEPENDENT_VERDICT=PASS":
                    st["phase"] = "REVIEW_PASS"
                    st["result"] = "Recovered independent review PASS from final message"
                elif verdict == "INDEPENDENT_VERDICT=CHANGES_REQUIRED":
                    st["phase"] = "REWORK_REQUIRED"
                    st["review_log"] = str(last_msg)
                    st["result"] = "Recovered independent review changes required"
                elif st.get("review_restarts", 0) < 1:
                    st["review_restarts"] = st.get("review_restarts", 0) + 1
                    st["phase"] = "DEV_COMMITTED"
                    st["result"] = "Interrupted reviewer will restart once on exact SHA"
                else:
                    st["phase"] = "REVIEW_BLOCKED"
                    st["result"] = "Reviewer interrupted twice; manual diagnosis required"
                st["updated"] = now()
                save(STATE, state)
                phase = st["phase"]
            if phase == "QUEUED":
                if not worktree.exists():
                    git(HOME / "repo", "worktree", "add", "-b", task["local_branch"], str(worktree), task["baseline_sha"])
                actual = git(worktree, "rev-parse", "HEAD").stdout.strip()
                if actual != task["baseline_sha"] or git(worktree, "status", "--porcelain").stdout.strip():
                    raise RuntimeError("queued task source does not match approved clean baseline")
                st["phase"] = "DEV_RUNNING"
                st["result"] = "Codex automatically started approved functional task"
                st["updated"] = now()
                save(STATE, state)
                rc, _ = execute_codex(task, task["development_prompt"] + "\nNo push, merge or cloud operations; commit locally and report evidence.", worktree, key + "-DEV.log")
                if rc:
                    raise RuntimeError("Codex development failed exit " + str(rc))
                phase = "DEV_RUNNING"
            if phase in ("QUEUED", "DEV_RUNNING", "REWORK_RUNNING"):
                if active_codex(worktree):
                    st["phase"] = phase if phase == "REWORK_RUNNING" else "DEV_RUNNING"
                    st["result"] = "Codex developing on isolated worktree"
                    st["updated"] = now()
                    save(STATE, state)
                    break
                if not worktree.exists():
                    raise RuntimeError("approved worktree missing")
                head = git(worktree, "rev-parse", "HEAD").stdout.strip()
                if git(worktree, "status", "--porcelain").stdout.strip():
                    modified = git(worktree, "status", "--porcelain").stdout.splitlines()
                    paths = [line[3:] for line in modified]
                    if any(not any(path.startswith(prefix) for prefix in task["allowed_paths"]) for path in paths):
                        raise RuntimeError("uncommitted files outside approved task: " + repr(paths))
                    git(worktree, "diff", "--check")
                    git(worktree, "add", "--", *paths)
                    git(worktree, "diff", "--cached", "--check")
                    git(worktree, "commit", "-m", "fix: " + task["id"].lower() + " followthrough")
                    head = git(worktree, "rev-parse", "HEAD").stdout.strip()
                if head == task["baseline_sha"]:
                    raise RuntimeError("Codex process exited without implementation commit")
                st["phase"] = "DEV_COMMITTED"
                st["sha"] = head
                st["result"] = "Development commit exists; independent review pending"
                st["updated"] = now()
                save(STATE, state)
                phase = "DEV_COMMITTED"
            if phase == "DEV_COMMITTED":
                if git(worktree, "status", "--porcelain").stdout.strip():
                    raise RuntimeError("dirty implementation worktree after commit")
                sha = git(worktree, "rev-parse", "HEAD").stdout.strip()
                run_review(task, sha, worktree, st, state)
                st["updated"] = now()
                save(STATE, state)
                phase = st["phase"]
            if phase == "REWORK_REQUIRED":
                if active_codex(worktree):
                    st["phase"] = "REWORK_RUNNING"
                    st["result"] = "Existing scoped Codex fix is running; no duplicate agent"
                    st["updated"] = now()
                    save(STATE, state)
                    break
                if git(worktree, "rev-parse", "HEAD").stdout.strip() != st.get("sha"):
                    st["phase"] = "DEV_COMMITTED"
                    st["result"] = "Scoped correction already committed; independent re-review queued"
                    st["updated"] = now()
                    save(STATE, state)
                    break
                if st.get("rework_attempts",0) >= 1:
                    st["phase"] = "BLOCKED"
                    st["result"] = "Independent reviewer still requires changes after bounded rework"
                else:
                    st["rework_attempts"] = st.get("rework_attempts",0) + 1
                    st["phase"] = "REWORK_RUNNING"
                    save(STATE, state)
                    feedback = Path(st["review_log"]).read_text(errors="replace")[-20000:]
                    prompt = task["development_prompt"] + "\nIndependent reviewer findings to fix (same approved scope):\n" + feedback + "\nUse targeted tests and commit final change locally. Do not push, merge, deploy or modify cloud/shared DB."
                    rc, log = execute_codex(task, prompt, worktree, key + "-REWORK.log")
                    if rc:
                        raise RuntimeError("rework Codex failed exit " + str(rc))
                    st["phase"] = "DEV_COMMITTED"
                    st["result"] = "Rework Codex returned; independent review queued"
                st["updated"] = now()
                save(STATE, state)
            if phase == "REVIEW_PASS":
                sha = git(worktree, "rev-parse", "HEAD").stdout.strip()
                if sha != st["sha"] or git(worktree, "status", "--porcelain").stdout.strip():
                    raise RuntimeError("candidate changed after review")
                files = git(worktree, "diff", "--name-only", task["baseline_sha"] + ".." + sha).stdout.splitlines()
                if not files or any(not any(f.startswith(prefix) for prefix in task["allowed_paths"]) for f in files):
                    raise RuntimeError("changed paths outside approved scope: " + repr(files))
                remote = git(worktree, "ls-remote", "origin", "refs/heads/" + task["branch"]).stdout.strip().split()
                is_new = not remote
                if is_new:
                    if not task.get("allow_new_branch", False) or not task["branch"].startswith("coordinator/story-"):
                        raise RuntimeError("unexpected missing PR branch; no push")
                elif remote[0] not in (task["baseline_sha"], task.get("expected_remote_sha"), sha):
                    raise RuntimeError("remote PR head moved; stopped to prevent overwriting concurrent work")
                if remote and remote[0] != sha:
                    git(worktree, "merge-base", "--is-ancestor", remote[0], sha)
                git(worktree, "diff", "--check", task["baseline_sha"] + ".." + sha)
                if is_new or remote[0] != sha:
                    git(worktree, "push", "origin", sha + ":refs/heads/" + task["branch"])
                st["phase"] = "BRANCH_PUBLISHED" if task.get("allow_new_branch", False) else "PUSHED_DRAFT"
                st["result"] = ("Story backend branch published; Draft PR exact-head CI + E2E + independent Story acceptance required" if task.get("allow_new_branch", False) else "Draft PR updated; GitHub exact-head CI and coordinator acceptance required")
                st["sha"] = sha
                st["updated"] = now()
                save(STATE, state)
            break
        except Exception as exc:
            st["phase"] = "BLOCKED"
            st["result"] = str(exc)[:280]
            st["updated"] = now()
            save(STATE, state)
            break
    return state
