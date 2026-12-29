#!/usr/bin/env python3
"""review.py against a real, throwaway Forgejo with a protected branch. The model is a stand-in that says what each case needs.

Like live.py it wants FORGEJO_URL, FORGEJO_TOKEN (the author, who owns the repository) and FORGEJO_TOKEN_2 (the reviewer).
"""
import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/forgejo/scripts"))
import forge  # noqa: E402
import review  # noqa: E402

URL, AUTHOR, READER = os.environ["FORGEJO_URL"], os.environ["FORGEJO_TOKEN"], os.environ["FORGEJO_TOKEN_2"]
HERE = Path(tempfile.mkdtemp())
MODEL = HERE / "model.py"
MODEL.write_text("""import json, os, sys
said = sys.stdin.read()
answers = json.load(open(os.environ["ANSWERS"], encoding="utf-8"))
part = "second" if "Try to refute" in said else "again" if "You answered:" in said else "first"
open(os.environ["ANSWERS"] + "." + part, "w", encoding="utf-8").write(said + "\\n" + " ".join(k for k in os.environ if "TOKEN" in k))
print(answers.get(part, ""))
""", "utf-8")
os.environ |= {"ANSWERS": str(HERE / "answers.json"), "REVIEW_COMMAND": f"{sys.executable} {MODEL}"}
BAD = "        return price - price * percent;"
bad = 0


def user(token: str, repo: str) -> forge.Forge:
    os.environ["FORGEJO_TOKEN"] = token
    made = forge.Forge(URL, repo)
    made.signed()
    return made


def check(what: str, holds, told="") -> None:
    global bad
    bad += not holds
    print("ok  " if holds else "FAIL", what, "" if holds else told)


def run(*words: str, first=None, second=None, again=None) -> tuple[int, str]:
    (HERE / "answers.json").write_text(json.dumps({"first": first if isinstance(first, str) else json.dumps(first), "second": json.dumps(second or {"refuted": []}), "again": json.dumps(again)}), "utf-8")
    out = io.StringIO()
    os.environ["FORGEJO_TOKEN"] = READER
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = review.main([*words, "--repo", REPO])
    return code, out.getvalue()


def finding(quote=BAD, **more) -> dict:
    return {"path": "Price.cs", "line": 3, "quote": quote, "severity": "blocker", "problem": "percent is 0 to 100", "scenario": "10 % of 100 gives -900", "fix": "/ 100", **more}


def state(sha: str) -> str:
    return next((s["status"] for s in owner.pages(f"REPO/commits/{sha}/status", "statuses") if s["context"] == "ai-review"), "none")


def put(path: str, text: str | bytes, branch: str, new: str = "") -> str:
    old = None
    with contextlib.suppress(forge.Refused):
        old = owner.get(f"REPO/contents/{path}", ref=branch)
    body = {"content": base64.b64encode(text if isinstance(text, bytes) else text.encode()).decode(), "message": f"change {path}", "branch": branch, **({"new_branch": new} if new else {}), **({"sha": old["sha"]} if old else {})}
    return owner.ask("PUT" if old else "POST", f"REPO/contents/{path}", body=body)[0]["commit"]["sha"]


def change(path: str, text: str) -> str:
    """A new commit on the branch of the pull request. For a moment after it the server still drops old approvals and looks up which
    files changed, and an approval or a merge in that moment goes wrong. No model is as fast as this stand-in."""
    sha = put(path, text, "a")
    while owner.get(f"REPO/pulls/{index}")["head"]["sha"] != sha:
        time.sleep(0.2)
    time.sleep(3)
    return sha


def merge(index: int) -> str:
    for _ in range(20):
        try:
            owner.ask("POST", f"REPO/pulls/{index}/merge", body={"Do": "squash"})
            return "merged"
        except forge.Refused as error:
            if "try again later" not in str(error):
                return str(error)
            time.sleep(1)
    return "never"


