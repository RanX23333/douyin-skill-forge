import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import fetch_favorites as fetch


def response(ids, has_more, cursor=None):
    data = {"Items": [{"ItemInfo": {"BaseInfo": {"Id": vid}}} for vid in ids],
            "HasMore": has_more, "Cursor": cursor}
    return subprocess.CompletedProcess([], 0, json.dumps({"ok": True, "data": {"data": data}}), "")


class FetchFavoritesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.output = self.directory / "raw.json"
        self.state = self.directory / "state.json"

    def sync(self, responses=(), limit=100, page_size=1, extra=(), state=None):
        args = [
            "fetch_favorites.py", "--cli", "mock-cli", "--output", str(self.output),
            "--state", str(state or self.state), "--delay", "0",
            "--limit", str(limit), "--page-size", str(page_size), *extra,
        ]
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.object(sys, "argv", args), patch.object(
            fetch.subprocess, "run", side_effect=responses,
        ) as cli, contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = fetch.main()
        payload = json.loads(stdout.getvalue()) if stdout.getvalue() else None
        return code, payload, stderr.getvalue(), [call.args[0] for call in cli.call_args_list]

    def raw_ids(self):
        return [item["id"] for item in json.loads(self.output.read_text(encoding="utf-8"))]

    def test_page_size_one_does_not_truncate_at_previous_page_cap(self):
        pages = [response([str(i)], i < 10, str(i)) for i in range(1, 11)]
        code, result, _, calls = self.sync(pages, limit=10)
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(len(calls), 10)
        self.assertEqual(self.raw_ids(), [str(i) for i in range(1, 11)])

    def test_resume_backlog_past_known_ids_then_scan_head(self):
        self.output.write_text('[{"id":"known"}]', encoding="utf-8")
        code, result, _, calls = self.sync(
            [response(["known", "1"], True, 10), response(["2"], True, 20)],
            limit=2, page_size=30,
        )
        self.assertEqual((code, result["status"], result["next_cursor"]), (0, "partial", 20))
        self.assertEqual(calls[0][-2:], ["--count", "2"])
        self.assertEqual(calls[1][-4:], ["--count", "1", "--max-time", "10"])
        code, result, _, calls = self.sync([
            response(["2"], True, 30), response(["3"], True, 40), response(["4"], False),
        ], limit=2)
        self.assertEqual((code, result["status"], result["new_count"]), (0, "complete", 2))
        self.assertEqual(calls[0][-2:], ["--max-time", "20"])
        self.assertCountEqual(self.raw_ids(), ["known", "1", "2", "3", "4"])
        code, result, _, calls = self.sync([response(["5"], False)])
        self.assertEqual((code, result["new_count"]), (0, 1))
        self.assertNotIn("--max-time", calls[0])

    def test_overfull_page_replays_without_dropping_tail(self):
        page = response(["1", "2"], False)
        _, result, _, _ = self.sync([page], limit=1)
        self.assertEqual((result["status"], result["next_cursor"]), ("partial", 0))
        _, result, _, _ = self.sync([page], limit=1)
        self.assertEqual((result["status"], result["new_count"]), ("complete", 1))
        self.assertCountEqual(self.raw_ids(), ["1", "2"])

    def test_cursor_cycle_is_reported_across_runs(self):
        _, result, _, _ = self.sync([response(["1"], True, 5)], limit=1)
        self.assertEqual(result["status"], "partial")
        _, result, _, _ = self.sync([response([], True, 10), response(["2"], True, 5)])
        self.assertEqual((result["status"], result["next_cursor"]), ("cursor_stalled", 10))
        self.assertCountEqual(self.raw_ids(), ["1", "2"])

    def test_invalid_raw_and_mismatched_checkpoint_fail_before_cli(self):
        self.sync([response(["1"], False)])
        before = self.state.read_bytes()
        for content, expected in [
            ("{", "Cannot read JSON"), ("{}", "Invalid raw favorites"),
            ('[{"id":"2"}]', "state IDs differ"), ('[{"id":"1"}]', "state digest differs"),
        ]:
            with self.subTest(content=content):
                self.output.write_text(content, encoding="utf-8")
                code, result, error, calls = self.sync()
                self.assertEqual((code, result, calls), (1, None, []))
                self.assertIn(expected, error)
                self.assertEqual(self.state.read_bytes(), before)
                self.assertEqual(self.output.read_text(encoding="utf-8"), content)
        self.output.unlink()
        code, _, error, calls = self.sync()
        self.assertEqual((code, calls), (1, []))
        self.assertIn("state requires its matching raw output", error)

    def test_legacy_migration_and_explicit_state_rebuild(self):
        self.output.write_text('[{"id":"1"}]', encoding="utf-8")
        self.state.write_text('{"seen_ids":["1"],"seen_count":1}', encoding="utf-8")
        self.assertEqual(self.sync([response([], False)])[0], 0)
        self.assertEqual(json.loads(self.state.read_text())["version"], 1)
        self.state.write_text("{", encoding="utf-8")
        result = self.sync([response(["2"], False)], extra=("--rebuild-state",))
        self.assertEqual(result[0], 0)
        self.assertNotIn("--max-time", result[3][0])
        self.assertCountEqual(self.raw_ids(), ["1", "2"])

    def test_same_file_and_hard_links_are_rejected(self):
        self.output.write_text("[]", encoding="utf-8")
        os.link(self.output, self.state)
        for path in (self.output, self.state):
            with self.subTest(path=path):
                code, _, error, calls = self.sync(state=path)
                self.assertEqual((code, calls), (1, []))
                self.assertIn("different files", error)

    def test_atomic_replace_and_failed_write_leave_previous_destination(self):
        self.output.write_text('["old"]', encoding="utf-8")
        replace = os.replace

        def inspect(source, destination):
            self.assertEqual(Path(source).parent, self.directory)
            self.assertEqual(self.output.read_text(), '["old"]')
            self.assertEqual(json.loads(Path(source).read_text()), ["new"])
            replace(source, destination)

        with patch.object(fetch.os, "replace", side_effect=inspect):
            fetch.atomic_write_json(self.output, ["new"])
        self.assertEqual(json.loads(self.output.read_text()), ["new"])
        with patch.object(fetch.os, "replace", side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                fetch.atomic_write_json(self.output, ["lost"])
        self.assertEqual(json.loads(self.output.read_text()), ["new"])
        self.assertEqual(list(self.directory.iterdir()), [self.output])

    def test_interrupted_state_write_is_detected_on_next_run(self):
        self.sync([response(["1"], False)])
        replace = os.replace

        def fail_state(source, destination):
            if Path(destination).resolve() == self.state.resolve():
                raise OSError("simulated interruption")
            replace(source, destination)

        with patch.object(fetch.os, "replace", side_effect=fail_state):
            self.assertEqual(self.sync([response(["2"], False)])[0], 1)
        self.assertCountEqual(self.raw_ids(), ["1", "2"])
        code, _, error, calls = self.sync()
        self.assertEqual((code, calls), (1, []))
        self.assertIn("--rebuild-state", error)

    def test_resolve_windows_executable(self):
        exe = self.directory / "douyin-open-cli/bin/douyin-open-cli.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        with patch.object(fetch.sys, "platform", "win32"), patch.object(
            fetch.shutil, "which", return_value=None,
        ), patch.dict(fetch.os.environ, {"LOCALAPPDATA": str(self.directory)}):
            self.assertEqual(fetch.resolve_cli(None), str(exe))
