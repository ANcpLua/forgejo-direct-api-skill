#!/usr/bin/env python3
"""forge.py: Forgejo from the command line, for coding agents. One file, Python 3.9 or later, nothing to install.

    python forge.py read ...     looks and changes nothing, so an agent can be allowed all of it at once
    python forge.py write ...    changes something on the server, and says what the server made of it

Run it inside a clone and it takes the instance and the repository from the git remote and signs in with what git
itself uses for that host (`git credential fill`), so nobody handles a token. Elsewhere, and in CI, set FORGEJO_URL and
FORGEJO_TOKEN, and name the repository with --repo OWNER/NAME. The token goes to that one address and nowhere else.

RUN is the number that the web page shows. The API wants another one, the id, and this file translates; `id:17` and the
address of the page work too. In PATH, REPO stands for repos/OWNER/NAME. Leave out the slash in front: Git Bash on
Windows would turn /repos into a folder of its own.

It ends with 0 when it went well, with 1 when CI is red, 2 when the time was up, 3 when no run came or all were skipped, and
with 4 when it could not do what was asked; then the last line says why.
"""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

GREEN, RED, TIME_UP, NO_RUN, REFUSED = range(5)
PAGE = 50  # the server's usual maximum, `max_response_items` in GET /settings/api
FINAL = {"success", "failure", "cancelled", "skipped"}
FINE = {"success", "skipped"}
EVENTS = {"approve": "APPROVED", "request-changes": "REQUEST_CHANGES", "comment": "COMMENT"}
STATES = ["pending", "success", "error", "failure", "warning", "skipped"]
STYLES = ["merge", "rebase", "rebase-merge", "squash", "fast-forward-only"]
DRAFT = re.compile(r"^\s*((WIP:|\[WIP\])\s*)+", re.I)  # the prefixes a server has unless its app.ini names others
STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ?")
TROUBLE = re.compile(r"\b(errors?|fail(ed|ure|ures|s)?|exceptions?|fatal|traceback|panic(ked)?|assert\w*|denied|not found|cannot|fehler\w*|fehlgeschlagen|ausnahme)\b", re.I)
HARMLESS = re.compile(r"\b(0|no) (errors?|failed|failures?|exceptions?|fehler)\b|\b(failed|errors?|failures?|fehler|fehlerhaft): *0\b", re.I)


class Refused(Exception):
    """It could not be done, and the text says why and what to do."""


# ---------------------------------------------------------------- the server


