from email.message import Message
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import usage
from demo import demo
from guide import ROOT, catalog, compare, html
from inventory import scan
from privacy import FILES, validate
from updates import check


class GuideTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.project = self.home / "Galaxy"
        self.project.mkdir()

    def write(self, path, body):
        f = self.home / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf-8")

    def snapshot(self):
        return scan(self.home, [self.project])

    def test_empty(self):
        output = subprocess.check_output(
            [sys.executable, "-B", "guide.py"],
            cwd=ROOT,
            env={**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home)},
        )
        self.assertIn(b'"skills": []', output)

    def test_config(self):
        self.write(
            ".codex/config.toml",
            '[plugins.star]\nenabled=false\n[mcp_servers.sky]\nurl="hidden-value"',
        )
        self.write(
            "Galaxy/.mcp.json", '{"mcpServers":{"atlas":{"env":{"A":"hidden-value"}}}}'
        )
        self.write(".claude/settings.json", "{")
        data = self.snapshot()
        self.assertEqual(len(data["services"]), 3)
        self.assertEqual(len(data["warnings"]), 1)
        self.assertNotIn("hidden-value", str(data))

    def test_registry(self):
        self.write(
            ".claude/plugins/installed_plugins.json",
            json.dumps(
                {
                    "plugins": {
                        "flower": [
                            {"version": "1.0", "installPath": "hidden-value"},
                            {"version": "0.2", "projectPath": "other"},
                        ]
                    }
                }
            ),
        )
        data = self.snapshot()
        self.assertEqual(len(data["services"]), 1)
        self.assertIn("1.0", data["services"][0])
        self.assertNotIn("hidden-value", str(data))

    def test_rules_and_changes(self):
        for file in [".codex/AGENTS.md", "Galaxy/CLAUDE.md"]:
            self.write(file, "@hidden-value")
        old = self.snapshot()
        self.assertNotIn("hidden-value", str(old))
        self.assertEqual(len(old["repeated_rules"]), 1)
        self.write("Galaxy/CLAUDE.md", "changed")
        self.assertEqual(len(compare(old, self.snapshot())), 1)

    def test_duplicates(self):
        body = "---\nname: petal\n---\n"
        self.write(".agents/skills/a/SKILL.md", body)
        self.assertFalse(catalog(self.snapshot())[0]["match"])
        self.write(".claude/skills/b/SKILL.md", body)
        self.assertIn("Совпадает", catalog(self.snapshot())[0]["match"])
        self.write(".claude/skills/b/SKILL.md", body + "extra")
        self.assertIn("разные", catalog(self.snapshot())[0]["match"])

    def test_plugin_project_and_html(self):
        self.write(".codex/plugins/cache/vendor/tool/1/skills/stone/SKILL.md", "text")
        self.write(
            "Galaxy/.claude/commands/paint.md",
            "---\ndescription: </script><script>bad()</script>\n---\n",
        )
        data = self.snapshot()
        self.assertEqual({c["cat"] for c in catalog(data)}, {"plugin", "project"})
        self.assertNotIn("<script>bad", html(dict(data, date="today")))

    def test_windows_paths(self):
        home = r"C:\Профили\Пилот Луны"
        cmd = (
            "Get-Content "
            + home
            + r"\.codex\plugins\cache\orbit\tools\1\skills\moon\SKILL.md"
        )
        for text in [
            cmd,
            json.dumps(cmd, ensure_ascii=False),
            json.dumps({"command": cmd}),
            cmd.replace("\\", "/"),
            cmd.replace(home, "%USERPROFILE%"),
        ]:
            self.assertEqual(usage.skill_names(text, home), {"moon"})
        self.assertFalse(usage.skill_names(cmd, "D:/Elsewhere"))

    def test_unicode_console_and_files(self):
        self.write(
            ".codex/skills/луна/SKILL.md", "\ufeff---\r\nname: Луна🌙\r\n---\r\n"
        )
        env = {
            **os.environ,
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "PYTHONIOENCODING": "cp1251",
            "PYTHONUTF8": "0",
        }
        output = subprocess.check_output(
            [sys.executable, "-B", "guide.py"], cwd=ROOT, env=env
        )
        self.assertIn("Луна🌙", output.decode("utf-8"))

    def test_usage(self):
        t = dt.datetime.now().isoformat()
        msg = dict(
            type="assistant",
            timestamp=t,
            message=dict(
                content=[
                    dict(
                        type="tool_use",
                        name="Skill",
                        id="xx",
                        input=dict(skill="moon", args="hidden-value"),
                    )
                ]
            ),
        )
        self.write(".claude/projects/example/log.jsonl", (json.dumps(msg) + "\n") * 2)
        calls = [
            dict(
                type="function_call",
                name="exec",
                arguments="cat ~/.codex/skills/moon/SKILL.md",
            ),
            dict(type="function_call_output", output="name: moon\nhidden-value"),
        ]
        self.write(
            ".codex/sessions/log.jsonl",
            "\n".join(
                json.dumps(
                    dict(
                        type="response_item", timestamp=t, payload=dict(c, call_id="yy")
                    )
                )
                for c in calls
            ),
        )
        with patch.object(usage, "H", self.home):
            result = usage.usage()
        self.assertEqual([x["commands"] for x in result["signals"]], [1, 1])
        self.assertNotIn("hidden-value", str(result))

    def test_versions(self):
        src = {"moon": {"repo": "example/moon", "installed": "v1.9"}}
        self.assertEqual(
            check(src, lambda _: {"tag_name": "1.10"})["moon"]["status"], "устарело"
        )

        def fetch(path):
            if path.endswith("latest"):
                raise HTTPError(path, 404, "", Message(), None)
            return [{"sha": "abc"}]

        self.assertEqual(check(src, fetch)["moon"]["status"], "сверить SHA")
        with self.assertRaises(ValueError):
            check({"bad": dict(repo="x/../y", installed="0")}, fetch)

    def test_demo(self):
        self.assertEqual((ROOT / "demo/index.html").read_text(encoding="utf-8"), demo())

    def test_privacy(self):
        files = {name: (ROOT / name).read_bytes() for name in FILES}
        marker = "sensitive-" + "marker"
        validate(files, [marker])
        for changes in [
            {".env": b"x"},
            {"README.md": b"/" + b"Users/example"},
            {"demo/index.html": b"personal"},
            {"demo/preview.png": b"other"},
            {"README.md": marker.encode()},
        ]:
            with self.assertRaises(ValueError):
                validate(files | changes, [marker])
