"""forge.py against a small server of its own, whose answers have the shape of Forgejo 17.0.5 (seen on 2026-12-29)."""
import base64
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

FILE = Path(__file__).resolve().parents[1] / "skills/forgejo/scripts/forge.py"
spec = importlib.util.spec_from_file_location("forge", FILE)
forge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(forge)

SHA = "b841b26f2d4aee1e84644d6aa93408869c66217b"
USER = {"login": "ann", "avatar_url": "x"}
LOG = "2026-12-29T18:49:16.3735982Z Error: expected 3 but was 4\n2026-12-29T18:49:16.3742170Z 🏁  Job failed\n"
DIFF = '''diff --git a/a.cs b/a.cs
--- a/a.cs
+++ b/a.cs
@@ -17,4 +17,4 @@ class A
 17
--- not a header but a line that is gone
+new 18
 19
 20
diff --git a/b/c.cs b/b/c.cs
--- a/b/c.cs
+++ b/b/c.cs
@@ -1 +1 @@
-x
+y
diff --git "a/\\303\\234.cs" "b/\\303\\234.cs"
new file mode 100644
--- /dev/null
+++ "b/\\303\\234.cs"
@@ -0,0 +1 @@
+x
'''
API = {
    "info": {"version": "17.0.5"},
    "paths": {
        "/repos/{owner}/{repo}/pulls": {"post": {"summary": "Create a pull request", "parameters": [{"in": "body", "name": "body", "schema": {"$ref": "#/definitions/Open"}}]}},
        "/repos/{owner}/{repo}/pulls/{index}": {"patch": {}},
        "/repos/{owner}/{repo}/pulls/{index}/merge": {"post": {}},
        "/repos/{owner}/{repo}/pulls/{index}/reviews": {"post": {}},
        "/repos/{owner}/{repo}/actions/runs/{run_id}/cancel": {"post": {}},
        "/repos/{owner}/{repo}/actions/workflows/{workflow_id}/dispatches": {"post": {}},
        "/repos/{owner}/{repo}/contents/{filepath}": {"post": {}},
    },
    "definitions": {"Open": {"properties": {"title": {"type": "string"}, "head": {"type": "string"}, "base": {"type": "string"}, "body": {"type": "string"}}}},
}


def run(number, status, workflow="ci.yml", event="push"):
    return {"id": number + 1, "index_in_repo": number, "status": status, "workflow_id": workflow, "trigger_event": event, "event": "", "commit_sha": SHA,
            "prettyref": "main", "duration": 2_000_000_000, "created": "2026-12-29T18:49:16Z", "title": "t"}


def pull(**more):
    side = {"label": "main", "sha": SHA}
    return {"number": 1, "title": "break it", "state": "open", "draft": False, "merged": False, "mergeable": True, "head": side, "base": side, "user": USER, "body": "", **more}


class Handler(BaseHTTPRequestHandler):
    def do(self):
        url = urlsplit(self.path)
        size = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(size)) if size else None
        query = dict(parse_qsl(url.query))
        path = url.path.replace("/api/v1/repos/ann/shop", "").replace("/api/v1", "")
        self.server.seen.append((self.command, path, query, body, self.headers.get("Authorization")))
        answer = self.server.answers.get(f"{self.command} {path}", (404, {"message": "The target couldn't be found."}))
        if callable(answer):
            answer = answer(query, body)
        status, value = answer if isinstance(answer, tuple) else (200, answer)
        self.send_response(status)
        if status == 302:
            self.send_header("Location", value)
            value = ""
        content = value.encode() if isinstance(value, str) else json.dumps(value).encode()
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = do

    def log_message(self, *_):
        pass