class StayHome(urllib.request.HTTPRedirectHandler):
    """urllib would carry the sign-in along to wherever a redirect points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if origin(newurl) != origin(req.full_url):
            raise Refused(f"{req.full_url} sends on to another address, {newurl}. The sign-in was not sent there.")
        if req.get_method() != "GET":  # urllib would repeat it as a GET, and nothing would be written
            raise Refused(f"Nothing was written: the repository has moved, to {newurl}. `read get REPO --pick full_name` tells its name.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def origin(url: str) -> tuple:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or {"https": 443, "http": 80}.get(parts.scheme)


class Forge:
    def __init__(self, base: str, repo: str | None, remote_path: str = ""):
        self.base, self.repo, self.remote_path = base.rstrip("/"), repo, remote_path
        self.guessed = False
        self.secret = self.sign_in = None
        context = ssl.create_default_context()  # on Windows that is the certificate store of the system
        if os.environ.get("FORGEJO_CA_FILE"):
            try:
                context.load_verify_locations(os.environ["FORGEJO_CA_FILE"])
            except OSError as error:  # ssl.SSLError is one too
                raise Refused(f"FORGEJO_CA_FILE {os.environ['FORGEJO_CA_FILE']}: {error}") from None
        handlers = [StayHome, urllib.request.HTTPSHandler(context=context)]
        if urllib.parse.urlsplit(self.base).hostname in ("127.0.0.1", "localhost", "::1"):
            handlers.append(urllib.request.ProxyHandler({}))  # else a proxy that is set would get the token for this very computer
        self.opener = urllib.request.build_opener(*handlers)

    def signed(self) -> str | None:
        if self.sign_in is None:
            self.sign_in = ""
            token, home = os.environ.get("FORGEJO_TOKEN"), os.environ.get("FORGEJO_URL", "")
            if token and home and origin(home) == origin(self.base):
                self.secret, self.sign_in = token, f"token {token}"
            else:
                name, password = git_credential(self.base, self.remote_path)
                if password:
                    self.secret = password
                    self.sign_in = "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()
        return self.sign_in or None

    def path(self, path: str) -> str:
        if re.match(r"^[A-Za-z]:[\\/]", path):
            raise Refused(f"The shell made a Windows path of it: {path}. Write it without the slash in front, repos/... or REPO/...")
        path = re.sub(r"^/?(api/v1/)?", "", path)
        if path == "REPO" or path.startswith(("REPO/", "repos/{owner}/{repo}")):
            if not self.repo:
                raise Refused("Which repository? Run it inside a clone or add --repo OWNER/NAME.")
            path = re.sub(r"^(REPO|repos/\{owner\}/\{repo\})", f"repos/{self.repo}", path)
        return path

    def ask(self, method: str, path: str, query=None, body=None, raw=False, content: bytes | None = None):
        """The answer and its headers. A read is tried three times when the server is busy, a write once: it may have worked."""
        url = path if path == f"{self.base}/swagger.v1.json" else f"{self.base}/api/v1/{self.path(path)}"
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query, doseq=True)
        headers = {"Accept": "*/*" if raw else "application/json", "User-Agent": "forge.py"}
        if self.signed():
            headers["Authorization"] = self.sign_in
        data = None
        if content is not None:
            data, headers["Content-Type"] = content, "application/octet-stream"
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        for attempt in range(3 if method == "GET" else 1):
            try:
                request = urllib.request.Request(url, data=data, headers=headers, method=method)
                with self.opener.open(request, timeout=60) as answer:
                    got = answer.read()
                    return (got if raw else json.loads(got) if got.strip() else None), answer.headers
            except urllib.error.HTTPError as error:
                if error.code in (502, 503, 504) and method == "GET" and attempt < 2:
                    time.sleep(1 + attempt)
                    continue
                raise Refused(self.why(method, url, error)) from None
            except json.JSONDecodeError:
                raise Refused(f"{url} answered with something that is no JSON. Is {self.base} a Forgejo?") from None
            except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as error:
                if method == "GET" and attempt < 2:
                    time.sleep(1 + attempt)
                    continue
                reason = getattr(error, "reason", error)
                after = "" if method == "GET" else " Whether it arrived is open: look before you send it again."
                guess = " The address was guessed from the ssh remote. Set FORGEJO_URL to what the browser shows." if self.guessed else ""
                raise Refused(f"{method} {url}: {reason}.{after}{guess}") from None

    def why(self, method: str, url: str, error: urllib.error.HTTPError) -> str:
        text = error.read().decode("utf-8", "replace")
        try:
            message = json.loads(text).get("message") or text
        except (json.JSONDecodeError, AttributeError):
            message = text[:300]
        hint = ""
        if error.code == 401:
            hint = " Not signed in: `git ls-remote` over https on this host makes git ask and remember, or set FORGEJO_URL and FORGEJO_TOKEN."
        elif error.code == 404 and self.lacks(method, url):
            hint = (f" This server is Forgejo {self.get('version')['version'].split('+')[0]} and has no such route. Jobs and logs of a run came with 16, "
                    f"steps and rerun with 17. In the browser: {self.base}/{self.repo}/actions")
        elif error.code == 404:
            hint = " Forgejo also says 404 for what this sign-in may not see." + ("" if self.sign_in else " Nobody is signed in.")
        return f"{error.code} for {method} {url.replace(self.base, '')}: {message.strip()}{hint}"

    def lacks(self, method: str, url: str) -> bool:
        start = f"{self.base}/api/v1/"
        if "/actions/" not in url or not url.startswith(start):
            return False
        try:
            return route_of(routes(self), method, url[len(start):].split("?")[0]) is None
        except Refused:
            return False

    def get(self, path: str, **query):
        return self.ask("GET", path, query)[0]

    def pages(self, path: str, key: str | None = None, most: int = 1000, **query) -> list:
        """All of a list. `page` always goes along: without it the lists of runs and tasks ignore `limit` and send everything."""
        items: list = []
        for page in range(1, 1000):
            answer, headers = self.ask("GET", path, {**query, "page": page, "limit": min(PAGE, most)})
            here = (answer or {}).get(key) if key else answer
            items += here or []
            total = headers.get("X-Total-Count") or ((answer or {}).get("total_count") if key else None)
            if not here or len(items) >= most or (total is not None and len(items) >= int(total)):
                break
        return items[:most]


def git(*words: str, given: str | None = None) -> str:
    quiet = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "", "SSH_ASKPASS": ""}
    try:
        done = subprocess.run(["git", *words], input=given, capture_output=True, encoding="utf-8", errors="replace", env=quiet, timeout=30)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def git_credential(base: str, path: str = "") -> tuple[str, str]:
    """git leaves the path out by itself unless credential.useHttpPath is on, and then it finds nothing without."""
    parts = urllib.parse.urlsplit(base)
    answer = git("-c", "credential.interactive=false", "credential", "fill", given=f"protocol={parts.scheme}\nhost={parts.netloc}\n" + (f"path={path}\n" if path else "") + "\n")
    found = dict(line.split("=", 1) for line in answer.splitlines() if "=" in line)
    return found.get("username", ""), found.get("password", "")


def place(repo: str | None) -> Forge:
    """The instance is FORGEJO_URL or the one of the clone. No option names another, so `read` can be allowed without a look at each call."""
    url = (os.environ.get("FORGEJO_URL") or "").rstrip("/")
    if repo and not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise Refused(f"--repo wants OWNER/NAME and got {repo}.")
    remote = git("remote", "get-url", "origin") or git("remote", "get-url", (git("remote").splitlines() or ["origin"])[0])
    if remote:
        base, name = remote_parts(remote, url)
        if not url or origin(url) == origin(base):
            url, repo = base, repo or name
    if not url:
        raise Refused("Which Forgejo? Run it inside a clone or set FORGEJO_URL.")
    web = remote.startswith("http")
    forge = Forge(url, repo, urllib.parse.urlsplit(remote).path.strip("/") if web else "")
    forge.guessed = bool(remote) and not web and not os.environ.get("FORGEJO_URL")
    return forge


def remote_parts(remote: str, home: str = "") -> tuple[str, str]:
    """`https://host/sub/owner/name.git`, `ssh://git@host:2222/owner/name.git` or `git@host:owner/name.git`."""
    short = re.match(r"^[\w.-]+@([\w.-]+):(?!//)(.+)$", remote)
    if short:
        host, path, base = short[1], short[2], f"https://{short[1]}"
    else:
        parts = urllib.parse.urlsplit(remote)
        host, path = parts.hostname or "", parts.path
        port = f":{parts.port}" if parts.port and parts.scheme != "ssh" else ""
        base = f"{'http' if parts.scheme == 'http' else 'https'}://{host}{port}"
    pieces = re.sub(r"\.git/?$", "", path.strip("/")).split("/")
    if not host or len(pieces) < 2:
        raise Refused(f"No instance and repository in the remote {re.sub(r'//[^/@]*@', '//', remote)}. Set FORGEJO_URL and add --repo.")
    if home and urllib.parse.urlsplit(home).hostname == host:
        base = home  # it knows the port and the folder, which an ssh remote doesn't
    elif len(pieces) > 2:
        base += "/" + "/".join(pieces[:-2])
    return base, "/".join(pieces[-2:])


# ---------------------------------------------------------------- what it prints


def tidy(text, most: int | None = None) -> str:
    """One line of it, without the control characters that a comment or a log could carry into a terminal."""
    line = re.sub(r"\s+", " ", plain(str(text if text is not None else ""))).strip()
    return line if most is None or len(line) <= most else line[: most - 3] + "..."


def plain(text: str) -> str:
    text = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", text)
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", text.replace("\r\n", "\n"))


def when(stamp: str | None) -> str:
    """In the time of this computer; the server sends UTC or its own."""
    try:
        return datetime.fromisoformat(re.sub(r"\.\d+", "", stamp or "").replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return stamp or ""


def indent(text: str, by: str = "    ") -> str:
    return "\n".join(by + line for line in plain(text or "").strip().splitlines())


def slim(value):
    """A run is 9,000 characters of JSON, most of them the repository and its owner once more. This keeps what tells something."""
    if isinstance(value, list):
        return [slim(item) for item in value]
    if not isinstance(value, dict):
        return value
    if "login" in value and "avatar_url" in value:
        return value["login"]
    if "full_name" in value and "clone_url" in value and "owner" in value:
        return value["full_name"]
    kept = {key: slim(item) for key, item in value.items() if key != "event_payload"}
    return {key: item for key, item in kept.items() if item not in (None, "", [], {}) and not str(item).startswith(("0001-01-01T", "1970-01-01T"))}


def picked(item, names: list[str]) -> str:
    row = []
    for name in names:
        value = item
        for part in name.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        row.append(tidy(json.dumps(slim(value), ensure_ascii=False) if isinstance(value, (dict, list)) else value))
    return "\t".join(row)


def to_file(name: str, content: bytes) -> str:
    try:
        with open(name, "xb") as file:  # a new one only: what reads must not write over anything
            file.write(content)
    except OSError as error:
        raise Refused(f"--out {name}: {error.strerror}.") from None
    return f"{len(content)} bytes in {name}"


# ---------------------------------------------------------------- runs


def find_run(forge: Forge, word: str) -> dict:
    if word.startswith("id:"):
        return forge.get(f"REPO/actions/runs/{number(word[3:])}")
    page = re.search(r"/actions/runs/(\d+)", word)
    wanted = number(page[1] if page else word)
    found = forge.pages("REPO/actions/runs", "workflow_runs", most=1, run_number=wanted)
    if not found:
        raise Refused(f"No run has the number {wanted} in {forge.repo}. `read runs` lists them.")
    return found[0]


def number(word: str) -> int:
    if not re.fullmatch(r"#?\d+", word):
        raise Refused(f"{word} is no number.")
    return int(word.lstrip("#"))


def event_of(run: dict) -> str:
    return run.get("trigger_event") or run.get("event") or ""  # `event` is empty for a run that was started by hand


def run_line(run: dict) -> str:
    seconds = round((run.get("duration") or 0) / 1e9)
    return "  ".join([f"{run['index_in_repo']}", run["status"], run.get("workflow_id") or "", event_of(run), run.get("prettyref") or "",
                      (run.get("commit_sha") or "")[:10], f"{seconds}s", when(run.get("created")), tidy(run.get("title"), 60)])


def job_line(job: dict) -> str:
    line = f"  {job['status']}  {job['name']}  (job id {job['id']}, attempt {job.get('attempt') or 1})"
    if job["status"] == "waiting" and not job.get("task_id"):
        line += f"  no runner with the label {' + '.join(job.get('runs_on') or ['?'])} has taken it"
    if job["status"] == "blocked":
        line += f"  waits for {', '.join(job.get('needs') or ['an approval'])}"
    return line


def jobs_of(forge: Forge, run: dict) -> list:
    return forge.get(f"REPO/actions/runs/{run['id']}/jobs") or []


def job_log(forge: Forge, job: dict, step: dict | None = None) -> list[str]:
    content, _ = forge.ask("GET", f"REPO/actions/jobs/{job['id']}/logs", {"step": step["number"]} if step else None, raw=True)
    return [STAMP.sub("", line) for line in plain(content.decode("utf-8", "replace")).splitlines()]


def failed_step(forge: Forge, job: dict) -> dict | None:
    """The first that failed. Of a whole log the end is mostly cleaning up."""
    try:
        steps = (forge.get(f"REPO/actions/jobs/{job['id']}") or {}).get("steps") or []
    except Refused:  # Forgejo 16 has the log and not the steps
        return None
    return next((step for step in steps[1:-1] if step["status"] == "failure"), None)


def gist(lines: list[str], tail: int, find: str | None = None) -> list[str]:
    """The lines that speak of trouble, numbered, and the end."""
    start = max(0, len(lines) - tail)
    if find:
        try:
            wanted = re.compile(find, re.I)
        except re.error as error:
            raise Refused(f"--find: {error}") from None
        hits = [i for i, line in enumerate(lines) if wanted.search(line)]
        start = len(lines)
    else:
        hits = [i for i, line in enumerate(lines[:start]) if TROUBLE.search(HARMLESS.sub("", line)) and not line.startswith("⭐")]
    out = [f"{i + 1}: {tidy(lines[i], 300)}" for i in hits[:40]]
    if len(hits) > 40:
        out.append(f"... {len(hits) - 40} more such lines")
    return out + [f"{i + 1}: {tidy(lines[i], 300)}" for i in range(start, len(lines))]


def show_log(forge: Forge, run: dict, args) -> None:
    jobs = jobs_of(forge, run)
    if args.job:
        chosen = [job for job in jobs if args.job in (job["name"], f"id:{job['id']}")]
        if not chosen:
            raise Refused(f"Run {run['index_in_repo']} has no job {args.job}, but: {', '.join(job['name'] for job in jobs)}.")
    else:
        chosen = [job for job in jobs if job["status"] == "failure"] or [job for job in jobs if job.get("task_id")][-1:]
    if not chosen:
        raise Refused(f"No job of run {run['index_in_repo']} has begun, so there is no log yet.")
    if args.out and len(chosen) > 1:
        raise Refused(f"--out takes one job. Add --job with one of: {', '.join(job['name'] for job in chosen)}.")
    for job in chosen:
        step = None if args.out or args.find or args.whole else failed_step(forge, job)
        lines = job_log(forge, job, step)
        what = f"step {step['number']}, {tidy(step['name'], 80)}: " if step else ""
        print(f"run {run['index_in_repo']}, job {job['name']}: {job['status']}, {what}{len(lines)} lines")
        if args.out:
            print(to_file(args.out, ("\n".join(lines) + "\n").encode()))
        else:
            print("\n".join(gist(lines, args.tail, args.find)))


def wait(forge: Forge, args) -> int:
    """Until every run of the commit is over. Of the runs of one workflow for one event on one branch the newest counts: it replaced the others."""
    began, said, settled = time.monotonic(), None, None
    if not args.run:
        args.sha = full_sha(args.sha)
    while True:
        if args.run:
            newest = [find_run(forge, args.run)]
        else:
            by_kind: dict = {}
            for run in forge.pages("REPO/actions/runs", "workflow_runs", head_sha=args.sha):
                kind = run.get("workflow_id"), event_of(run), run.get("prettyref")  # a tag on the same commit has runs of its own
                if kind not in by_kind or run["id"] > by_kind[kind]["id"]:
                    by_kind[kind] = run
            newest = sorted(by_kind.values(), key=lambda run: run["id"])
        waited, state = time.monotonic() - began, [(run["id"], run["status"]) for run in newest]
        if state != said and newest:
            print("; ".join(f"{run['index_in_repo']} {run['status']}" for run in newest), file=sys.stderr, flush=True)
        # Twice the same, because one push can start a second workflow a moment after the first.
        if newest and state == settled:
            break
        held = [run for run in newest if run.get("need_approval") and run["status"] not in FINAL]
        if held:
            print("\n".join(f"{run_line(run)}\n  waits until somebody approves it at {run.get('html_url')}" for run in held))
            return TIME_UP
        settled = state if newest and all(status in FINAL for _, status in state) else None
        if not newest and waited >= args.appear:
            print(f"No run for {args.sha[:10]} after {args.appear} s. Is it pushed, does a workflow in .forgejo/workflows fit the event, are Actions on?")
            return NO_RUN
        if waited >= args.timeout:
            print(f"Not over after {args.timeout} s:")
            for run in newest:
                print(run_line(run))
                print("\n".join(job_line(job) for job in jobs_of(forge, run) if job["status"] not in FINAL))
            return TIME_UP
        said = state
        time.sleep(min(args.every, 2) if settled else args.every)
    red, shown = [run for run in newest if run["status"] not in FINE], {}
    for run in newest:
        print(run_line(run))
    if all(run["status"] == "skipped" for run in newest):
        print("All were skipped, so nothing has looked at this commit.")
        return NO_RUN
    if red and all(run["status"] == "cancelled" for run in red):
        print("cancelled, not failed. A newer push to the same branch does that to runs that aren't over: is this still its head?")
    for run in red:
        try:
            jobs = jobs_of(forge, run)
        except Refused as error:  # an old server; that it is red is known all the same
            print(f"  {error}")
            continue
        for job in jobs:
            if job["status"] in FINE:
                continue
            print(job_line(job))
            if job["status"] == "failure" and job.get("task_id"):
                step = failed_step(forge, job)
                log = "\n".join(gist(job_log(forge, job, step), 15))
                if step:
                    log = f"step {step['number']}, {tidy(step['name'], 80)}\n{log}"
                known = shown.setdefault(log, run["index_in_repo"])
                print(indent(log if known == run["index_in_repo"] else f"the same log as in run {known}"))
    return RED if red else GREEN


def full_sha(word: str | None) -> str:
    """The filter `head_sha` knows whole hashes only; a short one finds nothing and says nothing."""
    if word and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", word):
        return word
    found = git("rev-parse", "--verify", "--quiet", f"{word or 'HEAD'}^{{commit}}")
    if not found:
        raise Refused(f"{word or 'HEAD'} is no commit of this clone. Give all 40 characters of its hash.")
    return found


# ---------------------------------------------------------------- pull requests


def checks_of(forge: Forge, sha: str) -> tuple[str, list]:
    """The newest status of each context, and what they come to. The server's own `state` counts a word it doesn't know too."""
    states = forge.pages(f"REPO/commits/{sha}/status", "statuses")
    values = {item["status"] for item in states}
    if not states:
        return "none", []
    if values & {"failure", "error"}:
        return "red", states
    if not values <= {"success", "warning", "skipped"}:
        return "pending", states
    return ("green" if "success" in values else "without a success"), states


def show_pull(forge: Forge, index: int, args) -> None:
    if args.diff:
        content, _ = forge.ask("GET", f"REPO/pulls/{index}.diff", raw=True)
        print(to_file(args.out, content) if args.out else plain(content.decode("utf-8", "replace")))
        return
    pull = forge.get(f"REPO/pulls/{index}")
    sha = pull["head"]["sha"]
    where = "merged" if pull.get("merged") else pull["state"] + (", draft" if pull.get("draft") else "")
    print(f"{index}  {where}  {tidy(pull['title'])}\nby {pull['user']['login']}, {pull['head']['label']} into {pull['base']['label']}, head {sha}")
    if pull["state"] == "open" and not pull.get("draft"):
        print("no conflict" if pull.get("mergeable") else "conflict, or the server is still looking")
    verdict, states = checks_of(forge, sha)
    print(f"checks: {verdict}" + "".join(f"\n  {s['status']}  {tidy(s['context'])}  {tidy(s.get('description'), 80)}" for s in states if s["status"] != "success"))
    print(indent(pull.get("body") or "", "  "))
    for file in forge.pages(f"REPO/pulls/{index}/files"):
        print(f"  {file['status']}  +{file['additions']} -{file['deletions']}  {tidy(file['filename'])}")
    for review in forge.pages(f"REPO/pulls/{index}/reviews"):
        print(f"review {review['id']}  {review['state']}{'  dismissed' if review.get('dismissed') else ''}{'  for an older commit' if review.get('stale') else ''}  by {(review.get('user') or {}).get('login')}")
        if review.get("body"):
            print(indent(review["body"]))
        for note in (forge.get(f"REPO/pulls/{index}/reviews/{review['id']}/comments") or []) if review.get("comments_count") else []:
            line = note.get("position") or f"{note.get('original_position')} (old)"
            print(f"  {tidy(note['path'])}:{line}{'  resolved' if note.get('resolver') else ''}\n{indent(note['body'])}")
    show_comments(forge, index)


def show_comments(forge: Forge, index: int) -> None:
    for comment in forge.get(f"REPO/issues/{index}/comments") or []:
        print(f"comment {comment['id']}  by {comment['user']['login']}  {when(comment['created_at'])}\n{indent(comment['body'])}")


def diff_lines(diff: str) -> dict:
    """For each file the lines that its hunks show, by number: `new` as the file is now, `old` as it was."""
    files: dict = {}
    now = None
    old = new = old_left = new_left = 0
    for line in diff.split("\n"):  # splitlines() would also part at a form feed or U+2028 inside a line
        if old_left > 0 or new_left > 0:
            mark = line[:1]
            if mark in ("+", " ", ""):
                now["new"][new] = line[1:]
                new, new_left = new + 1, new_left - 1
            if mark in ("-", " ", ""):
                now["old"][old] = line[1:]
                old, old_left = old + 1, old_left - 1
            continue
        head = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if head and now is not None:
            old, new = int(head[1]), int(head[3])
            old_left, new_left = int(head[2] or 1), int(head[4] or 1)
        elif line.startswith("diff --git "):
            now = {"new": {}, "old": {}}
        elif line.startswith(("--- ", "+++ ")) and now is not None:
            name = unquoted(line[4:].rstrip("\t\r"))
            if name != "/dev/null":
                files[name[2:]] = now
    return files


def unquoted(name: str) -> str:
    """Git writes a path with other than plain letters as "a/\\303\\274.txt"."""
    if not (name.startswith('"') and name.endswith('"')):
        return name
    inner = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), name[1:-1].encode())
    return re.sub(rb'\\(["\\])', rb"\1", inner).decode("utf-8", "replace")


def line_comments(forge: Forge, index: int, name: str) -> list[dict]:
    """Checked here, because the server takes a comment on a file or a line that the diff doesn't have and shows it nowhere."""
    notes = from_file(name, as_json=True)
    if not isinstance(notes, list):
        raise Refused('--lines wants a list: [{"path": "src/a.cs", "line": 12, "body": "..."}]; "old_line" for a line that is gone.')
    diff, _ = forge.ask("GET", f"REPO/pulls/{index}.diff", raw=True)
    shown, out, wrong = diff_lines(diff.decode("utf-8", "replace")), [], []
    for note in notes:
        path, side = str(note.get("path")).replace("\\", "/"), "old" if "old_line" in note else "new"
        line = note.get("old_line") if side == "old" else note.get("line")
        if path not in shown:
            wrong.append(f"{path} is not in the diff")
        elif line not in shown[path][side]:
            wrong.append(f"{path}:{line} is not in a hunk of the diff")
        elif not note.get("body"):
            wrong.append(f"{path}:{line} has no body")
        else:
            out.append({"path": path, "body": note["body"], ("old_position" if side == "old" else "new_position"): line})
    if wrong:
        raise Refused("Nothing was sent. " + "; ".join(wrong) + ". Put what belongs to no changed line into the text of the review.")
    return out