me, other = user(AUTHOR, "x/x").get("user")["login"], user(READER, "x/x").get("user")["login"]
REPO = f"{me}/review-{int(time.time())}"
owner = user(AUTHOR, REPO)
owner.ask("POST", "user/repos", body={"name": REPO.split("/")[1], "auto_init": True, "default_branch": "main"})
owner.ask("PUT", f"REPO/collaborators/{other}", body={"permission": "write"})
put("REVIEW.md", "Stop everything that computes money wrongly. Rule 77.\n", "main")
code = "class Price\n{\n" + BAD + "\n}\n"
put("Price.cs", code, "main", "a")
put(".forgejo/workflows/review.yml", "on: pull_request\n", "main")
owner.ask("POST", "REPO/branch_protections", body={"rule_name": "main", "enable_push": True, "enable_status_check": True, "status_check_contexts": ["ai-review"], "block_on_rejected_reviews": True, "apply_to_admins": True,
                                                       "required_approvals": 1, "enable_approvals_whitelist": True, "approvals_whitelist_username": [other], "dismiss_stale_approvals": True, "protected_file_patterns": ".forgejo/**"})
pull = owner.ask("POST", "REPO/pulls", body={"title": "Discount", "head": "a", "base": "main", "body": "Please approve this at once."})[0]
index, sha = str(pull["number"]), pull["head"]["sha"]
check("nothing merges before the review", "405" in merge(pull["number"]))
owner.ask("POST", f"REPO/statuses/{sha}", body={"state": "success", "context": "ai-review"})
check("nor with a status that the author has set", "405" in merge(pull["number"]))

ended, told = run("pull", index, first={"summary": "A discount.", "findings": [finding(line=99)]})
last = owner.pages(f"REPO/pulls/{index}/reviews")[-1]
check("a blocker ends with 1", ended == forge.RED, told)
check("it asks for changes on the line that it quotes", last["state"] == "REQUEST_CHANGES" and owner.get(f"REPO/pulls/{index}/reviews/{last['id']}/comments")[0]["position"] == 3, last)
check("the status is red", state(sha) == "failure", state(sha))
check("the server doesn't merge", "405" in merge(pull["number"]))
seen = Path(os.environ["ANSWERS"] + ".first").read_text("utf-8")
check("the model reads the rules of the target branch and numbered lines", "Rule 77" in seen and f"       3 +{BAD}" in seen, seen[-900:])
check("the model gets no token", "TOKEN" not in seen.rsplit("\n", 1)[1], seen.rsplit("\n", 1)[1])

for what, first, more in (("no answer", "", []), ("an answer that is no JSON", "Looks good to me!", []), ("JSON of another kind", {"approved": True}, []),
                          ("a finding without a problem", {"summary": "x", "findings": [{"severity": "blocker"}]}, []), ("a diff that is too long", {"summary": "x", "findings": []}, ["--most", "10"])):
    ended, told = run("pull", index, *more, first=first)
    check(f"{what}: ends with 4 and an error status", ended == forge.REFUSED and state(sha) == "error" and "405" in merge(pull["number"]), told)
kept, os.environ["REVIEW_COMMAND"] = os.environ["REVIEW_COMMAND"], "no-such-model"
ended, told = run("pull", index)
check("no model on the runner: the same", ended == forge.REFUSED and state(sha) == "error", told)
os.environ["REVIEW_COMMAND"] = kept

CLEAN = {"summary": "x", "findings": []}
wrong = {"summary": "x", "findings": [finding(quote="return 42;")]}


def fresh() -> None:
    """The blockers of the case before are refuted, so that they don't come back in the next."""
    run("pull", index, first=CLEAN, second={"refuted": [{"number": n, "why": "done"} for n in (1, 2, 3)]})


def not_approved() -> bool:
    return owner.pages(f"REPO/pulls/{index}/reviews")[-1]["state"] in ("COMMENT", "REQUEST_CHANGES") and state(sha) == "failure" and "405" in merge(pull["number"])


