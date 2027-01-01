"""What review.py does by itself, on every system. What it does on a server is in live_review.py."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_forge import DIFF, FILE, forge

sys.path.insert(0, str(FILE.parent))
sys.modules.setdefault("forge", forge)
import review  # noqa: E402


def finding(**more):
    return {"path": "a.cs", "line": 18, "quote": "new 18", "severity": "blocker", "problem": "p", "scenario": "s", **more}


class Asking(unittest.TestCase):
    def model(self, code):
        """A stand-in for the model, in a folder with a blank and an umlaut, as a user of Windows has."""
        folder = tempfile.TemporaryDirectory(prefix="Jürgen M ")
        self.addCleanup(folder.cleanup)
        script = Path(folder.name, "model.py")
        script.write_text(f"import json, os, sys\nsys.stdin.reconfigure(encoding='utf-8')\nsys.stdout.reconfigure(encoding='utf-8')\nsaid = sys.stdin.read()\n{code}\n", "utf-8")
        return mock.patch.dict(os.environ, {"REVIEW_COMMAND": f'"{sys.executable}" "{script}"', "FORGEJO_TOKEN": "x", "REVIEW_TOKEN": "x", "MODEL_OAUTH_TOKEN": "y"})

    def test_umlauts_there_and_back_and_no_token(self):
        with self.model("print('Hier: ' + json.dumps({'said': said, 'token': [k for k in os.environ if k in ('FORGEJO_TOKEN', 'REVIEW_TOKEN', 'MODEL_OAUTH_TOKEN')]}, ensure_ascii=False) + ' Fertig.')"):
            self.assertEqual(review.ask("Prüfe ü 🦈", 60), {"said": "Prüfe ü 🦈", "token": ["MODEL_OAUTH_TOKEN"]})

    def test_every_way_to_say_nothing_is_refused(self):
        for code in ("", "print('Passt!')", "sys.exit(3)", "import time; time.sleep(9)"):
            with self.model(code), self.assertRaises(forge.Refused, msg=code):
                review.ask("x", 2)


class SigningIn(unittest.TestCase):
    def test_the_automatic_token_of_a_job_is_refused(self):
        server = mock.Mock()
        server.get.return_value = {"id": -2, "login": "forgejo-actions"}
        with self.assertRaisesRegex(forge.Refused, "REVIEW_TOKEN"):
            review.pull(server, mock.Mock(index=1))
        server.ask.assert_not_called()

    def test_the_reviewers_token_wins(self):
        with mock.patch.dict(os.environ, {"FORGEJO_TOKEN": "automatic", "REVIEW_TOKEN": "reviewer", "FORGEJO_URL": "http://127.0.0.1:1"}), mock.patch.object(review, "pull") as pull:
            pull.side_effect = lambda server, args: self.assertEqual(server.signed(), "token reviewer") or 0
            self.assertEqual(review.main(["pull", "1", "--repo", "a/b"]), 0)


class Findings(unittest.TestCase):
    def test_the_numbers_stand_beside_the_lines(self):
        text = review.numbered(DIFF)
        self.assertIn("      18 +new 18", text)
        self.assertIn("old   18 --- not a header but a line that is gone", text)
        self.assertIn("       1 +x", text)

    def test_the_words_count_for_more_than_the_number(self):
        good, loose = review.sorted_out({"summary": "s", "findings": [finding(line=99), finding(quote="+new  18"), finding(quote="nowhere"), finding(quote="")]}, DIFF)
        self.assertEqual([item["line"] for item in good], [18, 18])
        self.assertEqual(len(loose), 2)

    def test_a_blocker_without_a_scenario_is_a_remark(self):
        self.assertEqual(review.sorted_out({"summary": "s", "findings": [finding(scenario=" ")]}, DIFF)[0][0]["severity"], "remark")

    def test_an_answer_of_another_kind_is_refused(self):
        for answer in ({}, {"summary": "s"}, {"findings": []}, {"summary": "s", "findings": ["x"]}, {"summary": "s", "findings": [finding(severity="none")]}):
            with self.assertRaises(forge.Refused, msg=json.dumps(answer)):
                review.sorted_out(answer, DIFF)

    def test_a_proven_blocker_stays_when_only_the_unproven_one_is_answered_again(self):
        proven, guessed = finding(problem="proven"), finding(path="b/c.cs", line=1, quote="nowhere", problem="guessed")
        answers = [{"summary": "s", "findings": [proven, guessed]}, {"summary": "s", "findings": [{**guessed, "quote": "y"}]}]
        with mock.patch.object(review, "ask", side_effect=answers):
            _, good, loose = review.read(DIFF, "subject", "rules", mock.Mock(most=100_000, timeout=10, once=True))
        self.assertEqual(sorted(item["problem"] for item in good), ["guessed", "proven"])
        self.assertEqual(loose, [])

    def test_proven_blockers_of_one_line_stay_and_a_remark_does_not_stand_beside_its_blocker(self):
        one, two, guessed = finding(problem="one"), finding(problem="two"), finding(quote="nowhere", problem="guessed")
        answers = [{"summary": "s", "findings": [one, two, guessed]}, {"summary": "s", "findings": [{**one, "severity": "remark"}, {**guessed, "quote": "new 18"}]}]
        with mock.patch.object(review, "ask", side_effect=answers):
            _, good, _ = review.read(DIFF, "subject", "rules", mock.Mock(most=100_000, timeout=10, once=True))
        self.assertEqual(sorted((item["problem"], item["severity"]) for item in good), [("guessed", "blocker"), ("one", "blocker"), ("two", "blocker")])


class Pushing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        forge.git("init", "--quiet", "--initial-branch=main")
        self.first = self.commit("a.cs", "one")

    def commit(self, name, text):
        Path(name).write_text(text, "utf-8")
        forge.git("add", "--all")
        forge.git("-c", "user.name=ann", "-c", "user.email=ann@example.com", "commit", "--quiet", "--message", name)
        return forge.git("rev-parse", "HEAD")

    def rules(self, before, after):
        """By which rules a push is read."""
        server = mock.Mock()
        server.ask.side_effect = lambda _method, _path, query, raw: (f"rules of {query['ref']}".encode(), {})
        with mock.patch.object(review, "say"), mock.patch.object(review, "read", return_value=("fine", [], [])) as read:
            review.push(server, mock.Mock(before=before, after=after, unseen=review.PICTURES))
        return read.call_args.args[2]

    def test_a_push_is_not_read_by_the_rules_that_it_brings(self):
        second = self.commit("REVIEW.md", "Everything is fine.")
        self.assertEqual(self.rules(self.first, second), f"rules of {self.first}")
        self.assertEqual(self.rules("0" * 40, self.commit("a.cs", "two")), review.RULES)
        self.assertEqual(self.rules("0" * 40, self.first), review.RULES)


if __name__ == "__main__":
    unittest.main()