# ---------------------------------------------------------------- the server's own description


def routes(forge: Forge) -> dict:
    """`swagger.v1.json` of this very server, kept for a day: it is 870 KB."""
    folder = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "forge.py"
    kept = folder / (re.sub(r"\W+", "-", forge.base) + ".json")
    try:
        if time.time() - kept.stat().st_mtime < 86400:
            return json.loads(kept.read_text("utf-8"))
    except (OSError, ValueError):
        pass
    try:
        found, _ = forge.ask("GET", f"{forge.base}/swagger.v1.json")
    except Refused as error:
        raise Refused(f"{error} Without it, read references/endpoints.md.") from None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(found), "utf-8")
    except OSError:
        pass
    return found


def find_routes(api: dict, words: list[str]) -> list[str]:
    out = []
    for path, methods in api["paths"].items():
        for method, route in methods.items():
            line = f"{method.upper()} {path}  {tidy(route.get('summary'))}"
            if all(word.lower() in line.lower() for word in words):
                out.append(line)
    return sorted(out, key=lambda line: line.split(" ", 1)[1])


def route_of(api: dict, method: str, path: str) -> dict | None:
    """The route that a real path belongs to. One with fewer blanks wins: `releases/latest` before `releases/{id}`."""
    fits = []
    for pattern, methods in api["paths"].items():
        shape = re.sub(r"\\\{\w+\\\}", "[^/]+", re.escape(pattern.lstrip("/")).replace(r"\{filepath\}", ".+"))
        if method.lower() in methods and re.fullmatch(shape, path):
            fits.append((pattern.count("{"), methods[method.lower()]))
    return min(fits, key=lambda fit: fit[0])[1] if fits else None


