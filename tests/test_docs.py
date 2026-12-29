"""What the skills say has to be there: every route in the list of the server, every command in forge.py, every file."""
import json
import re
import shlex
import unittest

from test_forge import FILE, forge

ROOT = FILE.parents[3]
ROUTE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+/?((?:REPO|repos|orgs?|users?|admin|packages|settings|version|notifications|actions|teams|topics|markdown|signing-key)\b[\w{}./:-]*)")
SHAPE = re.compile(r"\{[^}]*\}")


def pages():
    return [path for path in sorted((ROOT / "skills").rglob("*.md")) if path.name != "endpoints.md"] + [ROOT / "README.md"]


class Docs(unittest.TestCase):
    def test_routes(self):
        listed = (ROOT / "skills/forgejo/references/endpoints.md").read_text("utf-8")
        known = {f"{m} {SHAPE.sub('{}', p)}" for m, p in re.findall(r"`([A-Z]+) /([^`]+)`", listed)}
        self.assertGreater(len(known), 400)
        for page in pages():
            for method, path in ROUTE.findall(page.read_text("utf-8")):
                path = re.sub(r"^REPO", "repos/{}/{}", path.rstrip(".,:"))
                self.assertIn(f"{method} {SHAPE.sub('{}', path)}", known, page.name)

    def test_commands(self):
        found = 0
        for page in pages():
            for line in re.findall(r"^python \S*forge\.py (.+)$", page.read_text("utf-8"), re.M):
                words = shlex.split(re.split(r"\s{3,}", line)[0])
                forge.parser().parse_args(words)
                found += 1
        self.assertGreater(found, 10)

    def test_links_and_names(self):
        for page in pages():
            text = page.read_text("utf-8")
            for name in re.findall(r"`((?:references|scripts)/[\w./-]+)`", text):
                self.assertTrue((page.parent / name).exists() or (page.parents[1] / name).exists(), f"{page}: {name}")
        for skill in (ROOT / "skills").glob("*/SKILL.md"):
            head = skill.read_text("utf-8").split("---")[1]
            self.assertIn(f"name: {skill.parent.name}\n", head)
            self.assertLessEqual(len(re.search(r"description: (.*)", head)[1]), 1024)
        for name in ("plugin.json", "marketplace.json"):
            json.loads((ROOT / ".claude-plugin" / name).read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
