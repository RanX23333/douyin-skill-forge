#!/usr/bin/env python3
"""Build local interactive HTML learning dashboard and Obsidian Markdown notes from curated JSON."""

import argparse
import datetime
import json
import os
import re


def slugify_filename(name: str, idx: int) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff-]+", "", name)
    return f"{idx:02d}-{cleaned or '专题'}"


def build_obsidian_notes(items: list[dict], notes_dir: str, today: str, total_scanned: int | None) -> list[str]:
    os.makedirs(notes_dir, exist_ok=True)
    categories = list(dict.fromkeys(it["category"] for it in items))
    written: list[str] = []

    scan_note = (
        f"从最近 **{total_scanned} 条** 抖音收藏中筛选出 **{len(items)} 条** 学习干货"
        if total_scanned
        else f"共整理 **{len(items)} 条** 抖音学习收藏"
    )
    index_lines = [
        "---",
        "title: 抖音学习收藏知识库总览",
        f"updated: {today}",
        "source: douyin-skill-forge",
        "tags: [抖音收藏, AI学习, 知识库]",
        "---",
        "",
        "# 抖音学习收藏知识库总览",
        "",
        f"> {scan_note}，按 {len(categories)} 个专题归档。",
        "",
        "## 专题目录",
        "",
    ]

    for idx, cname in enumerate(categories, 1):
        fname = slugify_filename(cname, idx)
        c_items = [x for x in items if x["category"] == cname]
        index_lines.append(f"- [[{fname}|{cname}]]（{len(c_items)} 条）")

        lines = [
            "---",
            f"title: {cname}",
            f"updated: {today}",
            f"count: {len(c_items)}",
            "tags: [抖音收藏, 知识整理]",
            "---",
            "",
            f"# {cname}",
            "",
            f"返回 [[00-总览索引]] · 共 **{len(c_items)} 条** 收藏",
            "",
        ]
        for it in c_items:
            lines.append(f"## {it['title']}")
            meta = [
                f"日期：`{it.get('date', '')}`",
                f"形式：{it.get('type', '视频')}",
                f"[打开原抖音]({it.get('url', '')})",
            ]
            if it.get("extra_link"):
                meta.append(f"[{it.get('extra_label') or '相关链接'}]({it['extra_link']})")
            if it.get("short"):
                meta.append("⚠️ 正文较短，细节建议回看原片")
            lines.append(" · ".join(meta))
            if it.get("tools"):
                lines.append("")
                lines.append("**关键工具 / 概念**：" + " / ".join(f"`{t}`" for t in it["tools"]))
            lines.append("")
            lines.append("**核心知识点**：")
            for p in it.get("points") or []:
                lines.append(f"- {p}")
            if it.get("prompt"):
                lines.append("")
                lines.append("> [!tip] 可直接复制的提示词")
                lines.append(f"> {it['prompt']}")
            lines.append("")
            lines.append("**我的实操笔记**：")
            lines.append("- ")
            lines.append("")
            lines.append("---")
            lines.append("")

        out_md = os.path.join(notes_dir, f"{fname}.md")
        with open(out_md, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        written.append(out_md)

    index_path = os.path.join(notes_dir, "00-总览索引.md")
    with open(index_path, "w", encoding="utf-8") as f:
        f.write("\n".join(index_lines))
    written.insert(0, index_path)
    return written


def build_html_dashboard(items: list[dict], html_path: str, today: str, title: str, subtitle: str) -> str:
    categories = list(dict.fromkeys(it["category"] for it in items))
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
    const ITEMS = {json.dumps(items, ensure_ascii=False)};
    const CAT_CLS = {json.dumps(cat_cls_map, ensure_ascii=False)};
    let currentCat = "全部", keyword = "", onlyRich = false;
    const categories = ["全部", ...Object.keys(CAT_CLS)];
    const esc = s => (s || "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]));
    function copyPrompt(idx, btn) {{
      navigator.clipboard.writeText(ITEMS[idx].prompt).then(() => {{
        btn.textContent = "已复制 ✓"; setTimeout(() => btn.textContent = "复制提示词", 1500);
      }});
    }}
    function renderTabs() {{
      const el = document.getElementById("tabs");
      el.innerHTML = categories.map(cat => {{
        const count = cat === "全部" ? ITEMS.length : ITEMS.filter(i => i.category === cat).length;
        return `<button class="tab ${{cat === currentCat ? 'active' : ''}}" data-cat="${{esc(cat)}}">${{esc(cat)}} <span class="count">${{count}}</span></button>`;
      }}).join("");
      el.querySelectorAll(".tab").forEach(b => {{ b.onclick = () => {{ currentCat = b.dataset.cat; renderTabs(); renderGrid(); }}; }});
    }}
    function renderGrid() {{
      const grid = document.getElementById("grid");
      const q = keyword.trim().toLowerCase();
      const filtered = ITEMS.map((item, idx) => ({{ item, idx }})).filter(({{ item }}) => {{
        if (currentCat !== "全部" && item.category !== currentCat) return false;
        if (onlyRich && !item.prompt && !item.extra_link) return false;
        if (!q) return true;
        return [item.title, item.category, ...(item.points||[]), ...(item.tools||[]), item.prompt, item.raw_desc].join(" ").toLowerCase().includes(q);
      }});
      if (!filtered.length) {{ grid.innerHTML = `<div class="empty">没有匹配的知识点，换个关键词或取消筛选试试～</div>`; return; }}
      grid.innerHTML = filtered.map(({{ item, idx }}) => `
        <article class="card">
          <div class="card-meta">
            <span class="cat-badge ${{CAT_CLS[item.category] || 'c5'}}">${{esc(item.category)}}</span>
            <span>${{esc(item.date)}} · ${{esc(item.type || '视频')}}</span>
          </div>
          <div class="card-title">${{esc(item.title)}}</div>
          <ul class="points">${{(item.points||[]).map(p => `<li>${{esc(p)}}</li>`).join("")}}</ul>
          ${{item.prompt ? `<div class="prompt-box"><div class="prompt-head"><span>💡 可直接复制的提示词</span><button class="copy-btn" onclick="copyPrompt(${{idx}}, this)">复制提示词</button></div><div>${{esc(item.prompt)}}</div></div>` : ""}}
          <div class="tools">${{(item.tools||[]).map(t => `<span class="tool-pill">✦ ${{esc(t)}}</span>`).join("")}}${{item.short ? `<span class="short-pill">简短文案·可看原片</span>` : ""}}</div>
          ${{item.raw_desc ? `<details class="raw-desc"><summary>查看原始正文文案</summary><p>${{esc(item.raw_desc)}}</p></details>` : ""}}
          <div class="card-footer"><div class="actions">
            ${{item.extra_link ? `<a class="btn btn-ghost" href="${{esc(item.extra_link)}}" target="_blank" rel="noopener">${{esc(item.extra_label || "直达链接")}}</a>` : ""}}
            ${{item.url ? `<a class="btn btn-primary" href="${{esc(item.url)}}" target="_blank" rel="noopener">打开原抖音 ↗</a>` : ""}}
          </div></div>
        </article>`).join("");
    }}
    document.getElementById("search").addEventListener("input", e => {{ keyword = e.target.value; renderGrid(); }});
    document.getElementById("promptFilter").addEventListener("click", e => {{ onlyRich = !onlyRich; e.currentTarget.classList.toggle("active", onlyRich); renderGrid(); }});
    renderTabs(); renderGrid();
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