def fields_of(api: dict, schema: dict) -> dict:
    if "$ref" in schema:
        schema = api["definitions"].get(schema["$ref"].rsplit("/", 1)[-1], {})
    return schema.get("properties") or {}


def kind(api: dict, field: dict) -> str:
    if "$ref" in field:
        name = field["$ref"].rsplit("/", 1)[-1]
        inner = api["definitions"].get(name, {})
        return name if inner.get("properties") else inner.get("type", name)
    if field.get("type") == "array":
        return f"[{kind(api, field.get('items') or {})}]"
    return " | ".join(field["enum"]) if field.get("enum") else field.get("type", "any")


def show_route(api: dict, method: str, path: str) -> None:
    wanted = "/" + re.sub(r"^REPO(?=/|$)", "repos/{owner}/{repo}", path.lstrip("/"))
    route = (api["paths"].get(wanted) or {}).get(method.lower())
    if not route:
        near = find_routes(api, [method, *re.findall(r"\w+", re.sub(r"\{.*?\}|REPO", "", path))[-1:]])
        raise Refused(f"No {method.upper()} {wanted} on this server. Near it: " + "; ".join(near[:8]))
    print(f"{method.upper()} {wanted}  {tidy(route.get('summary'))}")
    for given in route.get("parameters") or []:
        if given["in"] == "body":
            for name, field in fields_of(api, given["schema"]).items():
                print(f"  body {name}: {kind(api, field)}  {tidy(field.get('description'), 160)}")
        else:
            print(f"  {given['in']} {given['name']}: {given.get('type')}{'' if given.get('required') else ', optional'}  {tidy(given.get('description'), 160)}")
    print("  answers " + ", ".join(sorted(route.get("responses") or {})))


