#!/usr/bin/env python3
"""Do the differences from GitHub that the skill names still hold? Asked of a real, throwaway Forgejo.

It wants FORGEJO_URL, FORGEJO_TOKEN of one user and FORGEJO_TOKEN_2 of another, both with all scopes, and creates a
repository there. .github/workflows/test.yml starts such a server in a container. When one of these fails after an
update, the server has changed: mend the table in skills/forgejo/SKILL.md and what forge.py does about it.
"""
import base64
import contextlib
import io
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/forgejo/scripts"))
import forge  # noqa: E402

URL, FIRST, SECOND = os.environ["FORGEJO_URL"], os.environ["FORGEJO_TOKEN"], os.environ["FORGEJO_TOKEN_2"]
CI = "on: [push, workflow_dispatch]\njobs:\n  nobody:\n    runs-on: no-such-label\n    steps:\n      - run: echo\n"
bad = 0


def as_user(token: str, repo: str) -> forge.Forge:
    os.environ["FORGEJO_TOKEN"] = token
    made = forge.Forge(URL, repo)
    made.signed()
    return made


def check(what: str, holds) -> None:
    global bad
    bad += not holds
    print("ok  " if holds else "FAIL", what)


def cli(*words: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = forge.main([*words, "--repo", REPO])
    return code, out.getvalue()


def answer(server: forge.Forge, method: str, path: str, body=None):
    try:
        return server.ask(method, path, body=body)[0]
    except forge.Refused as error:
        return str(error)


me = as_user(FIRST, "x/x").get("user")["login"]
other = as_user(SECOND, "x/x").get("user")["login"]
name = f"try-{int(time.time())}"
REPO = f"{me}/{name}"
one, two = as_user(FIRST, REPO), as_user(SECOND, REPO)
os.environ["FORGEJO_TOKEN"] = FIRST
print(one.get("version")["version"])
one.ask("POST", "user/repos", body={"name": name, "auto_init": True, "default_branch": "main"})
one.ask("PUT", f"REPO/collaborators/{other}", body={"permission": "write"})
one.ask("POST", "REPO/contents/.forgejo/workflows/ci.yml", body={"content": base64.b64encode(CI.encode()).decode(), "message": "ci", "branch": "main"})


def merged(server: forge.Forge, index: int, **more):
    """The server's answer to a merge, once it has done looking for conflicts."""
    for _ in range(30):
        said = answer(server, "POST", f"REPO/pulls/{index}/merge", {"Do": "squash", **more})
        if "try again later" not in str(said):
            break
        time.sleep(1)
    return said


def change(branch: str, title: str, **more) -> dict:
    content = base64.b64encode("".join(f"{n}\n" for n in range(1, 40)).encode()).decode()
    two.ask("POST", f"REPO/contents/{branch}.txt", body={"content": content, "message": branch, "branch": "main", "new_branch": branch})
    return two.ask("POST", "REPO/pulls", body={"title": title, "head": branch, "base": "main", **more})[0]


pull = change("a", "first", draft=True)
check("draft: true is ignored", pull["draft"] is False)
index = pull["number"]
check("GitHub's APPROVE is taken and stays PENDING", answer(one, "POST", f"REPO/pulls/{index}/reviews", {"event": "APPROVE", "body": "x"})["state"] == "PENDING")
check("nobody approves their own", "422" in answer(two, "POST", f"REPO/pulls/{index}/reviews", {"event": "APPROVED"}))
notes = [{"path": "nowhere.txt", "new_position": 1, "body": "x"}]
check("a comment on a file that isn't there is taken", isinstance(answer(one, "POST", f"REPO/pulls/{index}/reviews", {"event": "COMMENT", "comments": notes}), dict))
check("forge.py makes a draft", cli("write", "draft", str(index))[0] == 0 and one.get(f"REPO/pulls/{index}")["draft"] is True)
check("a draft is not merged", "405" in merged(one, index))
check("forge.py takes the draft away", cli("write", "ready", str(index))[0] == 0 and one.get(f"REPO/pulls/{index}")["draft"] is False)
check("another head is not merged", "409" in merged(one, index, head_commit_id="0" * 40))
check("forge.py approves", cli("write", "review", str(index), "--event", "approve")[1].endswith("APPROVED, 0 comments on lines\n"))
sha = pull["head"]["sha"]
one.ask("POST", f"REPO/statuses/{sha}", body={"state": "failure", "context": "try"})
check("forge.py doesn't merge what is red", cli("write", "merge", str(index), "--head", sha)[0] == forge.REFUSED)
merged(one, index)
check("the server merges it while it is red", one.get(f"REPO/pulls/{index}")["merged"] is True)
pull = change("b", "second")
check("forge.py merges a pull request that is seconds old", cli("write", "merge", str(pull["number"]), "--head", pull["head"]["sha"], "--unchecked")[0] == 0)

started = one.ask("POST", "REPO/actions/workflows/ci.yml/dispatches", body={"ref": "main", "return_run_info": True})[0]
one.ask("POST", "REPO/actions/workflows/ci.yml/dispatches", body={"ref": "main"})
check("limit without page is ignored", len(one.get("REPO/actions/runs", limit=1)["workflow_runs"]) > 1)
check("limit with page counts", len(one.get("REPO/actions/runs", limit=1, page=1)["workflow_runs"]) == 1)
head = one.get("REPO/branches/main")["commit"]["id"]
check("head_sha finds the whole hash", one.get("REPO/actions/runs", page=1, limit=5, head_sha=head)["total_count"] > 0)
check("head_sha finds no short one", one.get("REPO/actions/runs", page=1, limit=5, head_sha=head[:10])["total_count"] == 0)
check("ref wants refs/heads/", one.get("REPO/actions/runs", page=1, limit=5, ref="main")["total_count"] == 0 < one.get("REPO/actions/runs", page=1, limit=5, ref="refs/heads/main")["total_count"])
check("forge.py finds a run by its number", f"id {started['id']}," in cli("read", "run", str(started["run_number"]))[1])
check("forge.py says which label is missing", "no runner with the label no-such-label" in cli("read", "wait", str(started["run_number"]), "--timeout", "0")[1])
check("forge.py cancels", cli("write", "cancel", str(started["run_number"]))[0] == 0 and cli("read", "wait", str(started["run_number"]), "--every", "1", "--timeout", "20")[0] == forge.RED)
check("an unknown token comes back in the message", "nonsense" in answer(as_user("nonsense", REPO), "GET", "user"))
one.ask("DELETE", "REPO")
sys.exit(1 if bad else 0)
