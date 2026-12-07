#!/usr/bin/env python3
"""Build local interactive HTML learning dashboard and Obsidian Markdown notes from curated JSON."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import json
import os
import re
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import quote, urlsplit


def safe_url(value: str) -> str:
    if not re.match(r"https?://", value, re.IGNORECASE) or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return ""
    try:
        parsed = urlsplit(value)
        if parsed.hostname:
            # Accessing port also rejects malformed authorities such as example.org:bad.
            _ = parsed.port
            return value
    except ValueError:
        pass
    return ""


def normalize_items(items) -> list[dict]:
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("Curated JSON must be an array of objects")
    normalized = []
    for item in items:
        fields = ("date", "type", "category", "title", "prompt", "raw_desc", "extra_label", "url", "extra_link")
        clean = {field: item[field] if isinstance(item.get(field), str) else "" for field in fields}
        clean["title"] = " ".join(clean["title"].split()) or "未命名收藏"
        clean["category"] = " ".join(clean["category"].split()) or "未分类"
        clean["type"] = clean["type"] or "视频"
        clean["id"] = str(item["id"]) if type(item.get("id")) in (str, int) else ""
        clean["short"] = item.get("short") is True
        for field in ("points", "tools"):
            values = item.get(field)
            clean[field] = [v for v in values if isinstance(v, str)] if isinstance(values, list) else []
        for field in ("url", "extra_link"):
            clean[field] = safe_url(clean[field])
        normalized.append(clean)
    return normalized


def script_json(value) -> str:
    encoded = json.dumps(value, ensure_ascii=False)
    escapes = {"<": r"\u003c", ">": r"\u003e", "&": r"\u0026", "\u2028": r"\u2028", "\u2029": r"\u2029"}
    return encoded.translate(str.maketrans(escapes))


def markdown_text(value: str) -> str:
    return re.sub(r"([\\\x60*_{}\[\]()<>#+.!|:&=~\-$])", r"\\\1", " ".join(value.split()))


def markdown_link(label: str, url: str) -> str:
    destination = quote(url, safe=":/?#[]@!$&'()*+,;=%")
    return f"[{markdown_text(label)}](<{html.escape(destination, quote=False)}>)"


def stable_filename(category: str) -> str:
    readable = re.sub(r"[^\w-]+", "-", category).strip("-")[:40] or "专题"
    digest = hashlib.sha256(category.encode("utf-8")).hexdigest()[:16]
    return f"专题-{readable}-{digest}"


NOTE_BLOCK = re.compile(
    r"^<!-- douyin-note:([0-9a-f]+(?:-\d+)?) -->\r?\n"
    r"(.*?)^<!-- /douyin-note:\1 -->\r?\n", re.MULTILINE | re.DOTALL,
)
LEGACY_ITEM = re.compile(r"^## (.+)\r?$\n(?=日期：`[^\r\n]*` · 形式：)", re.MULTILINE)
LEGACY_NOTE = re.compile(r"^\*\*我的实操笔记\*\*：\r?\n", re.MULTILINE)
NOTE_PLACEHOLDER = "- \n"


def read_category_notes(content: str):
    notes = defaultdict(deque)
    legacy_notes = defaultdict(deque)
    if "source: douyin-skill-forge/category" in content.split("\n---", 1)[0]:
        for match in NOTE_BLOCK.finditer(content):
            notes[match[1]].append(match[2])
    else:
        items = list(LEGACY_ITEM.finditer(content))
        for index, item in enumerate(items):
            end = items[index + 1].start() if index + 1 < len(items) else len(content)
            section = content[item.end():end]
            marker = LEGACY_NOTE.search(section)
            if marker:
                body = re.sub(r"\r?\n\r?\n---(?:\r?\n)*\Z", "\n", section[marker.end():])
                legacy_notes[item[1].rstrip("\r")].append(body)
    return notes, legacy_notes


def note_block(key: str, body: str) -> str:
    if body and not body.endswith("\n"):
        body += "\n"
    return f"<!-- douyin-note:{key} -->\n{body}<!-- /douyin-note:{key} -->\n"


def category_files(directory: Path) -> dict[str, Path]:
    paths = {}
    for path in sorted(directory.glob("[0-9][0-9]*-*.md")):
        if path.is_symlink() or path.name == "00-总览索引.md":
            continue
        with path.open(encoding="utf-8", newline="") as stream:
            match = re.match(
                r"---\r?\ntitle: (.+?)\r?\nupdated: \d{4}-\d\d-\d\d\r?\ncount: \d+\r?\n"
                r"(?:(source: douyin-skill-forge/category)\r?\n)?tags: \[抖音收藏, 知识整理\]\r?\n---",
                stream.read(),
            )
        if match:
            category = json.loads(match[1]) if match[2] else match[1]
            if match[2] or category not in paths:
                paths[category] = path
    return paths


def build_obsidian_notes(items: list[dict], notes_dir: str, today: str, total_scanned: int | None) -> list[str]:
    items = normalize_items(items)
    directory = Path(notes_dir)
    directory.mkdir(parents=True, exist_ok=True)
    existing_paths = category_files(directory)
    categories = defaultdict(list)
    for item in items:
        categories[item["category"]].append(item)
    written: list[str] = []

    scan_note = (
        f"从最近 **{total_scanned} 条** 抖音收藏中筛选出 **{len(items)} 条** 学习干货"
        if total_scanned
        else f"共整理 **{len(items)} 条** 抖音学习收藏"
    )
    index_path = directory / "00-总览索引.md"
    if index_path.is_symlink() or (index_path.exists() and
            not index_path.read_text(encoding="utf-8").startswith("---\ntitle: 抖音学习收藏知识库总览\n")):
        raise ValueError(f"Cannot replace personal note {index_path}")
    index_lines = [
        "---", "title: 抖音学习收藏知识库总览", f"updated: {today}",
        "source: douyin-skill-forge", "tags: [抖音收藏, AI学习, 知识库]", "---", "",
        "# 抖音学习收藏知识库总览", "",
        f"> {scan_note}，按 {len(categories)} 个专题归档。", "", "## 专题目录", "",
    ]

    for category, category_items in categories.items():
        path = existing_paths.get(category, directory / f"{stable_filename(category)}.md")
        count = len(category_items)
        index_lines.append(f"- [[{path.stem}|{markdown_text(category)}]]（{count} 条）")
        content = ""
        if path.is_symlink():
            raise ValueError(f"Cannot replace personal note {path}")
        if path.exists():
            with path.open(encoding="utf-8", newline="") as stream:
                content = stream.read()
            if category not in existing_paths and not (
                content.startswith(f"---\ntitle: {json.dumps(category, ensure_ascii=False)}\n")
                and "\nsource: douyin-skill-forge/category\n" in content.split("\n---", 1)[0]
            ):
                raise ValueError(f"Cannot replace personal note {path}")
        notes, legacy_notes = read_category_notes(content)
        lines = [
            "---", f"title: {json.dumps(category, ensure_ascii=False)}", f"updated: {today}",
            f"count: {count}", "source: douyin-skill-forge/category", "tags: [抖音收藏, 知识整理]",
            "---", "", f"# {markdown_text(category)}", "",
            f"返回 [[00-总览索引]] · 共 **{count} 条** 收藏", "",
        ]
        key_counts = defaultdict(int)
        for item in category_items:
            title = item["title"]
            identity = item["id"] or item["url"] or title
            key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
            key_counts[key] += 1
            if key_counts[key] > 1:
                key = f"{key}-{key_counts[key]}"
            if notes[key]:
                body = notes[key].popleft()
            elif legacy_notes[title]:
                body = legacy_notes[title].popleft()
            else:
                body = NOTE_PLACEHOLDER
            lines.append(f"## {markdown_text(title)}")
            meta = [f"日期：{markdown_text(item['date'])}", f"形式：{markdown_text(item['type'])}"]
            if item["url"]:
                meta.append(markdown_link("打开原抖音", item["url"]))
            if item["extra_link"]:
                meta.append(markdown_link(item["extra_label"] or "相关链接", item["extra_link"]))
            if item["short"]:
                meta.append("⚠️ 正文较短，细节建议回看原片")
            lines.append(" · ".join(meta))
            if item["tools"]:
                lines += ["", "**关键工具 / 概念**：" + " / ".join(map(markdown_text, item["tools"]))]
            if item["points"]:
                lines += ["", "**核心知识点**：", *(f"- {markdown_text(p)}" for p in item["points"])]
            if item["prompt"]:
                lines += ["", "> [!tip] 收藏中的提示词"]
                lines.extend(f"> {markdown_text(line)}" for line in item["prompt"].splitlines())
            lines += ["", "**我的实操笔记**：", note_block(key, body), "---", ""]

        remaining = [(key, body) for key, bodies in notes.items() for body in bodies if body.strip() != "-"]
        for title, bodies in legacy_notes.items():
            for body in bodies:
                if body.strip() != "-":
                    key = hashlib.sha256(title.encode("utf-8")).hexdigest()
                    remaining.append((key, f"### {markdown_text(title)}\n\n{body}"))
        if remaining:
            lines.extend(["## 已移出专题的实操笔记", ""])
            lines.extend(note_block(key, body) for key, body in remaining)

        with path.open("w", encoding="utf-8", newline="") as stream:
            stream.write("\n".join(lines))
        written.append(str(path))

    index_path.write_text("\n".join(index_lines), encoding="utf-8")
    return [str(index_path), *written]


def build_html_dashboard(items: list[dict], html_path: str, today: str, title: str, subtitle: str) -> str:
    items = normalize_items(items)
    categories = list(dict.fromkeys(it["category"] for it in items))
    title, subtitle, today = map(html.escape, (title, subtitle, today))
    cat_cls_map = {cat: f"c{i % 6}" for i, cat in enumerate(categories)}

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title}</title>
  <style>
    :root {{
      --bg: #f6f7f9; --surface: #ffffff; --text: #111827;
      --muted: #6b7280; --border: #e5e7eb; --accent: #111827; --radius: 14px;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.6; padding: 28px 20px 72px;
    }}
    .container {{ max-width: 1160px; margin: 0 auto; }}
    header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 16px; margin-bottom: 20px; }}
    h1 {{ font-size: 26px; font-weight: 700; letter-spacing: -0.02em; text-wrap: balance; }}
    .subtitle {{ color: var(--muted); font-size: 13.5px; margin-top: 4px; }}
    .controls {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }}
    .search-box {{ position: relative; width: 280px; }}
    .search-box input {{
      width: 100%; padding: 9px 14px 9px 34px; border: 1px solid var(--border);
      border-radius: 10px; background: var(--surface); font-size: 13.5px; outline: none;
    }}
    .search-box input:focus {{ border-color: #111827; }}
    .search-icon {{ position: absolute; left: 11px; top: 50%; transform: translateY(-50%); color: var(--muted); font-size: 13px; }}
    .filter-btn {{
      padding: 9px 13px; border-radius: 10px; border: 1px solid var(--border);
      background: var(--surface); color: #374151; font-size: 13px; font-weight: 500; cursor: pointer;
    }}
    .filter-btn.active {{ background: #fef3c7; border-color: #f59e0b; color: #92400e; }}
    .tabs {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 20px; }}
    .tab {{
      padding: 7px 14px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface);
      color: #374151; font-size: 13px; font-weight: 500; cursor: pointer;
      display: inline-flex; align-items: center; gap: 6px; transition: all 0.15s;
    }}
    .tab:hover {{ border-color: #9ca3af; }}
    .tab.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
    .tab .count {{ font-size: 12px; opacity: 0.72; font-variant-numeric: tabular-nums; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 16px; }}
    .card {{
      background: var(--surface); border-radius: var(--radius); padding: 18px;
      box-shadow: 0 1px 3px rgba(17,24,39,0.06), 0 0 0 1px rgba(17,24,39,0.05);
      display: flex; flex-direction: column; gap: 10px; transition: transform 0.15s, box-shadow 0.15s;
    }}
    .card:hover {{ transform: translateY(-2px); box-shadow: 0 10px 26px rgba(17,24,39,0.08), 0 0 0 1px rgba(17,24,39,0.06); }}
    .card-meta {{ display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: var(--muted); gap: 8px; font-variant-numeric: tabular-nums; }}
    .cat-badge {{ padding: 3px 9px; border-radius: 6px; font-weight: 600; font-size: 11.5px; }}
    .c0 {{ background: #ecfeff; color: #0e7490; }}
    .c1 {{ background: #eef2ff; color: #4338ca; }}
    .c2 {{ background: #f5f3ff; color: #6d28d9; }}
    .c3 {{ background: #ecfdf5; color: #047857; }}
    .c4 {{ background: #fff7ed; color: #c2410c; }}
    .c5 {{ background: #f3f4f6; color: #374151; }}
    .card-title {{ font-size: 15.5px; font-weight: 650; line-height: 1.4; text-wrap: balance; }}
    .points {{ list-style: none; display: flex; flex-direction: column; gap: 6px; font-size: 13.2px; color: #374151; flex: 1; }}
    .points li {{ padding-left: 14px; position: relative; }}
    .points li::before {{ content: "•"; position: absolute; left: 0; color: #9ca3af; font-weight: bold; }}
    .prompt-box {{ background: #f9fafb; border: 1px dashed #d1d5db; border-radius: 9px; padding: 10px 12px; font-size: 12.5px; color: #1f2937; }}
    .prompt-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; font-size: 11.5px; color: #6b7280; font-weight: 600; }}
    .copy-btn {{ background: #fff; border: 1px solid #d1d5db; border-radius: 6px; padding: 2px 8px; font-size: 11.5px; cursor: pointer; color: #111827; }}
    .copy-btn:active {{ transform: scale(0.96); }}
    .tools {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    .tool-pill {{ font-size: 11.5px; background: #f3f4f6; color: #1f2937; padding: 2px 8px; border-radius: 6px; font-weight: 500; }}
    .short-pill {{ font-size: 11px; background: #fef3c7; color: #92400e; padding: 2px 7px; border-radius: 6px; }}
    .card-footer {{ display: flex; justify-content: space-between; align-items: center; padding-top: 10px; border-top: 1px solid #f3f4f6; gap: 8px; flex-wrap: wrap; }}
    .actions {{ display: flex; gap: 7px; flex-wrap: wrap; margin-left: auto; }}
    .btn {{ font-size: 12px; font-weight: 500; text-decoration: none; padding: 5px 10px; border-radius: 8px; border: none; cursor: pointer; transition: transform 0.1s, background 0.15s; }}
    .btn:active {{ transform: scale(0.97); }}
    .btn-primary {{ background: #111827; color: #fff; }}
    .btn-primary:hover {{ background: #374151; }}
    .btn-ghost {{ background: #f3f4f6; color: #111827; }}
    .btn-ghost:hover {{ background: #e5e7eb; }}
    details.raw-desc {{ font-size: 12px; color: var(--muted); }}
    details.raw-desc summary {{ cursor: pointer; user-select: none; }}
    details.raw-desc p {{ margin-top: 6px; white-space: pre-wrap; background: #f9fafb; padding: 8px 10px; border-radius: 8px; color: #4b5563; max-height: 180px; overflow-y: auto; }}
    .empty {{ text-align: center; padding: 56px 16px; color: var(--muted); grid-column: 1 / -1; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>{title}</h1>
        <p class="subtitle">{subtitle} · 更新于 {today}</p>
      </div>
      <div class="controls">
        <button id="promptFilter" class="filter-btn">✨ 只看含提示词/开源库</button>
        <div class="search-box">
          <span class="search-icon">🔍</span>
          <input id="search" type="text" placeholder="搜知识点、工具名、Skill、Prompt..." />
        </div>
      </div>
    </header>
    <div class="tabs" id="tabs"></div>
    <div class="grid" id="grid"></div>
  </div>
  <script>
    const ITEMS = {script_json(items)};
    const CAT_CLS = new Map({script_json(list(cat_cls_map.items()))});
    let currentCat = null, keyword = "", onlyRich = false;

    function element(tag, className = "", value = "") {{
      const node = document.createElement(tag);
      node.className = className;
      node.textContent = value;
      return node;
    }}

    function legacyCopy(value) {{
      const field = element("textarea");
      field.value = value;
      field.readOnly = true;
      field.style.position = "fixed";
      field.style.opacity = "0";
      const previous = document.activeElement;
      document.body.append(field);
      field.select();
      try {{
        return document.execCommand("copy");
      }} catch {{
        return false;
      }} finally {{
        field.remove();
        previous?.focus();
      }}
    }}

    async function copyPrompt(value, button) {{
      let copied = false;
      if (location.protocol !== "file:" && navigator.clipboard?.writeText) {{
        try {{
          await navigator.clipboard.writeText(value);
          copied = true;
        }} catch {{
          copied = legacyCopy(value);
        }}
      }} else {{
        copied = legacyCopy(value);
      }}
      button.textContent = copied ? "已复制 ✓" : "复制失败，请手动选取";
      clearTimeout(button.resetLabel);
      button.resetLabel = setTimeout(() => button.textContent = "复制提示词", 2500);
    }}

    function renderTabs() {{
      const tabs = document.getElementById("tabs");
      tabs.replaceChildren();
      for (const category of [null, ...CAT_CLS.keys()]) {{
        const count = category === null ? ITEMS.length : ITEMS.filter(item => item.category === category).length;
        const button = element("button", "tab", category ?? "全部");
        button.classList.toggle("active", category === currentCat);
        button.append(element("span", "count", count));
        button.addEventListener("click", () => {{
          currentCat = category;
          renderTabs();
          renderGrid();
        }});
        tabs.append(button);
      }}
    }}

    function addLink(parent, url, label, style) {{
      if (!url) return;
      const link = element("a", "btn " + style, label);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      parent.append(link);
    }}

    function renderCard(item) {{
      const card = element("article", "card");
      const meta = element("div", "card-meta");
      meta.append(
        element("span", "cat-badge " + CAT_CLS.get(item.category), item.category),
        element("span", "", [item.date, item.type].filter(Boolean).join(" · "))
      );
      const points = element("ul", "points");
      for (const point of item.points) points.append(element("li", "", point));
      card.append(meta, element("div", "card-title", item.title), points);

      if (item.prompt) {{
        const box = element("div", "prompt-box");
        const heading = element("div", "prompt-head");
        const copy = element("button", "copy-btn", "复制提示词");
        copy.addEventListener("click", () => copyPrompt(item.prompt, copy));
        heading.append(element("span", "", "💡 收藏中的提示词"), copy);
        const prompt = element("div", "", item.prompt);
        prompt.style.whiteSpace = "pre-wrap";
        box.append(heading, prompt);
        card.append(box);
      }}

      const tools = element("div", "tools");
      for (const tool of item.tools) tools.append(element("span", "tool-pill", "✦ " + tool));
      if (item.short) tools.append(element("span", "short-pill", "简短文案·可看原片"));
      if (tools.childElementCount) card.append(tools);

      if (item.raw_desc) {{
        const details = element("details", "raw-desc");
        details.append(element("summary", "", "查看原始正文文案"), element("p", "", item.raw_desc));
        card.append(details);
      }}

      const actions = element("div", "actions");
      addLink(actions, item.extra_link, item.extra_label || "直达链接", "btn-ghost");
      addLink(actions, item.url, "打开原抖音 ↗", "btn-primary");
      if (actions.childElementCount) {{
        const footer = element("div", "card-footer");
        footer.append(actions);
        card.append(footer);
      }}
      return card;
    }}

    function renderGrid() {{
      const grid = document.getElementById("grid");
      const query = keyword.trim().toLowerCase();
      const filtered = ITEMS.filter(item => {{
        if (currentCat !== null && item.category !== currentCat) return false;
        if (onlyRich && !item.prompt && !item.extra_link) return false;
        return [item.title, item.category, ...item.points, ...item.tools, item.prompt, item.raw_desc]
          .join(" ").toLowerCase().includes(query);
      }});
      grid.replaceChildren();
      if (!filtered.length) {{
        grid.append(element("div", "empty", ITEMS.length ? "没有匹配的知识点" : "暂无收藏"));
        return;
      }}
      for (const item of filtered) grid.append(renderCard(item));
    }}
    document.getElementById("search").addEventListener("input", event => {{
      keyword = event.target.value;
      renderGrid();
    }});
    document.getElementById("promptFilter").addEventListener("click", event => {{
      onlyRich = !onlyRich;
      event.currentTarget.classList.toggle("active", onlyRich);
      renderGrid();
    }});
    renderTabs();
    renderGrid();
  </script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(os.path.abspath(html_path)), exist_ok=True)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_doc)
    return html_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build HTML dashboard and Obsidian Markdown notes.")
    parser.add_argument("--input", required=True, help="Curated favorites JSON file")
    parser.add_argument("--out-dir", required=True, help="Output directory")
    parser.add_argument("--title", default="AI & 设计学习知识看板", help="Dashboard title")
    parser.add_argument("--total-scanned", type=int, default=0, help="Original total favorites scanned")
    args = parser.parse_args()

    with open(args.input, "r", encoding="utf-8") as f:
        items = json.load(f)
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        parser.error("Curated JSON must be an array of objects")

    today = datetime.datetime.now().strftime("%Y-%m-%d")
    subtitle = (
        f"从最近 {args.total_scanned} 条抖音收藏中精选 {len(items)} 条学习干货"
        if args.total_scanned
        else f"共整理 {len(items)} 条学习干货"
    )

    html_path = build_html_dashboard(items, os.path.join(args.out_dir, "index.html"), today, args.title, subtitle)
    md_files = build_obsidian_notes(items, os.path.join(args.out_dir, "obsidian-notes"), today, args.total_scanned or None)
    print(json.dumps({"ok": True, "html": html_path, "markdown_count": len(md_files)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
