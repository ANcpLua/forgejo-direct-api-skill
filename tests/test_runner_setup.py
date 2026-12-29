"""setup-windows-runner.ps1 in the PowerShells that are here: 5.1 and 7 on Windows, 7 elsewhere if it is installed."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/forgejo-runner/scripts/setup-windows-runner.ps1"
SHELLS = [name for name in ("powershell", "pwsh") if shutil.which(name)]


class Forgejo(BaseHTTPRequestHandler):
    def do_GET(self):
        self.answer(200, {"version": "17.0.5+gitea-1.22.0"})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.registered.append((self.path, self.headers["Authorization"]))
        self.answer(201, {"id": 7, "uuid": "0a1b", "token": "runner-secret"})

    def answer(self, status, value):
        content = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass


@unittest.skipUnless(SHELLS, "no PowerShell here")
class Setup(unittest.TestCase):
    def test_a_first_run_and_a_second(self):
        for shell in SHELLS:
            with self.subTest(shell), tempfile.TemporaryDirectory(prefix="Jürgen ") as folder:
                server = ThreadingHTTPServer(("127.0.0.1", 0), Forgejo)
                server.registered = []
                threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
                self.addCleanup(server.server_close)
                self.addCleanup(server.shutdown)
                home, binary = Path(folder), Path(folder, "given.exe")
                binary.write_bytes(b"MZ")
                env = {**os.environ, "LOCALAPPDATA": str(home / "Local"), "APPDATA": str(home / "Roaming"), "FORGEJO_TOKEN": "geheim",
                       "FORGEJO_URL": f"http://127.0.0.1:{server.server_port}", "NO_PROXY": "127.0.0.1"}

                def run(*more):
                    words = [shell, "-NoProfile", *(["-ExecutionPolicy", "Bypass"] if os.name == "nt" else []), "-File", str(SCRIPT), "-Owner", "ann", "-Repo", "shop", *more]
                    done = subprocess.run(words, capture_output=True, env=env, timeout=120)
                    text = (done.stdout + done.stderr).decode("utf-8", "replace")
                    self.assertEqual(done.returncode, 0, text)
                    self.assertNotIn("geheim", text)
                    self.assertNotIn("runner-secret", text)

                run("-BinaryPath", str(binary))
                config = home / "Local/forgejo-runner/config.yaml"
                written = config.read_text("utf-8")
                self.assertIn('uuid: "0a1b"', written)
                self.assertIn('- "windows:host"', written)
                self.assertEqual(server.registered, [("/api/v1/repos/ann/shop/actions/runners", "token geheim")])

                run("-InstallStartupLauncher")
                self.assertEqual(len(server.registered), 1, "the second run registered one more runner")
                self.assertEqual(config.read_text("utf-8"), written)
                if os.name == "nt":
                    launcher = home / "Roaming/Microsoft/Windows/Start Menu/Programs/Startup/forgejo-runner.cmd"
                    self.assertIn(rb'"%LOCALAPPDATA%\forgejo-runner\forgejo-runner.exe" daemon', launcher.read_bytes())
                    rights = subprocess.run(["icacls", str(config)], capture_output=True).stdout
                    self.assertNotIn(b"BUILTIN\\Users", rights)


if __name__ == "__main__":
    unittest.main()