class WithServer(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.seen, self.server.answers = [], {"GET /swagger.v1.json": API}
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        env = {"FORGEJO_URL": self.url, "FORGEJO_TOKEN": "geheim", "LOCALAPPDATA": folder.name}
        self.enter(mock.patch.dict(os.environ, env))
        self.enter(mock.patch.object(forge, "git", lambda *words, given=None: ""))
        self.enter(mock.patch.object(forge.time, "sleep", lambda seconds: None))

    def enter(self, context):  # enterContext came with 3.11
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def call(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = forge.main([*words, "--repo", "ann/shop"])
        return code, out.getvalue(), err.getvalue()

    def file(self, name, content):
        path = self.folder / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return str(path)

    def sent(self, method="POST"):
        return [entry for entry in self.server.seen if entry[0] == method]


class Runs(WithServer):
    def test_the_number_of_the_page_becomes_the_id_of_the_api(self):
        self.server.answers |= {"GET /actions/runs": lambda query, _: {"total_count": 1, "workflow_runs": [run(5, "failure")]}, "GET /actions/runs/6/jobs": []}
        for word in ("5", "#5", f"{self.url}/ann/shop/actions/runs/5/jobs/0"):
            self.server.seen.clear()
            self.assertEqual(self.call("read", "run", word)[0], forge.GREEN)
            self.assertEqual(self.server.seen[0][2]["run_number"], "5")
            self.assertEqual(self.server.seen[1][1], "/actions/runs/6/jobs")

    def test_a_list_goes_out_with_page_and_stops_at_the_total(self):
        self.server.answers["GET /actions/runs"] = lambda query, _: {"total_count": 60, "workflow_runs": [run(n, "success") for n in range(50 if query["page"] == "1" else 10)]}
        code, out, _ = self.call("read", "runs", "--most", "100")
        self.assertEqual((code, len(out.splitlines())), (forge.GREEN, 60))
        self.assertEqual([entry[2]["page"] for entry in self.server.seen], ["1", "2"])

    def test_log_shows_the_trouble_without_the_time_stamps(self):
        jobs = [{"id": 10, "name": "build", "status": "success", "task_id": 1}, {"id": 11, "name": "test", "status": "failure", "task_id": 2}]
        self.server.answers |= {"GET /actions/runs": {"total_count": 1, "workflow_runs": [run(5, "failure")]}, "GET /actions/runs/6/jobs": jobs, "GET /actions/jobs/11": {}, "GET /actions/jobs/11/logs": LOG}
        code, out, _ = self.call("read", "log", "5")
        self.assertEqual(code, forge.GREEN)
        self.assertIn("1: Error: expected 3 but was 4", out)
        self.assertNotIn("2026-12-29T18", out)

    def test_log_takes_the_step_that_failed(self):
        steps = [{"number": 0, "name": "Set up job", "status": "success"}, {"number": 1, "name": "checkout", "status": "success"},
                 {"number": 2, "name": "dotnet test", "status": "failure"}, {"number": 3, "name": "Complete job", "status": "failure"}]
        self.server.answers |= {"GET /actions/runs": {"total_count": 1, "workflow_runs": [run(5, "failure")]}, "GET /actions/jobs/11": {"steps": steps},
                                "GET /actions/runs/6/jobs": [{"id": 11, "name": "test", "status": "failure", "task_id": 2}], "GET /actions/jobs/11/logs": LOG}
        self.assertIn("step 2, dotnet test", self.call("read", "log", "5")[1])
        self.assertEqual(self.server.seen[-1][2], {"step": "2"})

    def test_out_writes_no_file_that_is_there(self):
        jobs = [{"id": 11, "name": "test", "status": "failure", "task_id": 2}]
        self.server.answers |= {"GET /actions/runs": {"total_count": 1, "workflow_runs": [run(5, "failure")]}, "GET /actions/runs/6/jobs": jobs, "GET /actions/jobs/11/logs": LOG}
        there = self.file("there.txt", "mine")
        self.assertEqual(self.call("read", "log", "5", "--out", there)[0], forge.REFUSED)
        self.assertEqual(Path(there).read_text(), "mine")
        self.assertEqual(self.call("read", "log", "5", "--out", str(self.folder / "new.txt"))[0], forge.GREEN)

    def test_a_run_that_is_over_is_not_cancelled(self):
        self.server.answers |= {"GET /actions/runs": {"total_count": 1, "workflow_runs": [run(5, "failure")]}, "POST /actions/runs/6/cancel": (204, "")}
        self.assertEqual(self.call("write", "cancel", "5")[0], forge.REFUSED)
        self.assertEqual(self.sent(), [])

    def test_a_zero_beside_a_real_error_does_not_hide_the_line(self):
        real = ["[ERROR] Tests run: 5, Failures: 0, Errors: 1, Skipped: 0", "FATAL: connection reset (no errors logged by proxy)"]
        quiet = ["Passed! - Failed: 0, Passed: 12, Skipped: 0, Total: 12", "0 Error(s)"]
        shown = "\n".join(forge.gist([*real, *quiet, "1", "2"], 2))
        self.assertEqual([line in shown for line in real + quiet], [True, True, False, False])


class Wait(WithServer):
    def states(self, *rounds):
        """One list of runs for each time it is asked; the last one stays."""
        left = list(rounds)
        self.server.answers["GET /actions/runs"] = lambda query, _: {"total_count": 9, "workflow_runs": (left.pop(0) if len(left) > 1 else left[0]) if query["page"] == "1" else []}

    def test_green_after_running(self):
        self.states([run(1, "running")], [run(1, "success")])
        self.assertEqual(self.call("read", "wait", "--sha", SHA)[0], forge.GREEN)

    def test_a_second_workflow_that_starts_late_counts(self):
        self.states([run(1, "success")], [run(1, "success"), run(2, "failure", "lint.yml")])
        self.server.answers["GET /actions/runs/3/jobs"] = [{"id": 11, "name": "lint", "status": "failure", "task_id": 2}]
        self.server.answers |= {"GET /actions/jobs/11": {}, "GET /actions/jobs/11/logs": LOG}
        code, out, _ = self.call("read", "wait", "--sha", SHA)
        self.assertEqual(code, forge.RED)
        self.assertIn("expected 3 but was 4", out)

    def test_a_run_that_a_newer_one_replaced_does_not_count(self):
        self.states([run(2, "success"), run(1, "cancelled")])
        self.assertEqual(self.call("read", "wait", "--sha", SHA)[0], forge.GREEN)

    def test_a_run_that_needs_an_approval_is_not_waited_for(self):
        self.states([{**run(1, "blocked"), "need_approval": True}])
        code, out, _ = self.call("read", "wait", "--sha", SHA)
        self.assertEqual(code, forge.TIME_UP)
        self.assertIn("approves", out)

    def test_a_green_tag_does_not_hide_the_red_branch(self):
        self.states([{**run(2, "success"), "prettyref": "v1"}, run(1, "failure")])
        self.server.answers["GET /actions/runs/2/jobs"] = []
        code, out, _ = self.call("read", "wait", "--sha", SHA)
        self.assertEqual(code, forge.RED)
        self.assertIn("1  failure", out)

    def test_no_run(self):
        self.states([])
        self.assertEqual(self.call("read", "wait", "--sha", SHA, "--appear", "0")[0], forge.NO_RUN)

    def test_time_up_names_the_label_that_no_runner_has(self):
        self.states([run(1, "waiting")])
        self.server.answers["GET /actions/runs/2/jobs"] = [{"id": 3, "name": "wpf", "status": "waiting", "task_id": 0, "runs_on": ["windows"]}]
        code, out, _ = self.call("read", "wait", "--sha", SHA, "--timeout", "0")
        self.assertEqual(code, forge.TIME_UP)
        self.assertIn("no runner with the label windows", out)

    def test_a_short_hash_is_refused_because_the_server_would_find_nothing(self):
        self.assertEqual(self.call("read", "wait", "--sha", SHA[:8])[0], forge.REFUSED)


    def test_runs_that_were_all_skipped_prove_nothing(self):
        self.states([run(1, "skipped")])
        code, out, _ = self.call("read", "wait", "--sha", SHA)
        self.assertEqual(code, forge.NO_RUN, out)
        self.states([run(1, "skipped"), run(2, "success", "docs.yml")])
        self.assertEqual(self.call("read", "wait", "--sha", SHA)[0], forge.GREEN)


class Pulls(WithServer):
    def checks(self, *values):
        self.server.answers[f"GET /commits/{SHA}/status"] = lambda query, _: {"statuses": [{"status": value, "context": f"c{i}"} for i, value in enumerate(values)] if query["page"] == "1" else []}

    def test_merge_only_the_head_that_was_read_and_only_when_green(self):
        self.server.answers |= {"GET /pulls/1": pull(), "POST /pulls/1/merge": (200, "")}
        for head, values in (("1234567", ["success"]), (SHA, ["success", "failure"]), (SHA, ["pending"]), (SHA, [])):
            self.checks(*values)
            self.assertEqual(self.call("write", "merge", "1", "--head", head)[0], forge.REFUSED, (head, values))
        self.assertEqual(self.sent(), [])

    def test_merge_sends_the_whole_head(self):
        self.checks("success", "skipped")
        answers = [pull(), pull(merged=True, merge_commit_sha="c0ffee")]
        self.server.answers |= {"GET /pulls/1": lambda *_: answers.pop(0), "POST /pulls/1/merge": (200, "")}
        self.assertEqual(self.call("write", "merge", "1", "--head", SHA[:10])[0], forge.GREEN)
        self.assertEqual(self.sent()[0][3]["head_commit_id"], SHA)

    def test_checks_without_a_success_are_not_green(self):
        self.server.answers |= {"GET /pulls/1": pull(), "POST /pulls/1/merge": (200, "")}
        self.checks("warning", "skipped")
        code, _, err = self.call("write", "merge", "1", "--head", SHA)
        self.assertEqual((code, self.sent()), (forge.REFUSED, []))
        self.assertIn("without a success", err)

    def test_a_merge_of_another_head_is_not_taken_for_ones_own(self):
        other = {"label": "main", "sha": "a" * 40}
        self.server.answers["GET /pulls/1"] = pull(merged=True, head=other)
        code, _, err = self.call("write", "merge", "1", "--head", SHA)
        self.assertEqual(code, forge.REFUSED)
        self.assertIn(other["sha"], err)
        self.checks("success")
        pulls = [pull(), pull(merged=True, head=other)]
        self.server.answers |= {"GET /pulls/1": lambda *_: pulls.pop(0), "POST /pulls/1/merge": (409, {"message": "head out of date"})}
        code, _, err = self.call("write", "merge", "1", "--head", SHA)
        self.assertEqual(code, forge.REFUSED)
        self.assertIn("head out of date", err)

    def test_a_server_that_names_no_run_has_started_the_workflow_all_the_same(self):
        self.server.answers |= {"GET ": {"default_branch": "main"}, "POST /actions/workflows/ci.yml/dispatches": (204, "")}
        code, out, err = self.call("write", "dispatch", "ci.yml")
        self.assertEqual(code, forge.GREEN, err)
        self.assertIn("ci.yml", out)

    def test_a_merge_waits_while_the_server_looks_for_conflicts(self):
        self.checks("success")
        pulls, merges = [pull(), pull(merged=True, merge_commit_sha="c0ffee")], [(405, {"message": "Please try again later"}), (200, "")]
        self.server.answers |= {"GET /pulls/1": lambda *_: pulls.pop(0), "POST /pulls/1/merge": lambda *_: merges.pop(0)}
        self.assertEqual(self.call("write", "merge", "1", "--head", SHA)[0], forge.GREEN)
        self.assertEqual(len(self.sent()), 2)

    def test_a_branch_that_cannot_be_deleted_does_not_hide_the_merge(self):
        self.checks("success")
        pulls = [pull(), pull(merged=True)]
        self.server.answers |= {"GET /pulls/1": lambda *_: pulls.pop(0), "POST /pulls/1/merge": (403, {"message": "no"})}
        code, out, _ = self.call("write", "merge", "1", "--head", SHA, "--delete-branch")
        self.assertEqual(code, forge.GREEN)
        self.assertIn("is merged, and then", out)

    def test_a_review_that_stays_pending_is_no_success(self):
        self.server.answers |= {"GET /pulls/1": pull(), "POST /pulls/1/reviews": {"id": 2, "state": "PENDING"}}
        code, _, err = self.call("write", "review", "1", "--event", "approve")
        self.assertEqual(code, forge.REFUSED)
        self.assertIn("PENDING", err)
        self.assertEqual(self.sent()[0][3]["event"], "APPROVED")

    def test_comments_on_lines(self):
        self.server.answers |= {"GET /pulls/1": pull(), "GET /pulls/1.diff": DIFF, "POST /pulls/1/reviews": {"id": 2, "state": "COMMENT"}}
        good = self.file("good.json", '[{"path": "a.cs", "line": 18, "body": "b"}, {"path": "a.cs", "old_line": 18, "body": "b"}, {"path": "b\\\\c.cs", "line": 1, "body": "b"}, {"path": "Ü.cs", "line": 1, "body": "b"}]')
        self.assertEqual(self.call("write", "review", "1", "--event", "comment", "--lines", good)[0], forge.GREEN)
        self.assertEqual([{k: v for k, v in note.items() if k != "body"} for note in self.sent()[0][3]["comments"]],
                         [{"path": "a.cs", "new_position": 18}, {"path": "a.cs", "old_position": 18}, {"path": "b/c.cs", "new_position": 1}, {"path": "Ü.cs", "new_position": 1}])
        for bad in ('[{"path": "a.cs", "line": 3, "body": "b"}]', '[{"path": "no.cs", "line": 1, "body": "b"}]', '[{"path": "a.cs", "line": 18}]', "{}"):
            self.server.seen.clear()
            self.assertEqual(self.call("write", "review", "1", "--event", "comment", "--lines", self.file("bad.json", bad))[0], forge.REFUSED, bad)
            self.assertEqual(self.sent(), [])

    def test_draft_is_a_word_in_the_title(self):
        self.server.answers |= {"GET /pulls/1": pull(), "PATCH /pulls/1": lambda _, body: pull(title=body["title"], draft=True)}
        self.assertEqual(self.call("write", "draft", "1")[0], forge.GREEN)
        self.assertEqual(self.sent("PATCH")[0][3], {"title": "WIP: break it"})

    def test_two_marks_of_a_draft_go_at_once(self):
        self.assertEqual(forge.DRAFT.sub("", "WIP: [wip] break it"), "break it")
        self.assertEqual(forge.DRAFT.sub("", "WIPs are fine"), "WIPs are fine")

    def test_a_form_feed_is_no_new_line(self):
        diff = "diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -1,2 +1,2 @@\n one\x0ctwo\u2028three\n-x\n+y\n"
        self.assertEqual({side: list(lines) for side, lines in forge.diff_lines(diff)["a"].items()}, {"new": [1, 2], "old": [1, 2]})

    def test_text_from_powershell(self):
        for content in ("Ümläut\r\nzwei".encode("utf-8-sig"), "Ümläut\r\nzwei".encode("utf-16")):
            self.assertEqual(forge.from_file(self.file("body.md", content)), "Ümläut\nzwei")


class Sending(WithServer):
    def test_a_field_that_the_server_would_ignore_is_not_sent(self):
        code, _, err = self.call("write", "send", "POST", "REPO/pulls", "-f", "title=x", "-f", "draft=true")
        self.assertEqual(code, forge.REFUSED)
        self.assertIn("ignore draft", err)
        self.assertEqual(self.sent(), [])

    def test_a_path_that_git_bash_bent(self):
        self.assertIn("Windows path", self.call("write", "send", "POST", "C:/Program Files/Git/repos/x")[2])

    def test_files_in_folders_fit_their_route(self):
        self.assertIsNotNone(forge.route_of(API, "POST", "repos/ann/shop/contents/src/a.cs"))
        self.assertIsNone(forge.route_of(API, "POST", "repos/ann/shop/pulls/1/nonsense"))

    def test_a_write_goes_out_once(self):
        self.server.answers |= {"GET /actions/runs": {"total_count": 1, "workflow_runs": [run(5, "running")]}, "POST /actions/runs/6/cancel": (503, "busy")}
        self.assertEqual(self.call("write", "cancel", "5")[0], forge.REFUSED)
        self.assertEqual(len(self.sent()), 1)


class Wiki(WithServer):
    def test_new_renewed_or_left_alone(self):
        old = {"title": "Ä b", "html_url": "u", "content_base64": base64.b64encode("alt".encode()).decode()}
        api = {**API, "paths": {**API["paths"], "/repos/{owner}/{repo}/wiki/new": {"post": {}}, "/repos/{owner}/{repo}/wiki/page/{pageName}": {"patch": {}}}}
        self.server.answers |= {"GET /swagger.v1.json": api, "POST /wiki/new": old, "GET /wiki/page/%C3%84-b": old, "PATCH /wiki/page/%C3%84-b": old}
        words = "write", "wiki", "Ä b", "--file"
        self.assertIn("new page", self.call(*words, self.file("a.md", "alt"))[1])
        self.server.answers["GET /wiki/pages"] = lambda query, _: [{"title": "Ä b", "sub_url": "%C3%84-b"}] if query["page"] == "1" else []
        self.assertIn("nothing new", self.call(*words, self.file("a.md", "alt"))[1])
        self.assertIn("renewed", self.call(*words, self.file("b.md", "neu"))[1])
        self.assertEqual(base64.b64decode(self.sent("PATCH")[0][3]["content_base64"]), b"neu")


class SigningIn(WithServer):
    def test_the_token_is_never_shown(self):
        self.server.answers["GET /version"] = (401, {"message": "access token does not exist [sha: geheim]"})
        code, out, err = self.call("read", "whoami")
        self.assertEqual(code, forge.REFUSED)
        self.assertNotIn("geheim", out + err)

    def test_a_redirect_does_not_carry_it_away(self):
        other = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        other.seen, other.answers = [], {}
        threading.Thread(target=other.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        self.server.answers["GET /version"] = (302, f"http://127.0.0.1:{other.server_port}/x")
        self.assertEqual(self.call("read", "whoami")[0], forge.REFUSED)
        self.assertEqual(other.seen, [])

    def test_a_write_to_a_repository_that_moved_is_no_success(self):
        self.server.answers |= {"POST /pulls/1/reviews": (302, "/api/v1/repos/ann/new"), "GET /pulls/1": pull(), "GET /repos/ann/new": {}}
        code, _, err = self.call("write", "review", "1", "--event", "approve")
        self.assertEqual(code, forge.REFUSED)
        self.assertIn("Nothing was written", err)

    def test_reading_makes_no_credential(self):
        self.assertEqual(self.call("read", "get", "REPO/actions/runners/registration-token")[0], forge.REFUSED)
        self.assertEqual(self.server.seen, [])

    def test_no_option_and_no_path_leads_to_another_server(self):
        self.assertEqual(self.call("read", "get", "http://elsewhere.example/x")[0], forge.REFUSED)
        self.assertTrue(all(path.startswith("/") for _, path, *_ in self.server.seen))
        self.assertEqual(self.call("read", "whoami", "--url", "http://elsewhere.example")[0], forge.REFUSED)

    def test_a_certificate_file_that_is_missing_is_no_red_ci(self):
        with mock.patch.dict(os.environ, {"FORGEJO_CA_FILE": str(self.folder / "missing.pem")}):
            self.assertEqual(self.call("read", "whoami")[0], forge.REFUSED)

    def test_a_proxy_that_hangs_up_is_no_red_ci(self):
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=forge.http.client.BadStatusLine("x")):
            self.assertEqual(self.call("read", "whoami")[0], forge.REFUSED)

    def test_what_runs_on_this_computer_is_not_asked_through_a_proxy(self):
        self.server.answers |= {"GET /version": {"version": "17.0.5"}, "GET /user": USER, "GET ": {"default_branch": "main"}}
        with mock.patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "http_proxy": "http://127.0.0.1:1", "NO_PROXY": "", "no_proxy": ""}):
            self.assertEqual(self.call("read", "whoami")[0], forge.GREEN)

    def test_the_token_stays_with_its_address(self):
        with mock.patch.object(forge, "git_credential", lambda base, path: ("", "")):
            self.assertIsNone(forge.Forge("https://other.example", None).signed())
            self.assertEqual(forge.Forge(self.url, None).signed(), "token geheim")


