"""Tests of tools/html-overlay/herdr-html against a stand-in for herdr-app: python3 tests/herdr_html_test.py"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools" / "html-overlay" / "herdr-html"

# Keeps {tab: {"id", "spec"}} in a file and answers like the app.
APP = '''#!{python}
import json, pathlib, sys
store = pathlib.Path({store!r})
overlays = json.loads(store.read_text())
command, args = sys.argv[1], sys.argv[2:]
if command == "ls":
    tabs = [{{"id": t, "overlay": overlays.get(t, {{}}).get("id"), "terminals": [{{"terminal": s, "sub_agents": k}}]}}
            for t, s, k in (("tb1", "t1", ["t7"]), ("tb2", "t2", []), ("far/tb1", "far/t5", []))]
    print(json.dumps({{"spaces": [{{"id": "sp1", "tabs": tabs}}]}}))
elif command == "status":
    print(json.dumps({{"tab": "tb1"}}))
elif args[0] == "overlay.open" and store.with_name("old-app").exists():
    print(json.dumps({{"error": 'unknown command "overlay.open": see `herdr-app commands`'}}))
    sys.exit(1)
elif args[0] == "overlay.open":
    spec = json.loads(args[1])
    if spec["tab"] in overlays:
        print(json.dumps({{"error": "this tab has an overlay already"}}))
        sys.exit(1)
    overlays[spec["tab"]] = {{"id": "o-" + spec["tab"], "spec": spec}}
    store.write_text(json.dumps(overlays))
    print(json.dumps({{"overlay": "o-" + spec["tab"]}}))
elif args[0] == "overlay.close":
    store.write_text(json.dumps({{t: o for t, o in overlays.items() if o["id"] != json.loads(args[1])["id"]}}))
    print(json.dumps({{"ok": True}}))
'''

# herdr-core for two machines that share this disk: it runs what it is told to run on "far", unless that is
# away, and keeps the labels of one terminal.
HC = '''#!{python}
import json, pathlib, subprocess, sys
folder = pathlib.Path({folder!r})
labels = folder / "labels.json"
command, args = sys.argv[1], sys.argv[2:]
have = json.loads(labels.read_text()) if labels.exists() else {{}}
if command == "get":
    print(json.dumps({{"labels": have}}))
elif command == "label":
    for pair in args[1:]:
        key, _, value = pair.partition("=")
        have.pop(key, None)
        if value:
            have[key] = value
    labels.write_text(json.dumps(have))
elif (folder / "away").exists():
    sys.exit("far is away")
else:
    stdin = None if "-i" in args else subprocess.DEVNULL
    sys.exit(subprocess.run(args[args.index("--") + 1:], stdin=stdin).returncode)
'''


class HerdrHtml(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.store = self.dir / "overlays.json"
        self.store.write_text("{}")
        for name, text in (("herdr-app", APP), ("hc", HC)):
            (self.dir / name).write_text(text.format(python=sys.executable, store=str(self.store), folder=str(self.dir)))
            (self.dir / name).chmod(0o755)
        self.env = {**os.environ, "HERDR_APP_BIN": str(self.dir / "herdr-app"), "HERDR_APP_HOME": str(self.dir),
                    "HC_TERMINAL_ID": "t1", "TMPDIR": str(self.dir), "PATH": f"{self.dir}:{os.environ['PATH']}"}
        # the machine of an agent that Herdr is only connected to
        (self.dir / "far").mkdir()
        self.far = {**self.env, "HERDR_APP_BIN": "no-herdr-app-here", "HC_TERMINAL_ID": "t5", "TMPDIR": str(self.dir / "far")}
        self.page = self.dir / "page.html"
        self.page.write_text("<!doctype html><html><head><title>x</title></head><body>hello</body></html>")

    def tearDown(self):
        # the server of a page ends when its overlay is gone
        self.store.write_text("{}")
        (self.dir / "away").unlink(missing_ok=True)
        for pid in self.dir.glob("herdr-html-*/*/pid"):
            for _ in range(100):
                try:
                    os.kill(int(pid.read_text()), 0)
                except OSError:
                    break
                time.sleep(0.05)

    def run_tool(self, *args, env=None):
        return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env or self.env, timeout=30)

    def ask(self):
        """An agent on the other machine opens a page; return its id and the folder on its label."""
        res = self.run_tool("open", "--html", str(self.page), "--js", env=self.far)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)["id"], self.label()

    def label(self):
        labels = self.dir / "labels.json"
        return json.loads(labels.read_text()).get("tasks.page") if labels.exists() else None

    def far_state(self, page_id):
        return json.loads(self.run_tool("state", page_id, env=self.far).stdout)

    def open(self, *args):
        res = self.run_tool("open", "--html", str(self.page), *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)["id"]

    def overlay(self, tab="tb1"):
        return json.loads(self.store.read_text()).get(tab, {}).get("spec")

    def request(self, path="", body=None, origin=True, tab="tb1"):
        url = self.overlay(tab)["props"]["url"]
        request = urllib.request.Request(url + path, data=body)
        if origin:
            request.add_header("Origin", url.rsplit("/", 2)[0])
        try:
            with urllib.request.urlopen(request, timeout=5) as reply:
                return reply.status, reply.read().decode(), reply.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode(), e.headers

    def outcome(self, page_id):
        return json.loads(self.run_tool("wait", page_id).stdout)

    def test_answer(self):
        page = self.open("--js", "--size-percent", "80")
        spec = self.overlay()
        self.assertEqual((spec["mod"], spec["width"], spec["height"], spec["closeKeys"]), ("web-page", 0.8, 0.8, False))
        status, html, headers = self.request()
        self.assertEqual(status, 200)
        self.assertLess(html.index("--agterm-background"), html.index("<title>"))
        self.assertNotIn("Content-Security-Policy", headers)
        self.assertEqual(json.loads(self.run_tool("state", page).stdout), {"outcome": "pending"})
        self.assertEqual(self.request("submit", json.dumps({"a": "да"}).encode())[0], 204)
        self.assertEqual(self.outcome(page), {"outcome": "submitted", "value": {"a": "да"}})
        time.sleep(1)
        self.assertIsNone(self.overlay())

    def test_only_the_page_can_answer(self):
        page = self.open()
        self.assertIn("script-src 'nonce-", self.request()[2]["Content-Security-Policy"])
        self.assertEqual(self.request("submit", b'"x"', origin=False)[0], 404)
        self.assertEqual(self.request("../submit", b'"x"')[0], 404)
        self.assertEqual(self.request("page.html")[0], 404)
        self.assertEqual(json.loads(self.run_tool("state", page).stdout)["outcome"], "pending")
        self.assertEqual(self.request("cancel", b"")[0], 204)
        self.assertEqual(self.outcome(page)["outcome"], "dismissed")

    def test_files_of_cwd(self):
        folder = self.dir / "site"
        folder.mkdir()
        (folder / "a.css").write_text("b{}")
        self.open("--cwd", str(folder))
        self.assertEqual(self.request("a.css")[:2], (200, "b{}"))
        self.assertEqual(self.request("../page.html")[0], 404)
        self.assertNotEqual(self.run_tool("open", "--html", str(self.page), "--cwd", "/").returncode, 0)

    def test_tabs(self):
        self.open("--target", "t7")  # an agent that t1 started
        refused = self.run_tool("open", "--html", str(self.page))
        self.assertEqual(refused.returncode, 1)
        self.assertIn("has an overlay already", refused.stderr)
        self.assertIn("t9", self.run_tool("open", "--html", str(self.page), "--target", "t9").stderr)
        self.open("--target", "t2")
        self.assertIsNotNone(self.overlay("tb2"))

    def test_same_address_for_the_same_document(self):
        ports = []
        for _ in range(2):
            page = self.open("--store", "a document")
            ports.append(self.overlay()["props"]["url"].split("/")[2])
            self.run_tool("close", page)
            self.assertEqual(self.outcome(page)["outcome"], "dismissed")
            time.sleep(2)
        self.assertEqual(*ports)

    def test_closed_in_the_app(self):
        page = self.open()
        self.store.write_text("{}")
        self.assertEqual(self.outcome(page)["outcome"], "dismissed")

    def test_far_answer(self):
        page, folder = self.ask()
        self.assertEqual(self.far_state(page), {"outcome": "pending"})
        self.assertIn("has a page already", self.run_tool("open", "--html", str(self.page), env=self.far).stderr)
        self.page.unlink()  # webrev removes its page; the copy on the other machine stays
        shown = self.run_tool("present", "far/t5", folder)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(self.overlay("far/tb1")["props"]["tab"], "far/tb1")
        self.assertIn("hello", self.request(tab="far/tb1")[1])
        self.assertEqual(self.request("submit", json.dumps("да").encode(), tab="far/tb1")[0], 204)
        waited = self.run_tool("wait", page, env=self.far)
        self.assertEqual(json.loads(waited.stdout), {"outcome": "submitted", "value": "да"})
        self.assertIsNone(self.label())
        time.sleep(1.5)
        self.assertIsNone(self.overlay("far/tb1"))
        # the label of a page that has its answer opens nothing
        again = self.run_tool("present", "far/t5", folder)
        self.assertEqual((again.returncode, again.stdout), (0, ""))
        self.assertIsNone(self.overlay("far/tb1"))

    def test_far_answer_is_not_lost_when_the_machine_is_away(self):
        page, folder = self.ask()
        self.run_tool("present", "far/t5", folder)
        self.request(tab="far/tb1")
        (self.dir / "away").touch()
        status, text, _ = self.request("submit", b'"x"', tab="far/tb1")
        self.assertEqual((status, "far is away" in text), (503, True))
        time.sleep(3)
        self.assertIsNotNone(self.overlay("far/tb1"), "the page stays open")
        self.assertEqual(self.far_state(page), {"outcome": "pending"})
        (self.dir / "away").unlink()
        self.assertEqual(self.request("submit", b'"x"', tab="far/tb1")[0], 204)
        self.assertEqual(self.far_state(page), {"outcome": "submitted", "value": "x"})

    def test_far_page_closed_by_the_user(self):
        page, folder = self.ask()
        self.run_tool("present", "far/t5", folder)
        self.store.write_text("{}")
        self.assertEqual(json.loads(self.run_tool("wait", page, env=self.far).stdout)["outcome"], "dismissed")

    def test_far_page_after_a_restart_of_the_app(self):
        socket = self.dir / "herdr-app.sock"
        socket.touch()
        page, folder = self.ask()
        self.run_tool("present", "far/t5", folder)
        (self.dir / "new.sock").touch()
        (self.dir / "new.sock").replace(socket)
        self.store.write_text("{}")
        time.sleep(4)
        self.assertEqual(self.far_state(page), {"outcome": "pending"}, "nobody answered")
        self.assertEqual(self.label(), folder)
        self.assertEqual(self.run_tool("present", "far/t5", folder).returncode, 0)
        self.assertIsNotNone(self.overlay("far/tb1"))

    def test_far_page_that_cannot_be_shown(self):
        page, folder = self.ask()
        self.assertEqual(self.run_tool("present", "far/t9", folder).returncode, 1)
        self.assertIn("no tab shows", self.far_state(page)["error"])
        self.assertIsNone(self.label())
        (self.dir / "old-app").touch()
        self.assertIn("no overlays over a tab", self.run_tool("open", "--html", str(self.page)).stderr)
        page, folder = self.ask()
        self.run_tool("present", "far/t5", folder)
        self.assertIn("no overlays over a tab", self.far_state(page)["error"])

    def test_far_page_whose_server_fails(self):
        page, folder = self.ask()
        spec = Path(folder) / "page.json"
        spec.write_text(json.dumps({k: v for k, v in json.loads(spec.read_text()).items() if k != "close_keys"}))
        shown = self.run_tool("present", "far/t5", folder)
        self.assertEqual((shown.returncode, "close_keys" in shown.stderr), (1, True), "the column counts the failures")
        self.assertEqual(self.far_state(page), {"outcome": "pending"})

    def test_far_tab_that_is_taken(self):
        page, folder = self.ask()
        self.store.write_text(json.dumps({"far/tb1": {"id": "lazygit", "spec": {}}}))
        self.assertEqual(self.run_tool("present", "far/t5", folder).returncode, 1)
        self.assertEqual(self.far_state(page), {"outcome": "pending"}, "the column tries again")

    def test_far_page_taken_back(self):
        page, _ = self.ask()
        self.assertEqual(json.loads(self.run_tool("close", page, env=self.far).stdout)["outcome"], "dismissed")
        self.assertIsNone(self.label())
        self.assertIn("--cwd works only", self.run_tool("open", "--html", str(self.page), "--cwd", str(self.dir), env=self.far).stderr)

    def test_a_restart_of_the_app_is_not_an_answer(self):
        socket = self.dir / "herdr-app.sock"
        socket.touch()
        page = self.open()
        self.request()
        (self.dir / "new.sock").touch()
        (self.dir / "new.sock").replace(socket)
        self.store.write_text("{}")
        outcome = self.outcome(page)
        self.assertEqual(outcome["outcome"], "error")
        self.assertIn("no such page", outcome["error"])

    def test_waiting_is_cheap(self):
        page = self.open()
        self.request()
        waiter = subprocess.Popen([sys.executable, str(TOOL), "wait", page], stdout=subprocess.DEVNULL, env=self.env)
        time.sleep(6)
        used = subprocess.run(["ps", "-o", "time=", "-p", str(waiter.pid)], capture_output=True, text=True).stdout.strip()
        self.request("cancel", b"")
        waiter.wait(timeout=10)
        minutes, seconds = used.split(":")
        self.assertLess(int(minutes) * 60 + float(seconds), 0.3, used)

    def test_page_that_never_loads(self):
        hidden, shown = self.open("--target", "t2"), self.open()
        failed = self.outcome(shown)
        self.assertEqual(failed["outcome"], "error")
        self.assertIn("native_views", failed["error"])
        self.assertEqual(json.loads(self.run_tool("state", hidden).stdout), {"outcome": "pending"})


if __name__ == "__main__":
    unittest.main()
