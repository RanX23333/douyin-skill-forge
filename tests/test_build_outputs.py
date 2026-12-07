import json
import re
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from scripts import build_outputs as build


class DashboardParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.script = ""
        self.in_script = False

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "script":
            self.in_script = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False

    def handle_data(self, data):
        if self.in_script:
            self.script += data


class BuildOutputsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def dashboard(self, items, title="示例", subtitle="摘要"):
        path = self.directory / "index.html"
        build.build_html_dashboard(items, str(path), "2026-01-01", title, subtitle)
        parser = DashboardParser()
        parser.feed(path.read_text(encoding="utf-8"))
        embedded = re.search(r"const ITEMS = (.*);", parser.script)[1]
        return parser, json.loads(embedded)

    def notes(self, items):
        output = build.build_obsidian_notes(items, str(self.directory), "2026-01-01", None)
        return [Path(path) for path in output]

    def test_untrusted_text_remains_data_and_uses_safe_dom(self):
        payload = '</script><!-- <img src=x onerror=alert(1)>\u2028\u2029 & "'
        parser, items = self.dashboard(
            [{"prompt": payload, "raw_desc": payload, "category": payload}],
            title="</title><img src=x>",
            subtitle="</p><iframe src=x>",
        )
        self.assertEqual(parser.tags.count("script"), 1)
        self.assertNotIn("img", parser.tags)
        self.assertNotIn("iframe", parser.tags)
        self.assertEqual(items[0]["prompt"], payload)
        self.assertNotIn("<!--", parser.script)
        self.assertNotIn("\u2028", parser.script)
        self.assertNotIn("\u2029", parser.script)
        self.assertNotIn("innerHTML", parser.script)
        self.assertIn("document.createElement", parser.script)
        self.assertIn("node.textContent", parser.script)
        self.assertIn('document.execCommand("copy")', parser.script)
        self.assertIn("复制失败", parser.script)

    def test_shared_url_policy_and_markdown_escaping(self):
        for invalid in [
            "javascript:alert(1)", "data:text/html,x", "file:///etc/hosts",
            "//example.invalid", " https://example.invalid", "https://",
            "http:\\example.invalid", "https://example.invalid\n/path",
            "https://example.invalid:bad",
        ]:
            with self.subTest(invalid=invalid):
                self.assertEqual(build.safe_url(invalid), "")
        safe = "HTTPS://example.invalid/doc(a)?x=1&y=2"
        source = {
            "id": "1", "url": "javascript:alert(1)", "extra_link": safe,
            "extra_label": "x](javascript:bad)",
            "points": ["[x](javascript:bad)", "<script>bad</script>"],
        }
        _, items = self.dashboard([source])
        self.assertEqual((items[0]["url"], items[0]["extra_link"]), ("", safe))
        _, note = self.notes([source])
        content = note.read_text(encoding="utf-8")
        self.assertIn("<HTTPS://example.invalid/doc(a)?x=1&amp;y=2>", content)
        self.assertNotIn("](javascript:", content)
        self.assertNotIn("<script>", content)
        self.assertNotIn("打开原抖音", content)

        source.update(url=safe, extra_link="data:text/html,bad")
        _, items = self.dashboard([source])
        self.assertEqual((items[0]["url"], items[0]["extra_link"]), (safe, ""))
        _, note = self.notes([source])
        content = note.read_text(encoding="utf-8")
        self.assertIn("[打开原抖音]", content)
        self.assertNotIn("data:text/html", content)

    def test_empty_and_missing_fields(self):
        _, items = self.dashboard([])
        self.assertEqual(items, [])
        self.assertEqual(len(self.notes([])), 1)
        _, items = self.dashboard([{"category": None, "points": 5, "tools": [False, "甲"]}])
        self.assertEqual(items[0]["title"], "未命名收藏")
        self.assertEqual(items[0]["category"], "未分类")
        self.assertEqual(items[0]["points"], [])
        self.assertEqual(items[0]["tools"], ["甲"])
        self.assertEqual(len(self.notes([{}])), 2)
        with self.assertRaises(ValueError):
            self.notes({"items": []})

    def test_rebuild_preserves_notes_links_and_independent_files(self):
        first = {"id": "1", "title": "原题", "category": "分类甲"}
        other = {"id": "2", "title": "同类", "category": "分类甲"}
        second = {"id": "3", "title": "另一类", "category": "分类乙"}
        _, alpha, beta = self.notes([first, other, second])
        body = "- [[个人知识]]\n  - 子项\n\n---\n\n## 个人标题\n"
        alpha.write_text(alpha.read_text(encoding="utf-8").replace("- \n", body, 1), encoding="utf-8")
        independent = self.directory / "个人知识.md"
        independent.write_text(f"[[{alpha.stem}]]\n", encoding="utf-8")
        before = independent.read_bytes()
        index, beta_again, alpha_again = self.notes([second, other])
        self.assertEqual((alpha_again, beta_again), (alpha, beta))
        self.assertIn(body, alpha.read_text(encoding="utf-8"))
        self.assertIn(f"[[{alpha.stem}|", index.read_text(encoding="utf-8"))
        first["title"] = "更新标题"
        self.notes([second, first, other])
        content = alpha.read_text(encoding="utf-8")
        self.assertIn("## 更新标题", content)
        self.assertIn(body, content)
        self.assertNotIn("已移出专题的实操笔记", content)
        self.notes([second, first, other])
        self.assertEqual(alpha.read_text(encoding="utf-8"), content)
        self.assertEqual(independent.read_bytes(), before)

    def test_migrates_original_numbered_note_in_place(self):
        old = self.directory / "01-设计.md"
        old.write_text(
            "---\ntitle: 设计\nupdated: 2025-01-01\ncount: 1\n"
            "tags: [抖音收藏, 知识整理]\n---\n\n"
            "## 示范\n日期：`2025-01-01` · 形式：视频\n\n"
            "**我的实操笔记**：\n- [[个人知识]]\n\n---\n\n",
            encoding="utf-8",
        )
        source = [{"category": "设计", "title": "示范", "id": "1"}]
        for _ in range(2):
            index, note = self.notes(source)
            self.assertEqual(note, old)
            self.assertIn("[[01-设计|设计]]", index.read_text(encoding="utf-8"))
            self.assertIn("- [[个人知识]]", note.read_text(encoding="utf-8"))