class Small(unittest.TestCase):
    def test_remotes(self):
        for remote, home, expected in (
            ("https://git.example/ann/shop.git", "", ("https://git.example", "ann/shop")),
            ("https://ann:pw@git.example:8443/ann/shop", "", ("https://git.example:8443", "ann/shop")),
            ("https://git.example/forge/ann/shop.git", "", ("https://git.example/forge", "ann/shop")),
            ("git@git.example:ann/shop.git", "", ("https://git.example", "ann/shop")),
            ("ssh://git@git.example:2222/ann/shop.git", "", ("https://git.example", "ann/shop")),
            ("ssh://git@git.example:2222/ann/shop.git", "http://git.example:3000", ("http://git.example:3000", "ann/shop")),
        ):
            self.assertEqual(forge.remote_parts(remote, home), expected, remote)
        with self.assertRaises(forge.Refused) as refused:
            forge.remote_parts("https://ann:pw@git.example/shop")
        self.assertNotIn("pw", str(refused.exception))

    def test_what_speaks_of_trouble(self):
        lines = ["    0 Error(s)", "Passed!  - Failed:     0, Passed:    12", "    0 Fehler", "a.cs(3,1): error CS1002: ; expected", "Fehler beim Buildvorgang", *["ok"] * 30]
        self.assertEqual([line.split(":")[0] for line in forge.gist(lines, 1)], ["4", "5", "35"])

    def test_nothing_in_a_comment_steers_the_terminal(self):
        self.assertEqual(forge.tidy("a\x1b[2Jb\x07\x9b1mc\r\nd"), "ab1mc d")

    def test_an_emoji_in_a_pipe_of_windows(self):
        code = f"import sys; sys.path.insert(0, {str(FILE.parent)!r}); import forge; forge.main(['nonsense']); print('🏁')"
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, env={**os.environ, "PYTHONIOENCODING": "cp1252"})
        self.assertEqual((done.returncode, done.stdout.decode().strip()), (0, "🏁"), done.stderr)

    def test_a_wrong_word_ends_with_4_and_not_with_time_up(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(forge.main(["read", "nonsense"]), forge.REFUSED)


if __name__ == "__main__":
    unittest.main()