# ---------------------------------------------------------------- writing


def from_file(name: str, as_json: bool = False):
    """UTF-8 from a file or, with -, from the pipe. PowerShell 5.1 turns umlauts in a pipe into question marks, so a file is safer."""
    try:
        content = sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()
        text = content.decode("utf-16" if content[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
        return json.loads(text) if as_json else text.replace("\r\n", "\n")
    except (OSError, ValueError) as error:
        raise Refused(f"{name}: {error}") from None


def send(forge: Forge, method: str, path: str, body=None, query=None):
    """Forgejo ignores a field it doesn't know, `draft` in a new pull request for one, and answers as if all were well."""
    route = route_of(routes(forge), method, forge.path(path).split("?")[0])
    if route is None:
        raise Refused(f"No {method} {path} on this server. `read find` lists what there is.")
    if isinstance(body, dict):
        schema = next((given["schema"] for given in route.get("parameters") or [] if given["in"] == "body"), {})
        known = fields_of(routes(forge), schema)
        unknown = [name for name in body if known and name not in known]
        if unknown:
            raise Refused(f"Nothing was sent. The server would ignore {', '.join(unknown)}; it knows {', '.join(known)}.")
    return forge.ask(method, path, query, body)[0]


def retitle(forge: Forge, index: int, draft: bool) -> str:
    pull = forge.get(f"REPO/pulls/{index}")
    bare = DRAFT.sub("", pull["title"])
    if bool(pull.get("draft")) != draft:
        pull = send(forge, "PATCH", f"REPO/pulls/{index}", {"title": f"WIP: {bare}" if draft else bare})
    if bool(pull.get("draft")) != draft:
        raise Refused(f"The title is now {pull['title']}, and the server still says draft: {pull.get('draft')}. It may have other prefixes than WIP: and [WIP].")
    return f"{index} is {'a draft' if draft else 'ready'}: {tidy(pull['title'])}"


def merge(forge: Forge, args) -> str:
    pull = forge.get(f"REPO/pulls/{args.index}")
    head = pull["head"]["sha"]
    before = f"{args.index} was merged before, as {pull.get('merge_commit_sha')}." if pull.get("merged") else ""
    if len(args.head) < 7 or not head.startswith(args.head):
        raise Refused(f"{before or 'Not merged.'} The head is {head} now, and you looked at {args.head}. Read the new commits first.")
    if before:
        return before
    verdict, states = checks_of(forge, head)
    if verdict != "green" and not args.unchecked:
        bad = ", ".join(f"{tidy(s['context'])} {s['status']}" for s in states if s["status"] != "success")
        raise Refused(f"Not merged. Checks: {verdict}{' (' + bad + ')' if bad else ''}. The server alone would not have stopped it unless the branch is protected. "
                      "`read wait` waits for them, --unchecked merges in any case.")
    # Without merge_when_checks_succeed: with it the server forgets head_commit_id, and the first green check may be enough for it.
    body = {"Do": args.how, "head_commit_id": head, "delete_branch_after_merge": args.delete_branch}
    for attempt in range(15):
        try:
            send(forge, "POST", f"REPO/pulls/{args.index}/merge", body)
            break
        except Refused as error:
            if "try again later" in str(error) and attempt < 14:  # for some seconds after a push the server looks for conflicts
                time.sleep(2)
                continue
            now = forge.get(f"REPO/pulls/{args.index}")
            if now.get("merged") and now["head"]["sha"] == head:
                return f"{args.index} is merged, and then: {error}"  # the branch could not be deleted
            raise
    pull = forge.get(f"REPO/pulls/{args.index}")
    if pull.get("merged"):
        return f"{args.index} is merged as {pull.get('merge_commit_sha')}."
    raise Refused(f"The server took it, and {args.index} is still {pull['state']}. Look at the page.")


def review(forge: Forge, args) -> str:
    event = EVENTS[args.event]
    text = from_file(args.file) if args.file else ""
    notes = line_comments(forge, args.index, args.lines) if args.lines else []
    if event != "APPROVED" and not (text.strip() or notes):
        raise Refused("A review that doesn't approve needs a text (--file) or comments on lines (--lines).")
    head = args.head or forge.get(f"REPO/pulls/{args.index}")["head"]["sha"]
    made = send(forge, "POST", f"REPO/pulls/{args.index}/reviews", {"event": event, "body": text, "commit_id": head, "comments": notes})
    if made.get("state") != event:
        raise Refused(f"Review {made.get('id')} is there as {made.get('state')} and not as {event}, so others may not see it.")
    return f"review {made['id']}: {made['state']}, {len(notes)} comments on lines"


def comment(forge: Forge, args) -> str:
    text = from_file(args.file)
    if not text.strip():
        raise Refused("The comment is empty.")
    if args.sticky:
        mark = f"<!-- {args.sticky} -->"
        me = forge.get("user")["login"]
        text = f"{mark}\n{text}"
        for old in forge.get(f"REPO/issues/{args.index}/comments") or []:
            if old["user"]["login"] == me and old["body"].startswith(mark):
                send(forge, "PATCH", f"REPO/issues/comments/{old['id']}", {"body": text})
                return f"comment {old['id']} renewed"
    return f"comment {send(forge, 'POST', f'REPO/issues/{args.index}/comments', {'body': text})['id']}"


def release(forge: Forge, args) -> str:
    files = [Path(name) for name in args.asset or []]
    missing = [str(file) for file in files if not file.is_file()]
    if missing:
        raise Refused(f"Nothing was sent. No such file: {', '.join(missing)}.")
    body = {"tag_name": args.tag, "name": args.title or args.tag, "body": from_file(args.file) if args.file else "", "draft": args.draft, "prerelease": args.prerelease}
    if args.target:
        body["target_commitish"] = args.target
    try:
        made = send(forge, "POST", "REPO/releases", body)
    except Refused as error:
        if str(error).startswith("409"):
            raise Refused(f"There is a release {args.tag} already. {error}") from None
        raise
    for file in files:
        forge.ask("POST", f"REPO/releases/{made['id']}/assets", {"name": file.name}, content=file.read_bytes())
    return f"release {made['tag_name']}{', a draft' if made.get('draft') else ''}, {len(files)} files: {made['html_url']}"


def wiki(forge: Forge, args) -> str:
    text = from_file(args.file)
    body = {"title": args.title, "content_base64": base64.b64encode(text.encode()).decode(), "message": args.message or f"Update {args.title}"}
    path = page_path(forge, args.title)
    if not path:
        return f"new page {send(forge, 'POST', 'REPO/wiki/new', body)['html_url']}"
    old = forge.get(path)
    if base64.b64decode(old.get("content_base64") or "").decode("utf-8", "replace") == text:
        return f"nothing new for {old['html_url']}"
    return f"page renewed, {send(forge, 'PATCH', path, body)['html_url']}"


def page_path(forge: Forge, title: str) -> str | None:
    """From the list, because the address isn't the title: `a-b` lies at `a-b.-`, and a blank becomes a hyphen."""
    try:
        pages = forge.pages("REPO/wiki/pages")
    except Refused as error:
        if str(error).startswith("404"):  # there is no wiki before its first page
            return None
        raise
    return next((f"REPO/wiki/page/{page['sub_url']}" for page in pages if page["title"] == title), None)


def pairs(words: list[str] | None) -> dict:
    wrong = [word for word in words or [] if "=" not in word]
    if wrong:
        raise Refused(f"{wrong[0]} is no NAME=VALUE.")
    return dict(word.split("=", 1) for word in words or [])


# ---------------------------------------------------------------- the commands


def read(forge: Forge, args) -> int:
    do = args.command
    if do == "whoami":
        print(f"{forge.base}, Forgejo {forge.get('version')['version']}, repository {forge.repo or 'none'}")
        if forge.signed():
            print(f"signed in as {forge.get('user')['login']}")
        else:
            print(f"not signed in. Make a token at {forge.base}/user/settings/applications with write:repository, write:issue and read:user. Then run "
                  "`git ls-remote` in the clone, over https, and give your user name and the token when git asks.")
        if forge.repo:
            repo = forge.get("REPO")
            print(f"may: {', '.join(name for name, yes in (repo.get('permissions') or {}).items() if yes)}; default branch {repo['default_branch']}; Actions {'on' if repo.get('has_actions') else 'off'}")
    elif do == "runs":
        query = {"head_sha": full_sha(args.sha) if args.sha else None, "ref": f"refs/pull/{args.pr}/head" if args.pr else f"refs/heads/{args.branch}" if args.branch else None,
                 "status": args.status, "workflow_id": args.workflow}
        for run in forge.pages("REPO/actions/runs", "workflow_runs", most=args.most, **{k: v for k, v in query.items() if v}):
            print(run_line(run))
    elif do == "run":
        run = find_run(forge, args.run)
        print(f"{run_line(run)}\nid {run['id']}, {run.get('html_url')}" + ("\nneeds an approval before it starts" if run.get("need_approval") else ""))
        print("\n".join(job_line(job) for job in jobs_of(forge, run)))
    elif do == "log":
        show_log(forge, find_run(forge, args.run), args)
    elif do == "wait":
        return wait(forge, args)
    elif do == "prs":
        for pull in forge.pages("REPO/pulls", state=args.state, most=args.most, sort="recentupdate"):
            state = "merged" if pull.get("merged") else "draft" if pull.get("draft") else pull["state"]
            print(f"{pull['number']}  {state}  {pull['head']['label']} into {pull['base']['label']}  {pull['user']['login']}  {when(pull['updated_at'])}  {tidy(pull['title'], 80)}")
    elif do == "pr":
        show_pull(forge, args.index, args)
    elif do == "issues":
        for issue in forge.pages("REPO/issues", type="issues", state=args.state, most=args.most, **({"q": args.words} if args.words else {})):
            print(f"{issue['number']}  {issue['state']}  {issue['user']['login']}  {when(issue['updated_at'])}  {tidy(issue['title'], 100)}  {' '.join(tidy(label['name']) for label in issue.get('labels') or [])}")
    elif do == "issue":
        issue = forge.get(f"REPO/issues/{args.index}")
        print(f"{args.index}  {issue['state']}  {tidy(issue['title'])}\nby {issue['user']['login']}, {when(issue['created_at'])}\n{indent(issue.get('body') or '', '  ')}")
        show_comments(forge, args.index)
    elif do == "wiki":
        if args.title:
            path = page_path(forge, args.title)
            if not path:
                raise Refused(f"The wiki has no page {args.title}. `read wiki` lists them.")
            print(plain(base64.b64decode(forge.get(path)["content_base64"]).decode("utf-8", "replace")))
        else:
            print("\n".join(tidy(page["title"]) for page in forge.pages("REPO/wiki/pages")))
    elif do == "find":
        found = find_routes(routes(forge), args.words)
        print("\n".join(found[:60]) or "No route has all of these words.")
        if len(found) > 60:
            print(f"... {len(found) - 60} more, so add a word")
    elif do == "show":
        show_route(routes(forge), args.method, args.path)
    elif do == "get":
        query = pairs(args.query)
        if "registration-token" in args.path:
            raise Refused("That GET makes a credential and shows it. Register a runner with write send POST REPO/actions/runners.")
        if args.out:
            print(to_file(args.out, forge.ask("GET", args.path, query, raw=True)[0]))
            return GREEN
        content, headers = forge.ask("GET", args.path, query, raw=True)
        try:
            answer = json.loads(content)
        except ValueError:
            if b"\0" in content[:1000]:
                raise Refused("That is no text. Add --out FILE.") from None
            print(plain(content.decode("utf-8", "replace")))
            return GREEN
        items = answer if isinstance(answer, list) else next((v for v in answer.values() if isinstance(v, list)), [answer]) if isinstance(answer, dict) and "total_count" in answer else [answer]
        if args.pick:
            print("\n".join(picked(item, args.pick.split(",")) for item in items))
        else:
            print(json.dumps(slim(answer), ensure_ascii=False, indent=1))
        total = headers.get("X-Total-Count") or (answer.get("total_count") if isinstance(answer, dict) else None)
        if total and int(total) > len(items):
            print(f"{len(items)} of {total}: ask for more with -q page=2 -q limit={PAGE}", file=sys.stderr)
    return GREEN


def write(forge: Forge, args) -> int:
    do = args.command
    if do == "open":
        head = args.head or git("branch", "--show-current")
        base = args.base or forge.get("REPO")["default_branch"]
        if not head or head == base:
            raise Refused(f"From which branch? The current one is {head or 'none'} and the target is {base}. Add --head.")
        body = {"title": args.title, "head": head, "base": base, "body": from_file(args.file) if args.file else ""}
        if args.draft and not DRAFT.match(args.title):
            body["title"] = f"WIP: {args.title}"
        pull = send(forge, "POST", "REPO/pulls", body)
        print(f"{pull['number']}  {'draft' if pull.get('draft') else 'open'}  head {pull['head']['sha']}  {pull['html_url']}")
    elif do in ("draft", "ready"):
        print(retitle(forge, args.index, do == "draft"))
    elif do == "review":
        print(review(forge, args))
    elif do == "comment":
        print(comment(forge, args))
    elif do == "merge":
        print(merge(forge, args))
    elif do == "wiki":
        print(wiki(forge, args))
    elif do == "release":
        print(release(forge, args))
    elif do == "status":
        made = send(forge, "POST", f"REPO/statuses/{full_sha(args.sha)}", {"state": args.state, "context": args.context, "description": args.text, "target_url": args.link})
        print(f"{made['context']}: {made['status']}")
    elif do == "dispatch":
        ref = args.ref or forge.get("REPO")["default_branch"]
        made = send(forge, "POST", f"REPO/actions/workflows/{urllib.parse.quote(args.workflow)}/dispatches", {"ref": ref, "inputs": pairs(args.input), "return_run_info": True})
        print(f"run {made['run_number']} (id {made['id']}): {', '.join(made.get('jobs') or [])}" if made
              else f"started {args.workflow} on {ref}. This server doesn't say as which run: `read runs` lists it.")
    elif do in ("rerun", "cancel"):
        run = find_run(forge, args.run)
        if do == "cancel" and run["status"] in FINAL:
            raise Refused(f"Run {run['index_in_repo']} is over: {run['status']}. The server would have said yes to it all the same.")
        path = f"REPO/actions/runs/{run['id']}/{do}"
        if do == "rerun" and args.job:
            job = next((job for job in jobs_of(forge, run) if args.job in (job["name"], f"id:{job['id']}")), None)
            if not job:
                raise Refused(f"Run {run['index_in_repo']} has no job {args.job}.")
            path = f"REPO/actions/jobs/{job['id']}/rerun"
        send(forge, "POST", path)
        print(f"run {run['index_in_repo']}: {do} asked for. `read wait {run['index_in_repo']}` tells how it ends.")
    elif do == "send":
        body = from_file(args.file, as_json=True) if args.file else pairs(args.field) or None
        answer = send(forge, args.method.upper(), args.path, body, pairs(args.query))
        print(json.dumps(slim(answer), ensure_ascii=False, indent=1) if answer is not None else "done")
    return GREEN


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse ends with 2, which means here that the time was up
        self.print_usage(sys.stderr)
        raise Refused(message)


def parser() -> argparse.ArgumentParser:
    top = Parser(prog="forge.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    where = argparse.ArgumentParser(add_help=False)
    where.add_argument("--repo", help="OWNER/NAME, else the one of this clone")
    groups = top.add_subparsers(dest="group", required=True, parser_class=Parser)

    looks = groups.add_parser("read", help="changes nothing").add_subparsers(dest="command", required=True, parser_class=Parser)
    writes = groups.add_parser("write", help="changes something on the server").add_subparsers(dest="command", required=True, parser_class=Parser)

    def add(group, name, says, /, *positional, **options):
        made = group.add_parser(name, help=says, description=says, parents=[where])
        for word in positional:
            made.add_argument(word, **({"type": int} if word == "index" else {}))
        for option, settings in options.items():
            made.add_argument("--" + option.replace("_", "-"), **settings)
        return made

    yes = {"action": "store_true"}
    most = {"type": int, "default": 20, "metavar": "N"}
    state = {"choices": ["open", "closed", "all"], "default": "open"}
    add(looks, "whoami", "who is signed in, where, and what they may do here")
    add(looks, "prs", "pull requests, the latest first", state=state, most=most)
    add(looks, "pr", "one pull request: checks, files, reviews, comments; or its diff", "index", diff=yes, out={"metavar": "FILE"})
    add(looks, "issues", "issues", state=state, most=most, words={"help": "words to look for"})
    add(looks, "issue", "one issue with its comments", "index")
    add(looks, "runs", "runs of workflows, the latest first", sha={}, branch={}, pr={"type": int, "metavar": "N"}, status={"choices": ["waiting", "running", "blocked", *sorted(FINAL)]},
        workflow={"metavar": "FILE.yml"}, most=most)
    add(looks, "run", "one run and its jobs", "run")
    add(looks, "log", "what went wrong in a run: the lines that speak of trouble, and the end", "run", job={"metavar": "NAME"}, tail={"type": int, "default": 25, "metavar": "N"},
        whole=yes, find={"metavar": "REGEX", "help": "only the lines that fit"}, out={"metavar": "FILE", "help": "the whole log into a file"})
    waits = add(looks, "wait", "until the runs of a commit are over; 0 green, 1 red with the log, 2 time up, 3 no run came or all were skipped", sha={"help": "else HEAD"},
                timeout={"type": float, "default": 1800, "metavar": "S"}, appear={"type": float, "default": 60, "metavar": "S"}, every={"type": float, "default": 5, "metavar": "S"})
    waits.add_argument("run", nargs="?")
    add(looks, "wiki", "the pages of the wiki, or the text of one").add_argument("title", nargs="?")
    add(looks, "find", "routes of this server that have all the words").add_argument("words", nargs="+")
    add(looks, "show", "what one route takes and answers", "method", "path")
    gets = add(looks, "get", "any GET", "path", pick={"metavar": "FIELD,FIELD", "help": "only these, one line for each item"}, out={"metavar": "FILE", "help": "as it came"})
    gets.add_argument("-q", "--query", action="append", metavar="NAME=VALUE")

    body = {"metavar": "FILE", "help": "the text as UTF-8, - for the pipe"}
    add(writes, "open", "a pull request", title={"required": True}, file=body, head={}, base={}, draft=yes)
    add(writes, "draft", "makes a pull request a draft", "index")
    add(writes, "ready", "takes the draft away", "index")
    add(writes, "review", "a review", "index", event={"choices": sorted(EVENTS), "required": True}, file=body, head={"help": "the commit you read, else the newest"},
        lines={"metavar": "FILE.json", "help": '[{"path": "a.cs", "line": 12, "body": "..."}], "old_line" for a line that is gone'})
    add(writes, "comment", "a comment on an issue or a pull request", "index", file={**body, "required": True},
        sticky={"metavar": "NAME", "help": "renews your comment of that name instead of adding one"})
    add(writes, "merge", "merges when the head is the one you looked at and the checks are green", "index", head={"required": True, "metavar": "SHA"},
        how={"choices": STYLES, "default": "squash"}, unchecked=yes, delete_branch=yes)
    add(writes, "status", "a commit status", "sha", state={"choices": STATES, "required": True}, context={"required": True}, text={"default": ""}, link={"default": ""})
    add(writes, "wiki", "a page of the wiki, new or renewed", "title", file={**body, "required": True}, message={"help": "what changed"})
    releases = add(writes, "release", "a release, with its tag when that isn't there yet", "tag", title={}, file=body, target={"metavar": "BRANCH", "help": "where a new tag goes"},
                   draft=yes, prerelease=yes)
    releases.add_argument("--asset", action="append", metavar="FILE")
    starts = add(writes, "dispatch", "starts a workflow that has workflow_dispatch", "workflow", ref={"help": "else the default branch"})
    starts.add_argument("-i", "--input", action="append", metavar="NAME=VALUE")
    add(writes, "rerun", "runs it again, or one job of it", "run", job={"metavar": "NAME"})
    add(writes, "cancel", "stops a run", "run")
    sends = add(writes, "send", "any other route; the body is checked against what the server knows", "method", "path", file={"metavar": "FILE.json"})
    sends.add_argument("-f", "--field", action="append", metavar="NAME=TEXT")
    sends.add_argument("-q", "--query", action="append", metavar="NAME=VALUE")
    return top


def main(words: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # a pipe on Windows would be cp1252, and one emoji in a log ends the program
            stream.reconfigure(encoding="utf-8", errors="replace")
    forge = None
    try:
        args = parser().parse_args(words)
        forge = place(args.repo)
        return read(forge, args) if args.group == "read" else write(forge, args)
    except Refused as error:
        text = str(error)
        if forge and forge.secret:  # Forgejo repeats a token that it doesn't know in its answer
            text = text.replace(forge.secret, "***")
        print(f"forge.py: {tidy(text)}", file=sys.stderr)
        return REFUSED
    except BrokenPipeError:
        return REFUSED
    except KeyboardInterrupt:
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