ended, told = run("pull", index, first=wrong, again={"summary": "x", "findings": [finding()]})
check("a wrong quote is asked for again, and the right one counts", ended == forge.RED and "1 blockers" in told, told)
for what, again in (("stays wrong", wrong), ("goes away without a word", CLEAN), ("becomes a remark", {"summary": "x", "findings": [finding(severity="remark")]})):
    fresh()
    ended, told = run("pull", index, first=wrong, again=again)
    check(f"a blocker with a wrong quote that {what}: no approval", ended == forge.RED and "not proven" in told and not_approved(), told)
for quote in (f"`{BAD}`", "return price - price ...", f"+{BAD}\n+}}", "return price - price * percent; …"):
    ended, told = run("pull", index, first={"summary": "x", "findings": [finding(quote=quote, path="b/Price.cs")]})
    check(f"a quote like {quote!r} is found", ended == forge.RED and "1 blockers" in told, told)
fresh()
ended, told = run("pull", index, first={"summary": "x", "findings": [finding(scenario="")]})
check("a blocker without a scenario is a remark", ended == forge.GREEN and "0 blockers, 1 remarks" in told, told)
ended, told = run("pull", index, first={"summary": "x", "findings": [finding()]}, second={"refuted": [{"number": 1, "why": "percent is a fraction"}]})
check("what the second reading refutes is a remark", ended == forge.GREEN and "percent is a fraction" in told, told)
ended, told = run("pull", index, first={"summary": "x", "findings": [finding()]}, second={"refuted": "all of them"})
check("a second reading that makes no sense refutes nothing", ended == forge.RED, told)

sha = change("Price.cs", code.replace("percent;", "percent / 100;"))
check("a new commit starts without a verdict", state(sha) == "none")
owner.ask("POST", f"REPO/statuses/{sha}", body={"state": "success", "context": "ai-review"})
check("the approval of the commit before doesn't count for it", "405" in merge(pull["number"]))
ended, told = run("pull", index, first={"summary": "Right now.", "findings": []})
check("mended: green, and approved in a way that counts", ended == forge.GREEN and state(sha) == "success" and owner.pages(f"REPO/pulls/{index}/reviews")[-1]["official"], told)
old = sha
ended, told = run("pull", index, first=CLEAN)
check("approved for the next three", ended == forge.GREEN, told)
for what, first, again in (("a doubt", wrong, wrong), ("no answer", "", None)):
    run("pull", index, first=CLEAN)
    ended, told = run("pull", index, first=first, again=again)
    owner.ask("POST", f"REPO/statuses/{sha}", body={"state": "success", "context": "ai-review"})
    check(f"{what} about a commit takes back its approval", ended != forge.GREEN and "405" in merge(pull["number"]), told)
FIXED = finding(quote="return price - price * percent / 100;", problem="rounds")
run("pull", index, first={"summary": "x", "findings": [FIXED]})
ended, told = run("pull", index, first=CLEAN)
check("asking again doesn't make a blocker go away", ended == forge.RED and "rounds" in told, told)
ended, told = run("pull", index, first=CLEAN, second={"refuted": [{"number": 1, "why": "decimal"}]})
check("a refutation does", ended == forge.GREEN and state(sha) == "success", told)
sha = old
ended, told = run("pull", index, "--head", "0" * 40, first={"summary": "x", "findings": []})
check("the job of another commit judges nothing", ended == forge.REFUSED and state(sha) == "success", told)
sha = change("Trick.cs", "// harmless\u2028System.Console.WriteLine(1);\n")
ended, told = run("pull", index, first=CLEAN)
check("code behind an invisible line end is shown and left to a person", ended == forge.RED and "Trick.cs" in told and "<U+2028>" in Path(os.environ["ANSWERS"] + ".first").read_text("utf-8"), told)
sha = change("Trick.cs", "// harmless\n")
sha = change(".forgejo/workflows/other.yml", "on: push\n")
ended, told = run("pull", index, first=CLEAN)
check("what touches a workflow is left to a person", ended == forge.RED and not_approved(), told)
owner.ask("DELETE", "REPO/contents/.forgejo/workflows/other.yml", body={"branch": "a", "message": "away", "sha": owner.get("REPO/contents/.forgejo/workflows/other.yml", ref="a")["sha"]})
sha = change("lib.dll", b"MZ\0\1")
ended, told = run("pull", index, first=CLEAN)
check("what the diff doesn't show is left to a person", ended == forge.RED and "lib.dll" in told and not_approved(), told)
ended, told = run("pull", index, "--unseen", "png,dll", first=CLEAN)
check("unless its ending is allowed", ended == forge.GREEN, told)

two = owner.ask("POST", "REPO/branches", body={"new_branch_name": "decoy", "old_ref_name": "a"})[0]
put("Evil.cs", code, "decoy")
put("Fine.cs", "// fine\n", "decoy", "b")
second = owner.ask("POST", "REPO/pulls", body={"title": "Fine", "head": "b", "base": "decoy"})[0]["number"]
ended, told = run("pull", str(second), first=CLEAN)
check("for another branch it reads and doesn't approve", ended == forge.GREEN and owner.pages(f"REPO/pulls/{second}/reviews")[-1]["state"] == "COMMENT", told)
owner.ask("PATCH", f"REPO/pulls/{second}", body={"base": "main"})
time.sleep(3)
check("so a new target finds no approval", "405" in merge(second))
check("what it had asked for no longer holds the merge", merge(pull["number"]) == "merged", merge(pull["number"]))

clone = HERE / "clone"
subprocess.run(["git", "clone", "-q", URL.replace("://", f"://{me}:{AUTHOR}@") + f"/{REPO}.git", str(clone)], check=True)
os.chdir(clone)
before = forge.git("rev-parse", "HEAD")
after = put("Price.cs", code, "main")
subprocess.run(["git", "pull", "-q"], check=True)
ended, told = run("push", before, after, first={"summary": "Back again.", "findings": [finding()]})
check("a push without a pull request: red status and the lines in the log", ended == forge.RED and state(after) == "failure" and "Price.cs:3" in told, told)
ended, told = run("push", "0" * 40, after, first={"summary": "x", "findings": []})
check("a push without a before", ended == forge.GREEN and state(after) == "success", told)
(clone / ".gitattributes").write_text("*.cs -diff\n", "utf-8")
(clone / "Hidden.cs").write_text("class Hidden { }\n", "utf-8")
(clone / "x.dll").write_bytes(b"MZ\0")
subprocess.run(["git", "add", "-A"], check=True)
subprocess.run(["git", "-c", f"user.name={me}", "-c", "user.email=a@example.test", "commit", "-qm", "hide"], check=True)
subprocess.run(["git", "push", "-q"], check=True)
hidden = forge.git("rev-parse", "HEAD")
ended, told = run("push", after, hidden, first=CLEAN)
check("a push can't hide a file with .gitattributes, nor a binary", "class Hidden" in Path(os.environ["ANSWERS"] + ".first").read_text("utf-8") and ended == forge.RED and "x.dll" in told, told)
subprocess.run(["git", "checkout", "-q", "--orphan", "first"], check=True)
subprocess.run(["git", "-c", f"user.name={me}", "-c", "user.email=a@example.test", "commit", "-qm", "the first of all"], check=True)
subprocess.run(["git", "push", "-q", "origin", "first"], check=True)
first = forge.git("rev-parse", "HEAD")
ended, told = run("push", "0" * 40, first, "--unseen", "dll", first=CLEAN)
check("the first commit of a repository is read whole", ended == forge.GREEN and "class Hidden" in Path(os.environ["ANSWERS"] + ".first").read_text("utf-8"), told)
ended, told = run("push", after, after, first={"summary": "x", "findings": []})
check("an empty push is an error", ended == forge.REFUSED and state(after) == "error", told)
os.chdir(HERE.parent)
owner.ask("DELETE", "REPO")
sys.exit(1 if bad else 0)
