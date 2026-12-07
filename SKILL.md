---
name: douyin-skill-forge
description: 基于官方 douyin-open-cli 拉取用户抖音收藏，自动过滤非学习杂项，筛选 AI、UI/网页设计与学习类干货，一键生成本地交互式学习看板、Obsidian Markdown 知识库，并将零散知识点蒸馏锻造成可执行的领域子 Skill（默认含 dy-ui-design、dy-vibe-coding、dy-prompt-craft）。当用户想整理抖音收藏、把收藏变成 AI 知识库或锻造个人专属 Skill 时使用。
---

# Douyin Skill Forge（抖音技能锻造器）

将用户吃灰的抖音收藏，通过**三阶段流水线**转化为：
1. **本地交互式学习看板（`index.html`）**
2. **Obsidian 兼容 Markdown 知识库（`obsidian-notes/`）**
3. **可被 AI Agent 自动调用的领域子 Skill（`~/.agents/skills/dy-*/SKILL.md`）**

## 前置依赖

- 依赖抖音开放平台官方 CLI：`douyin-open-cli`（若未安装，引导用户先按官方指南安装并完成 `douyin-open-cli auth login` 扫码授权）。
- 本 Skill 仅做**只读查询**，不会修改用户抖音账号的收藏夹分组或发布任何内容。

## 三阶段执行流程

### Stage 1：拉取与增量同步（Fetch & Sync）

1. 检查登录态：`douyin-open-cli auth status`。若未登录或过期，引导用户走官方扫码登录流程（先 `--begin` 展示二维码，用户确认后 `--complete`）。
2. 运行本 Skill 自带的拉取脚本（默认拉取最近 100 条，支持传入 `--state` 增量同步，避免重复抓取）：
   ```sh
   python3 scripts/fetch_favorites.py \
     --limit 100 \
     --output <workspace>/raw_favorites.json \
     --state <workspace>/sync_state.json
   ```
3. **诚实边界说明**：官方 `video text` 接口目前仅支持查询用户自己发布的视频，无法获取他人收藏视频的完整口播字幕；后续提炼严格基于真实返回的视频标题、完整正文文案（`desc`）和标签（`tags`），**严禁凭标题脑补不存在的细节**。

### Stage 2：筛选、提炼与双产物输出（Distill & Build）

1. **主题筛选**：默认只保留与 **AI、UI/网页设计、编程与 Agent 工作流、提示词写作、科研/面试学习、效率工具** 相关的条目，过滤娱乐、美食、美妆、游戏、生活杂项（若用户指定了自定义领域如摄影/剪辑，则按用户指定主题筛选）。
2. **结构化提炼**：为每条保留的收藏生成以下 JSON 字段并保存为 `<workspace>/curated.json`：
   - `id`, `date`, `type`, `category`, `title`, `url`, `raw_desc`
   - `points`: 1～4 条高密度核心知识点（只写正文里有据可查的干货）
   - `tools`: 提到的工具、开源项目、Skill 或专业概念数组
   - `prompt`: 若正文包含可直接复用的提示词，原样提取；否则留空
   - `extra_link` / `extra_label`: 若正文包含 GitHub 或工具网址，提取出来
   - `short`: 若正文过短（核心信息在口播中），设为 `true`，在看板中标出“简短文案·可看原片”
3. **一键生成看板与 Obsidian 笔记**：
   ```sh
   python3 scripts/build_outputs.py \
     --input <workspace>/curated.json \
     --out-dir <workspace> \
     --total-scanned 100
   ```

### Stage 3：锻造领域子 Skill（Forge Domain Skills）

阅读 `templates/sub-skill-template.md`，将提炼出的知识点蒸馏为**高密度、可直接执行**的领域子 Skill，默认产出以下 3 个（写入 `~/.agents/skills/<skill-name>/SKILL.md` 或用户指定目录）：

| 默认子 Skill 名称 | 覆盖主题 | 典型触发场景 |
| --- | --- | --- |
| `dy-ui-design` | AI 辅助 UI 与网页设计、动效、排版、交互规范 | 用户要求设计网页、落地页、仪表盘、侧边栏或优化界面审美时 |
| `dy-vibe-coding` | AI 编程、Agent 协作、上下文管理、防烂尾工作流 | 用户进行 Vibe Coding、拆解 PRD、配置 `AGENTS.md`/`CLAUDE.md` 时 |
| `dy-prompt-craft` | 提示词技巧、AI 去味写作、清晰表达指令 | 用户要求优化提示词、消除 AI 车轱辘话或防御性表达时 |

#### 锻造铁律（必须遵守）
- **严格瘦身**：每个子 Skill 控制在 **80～150 行**以内，只保留可执行规则、检查清单和精品 Prompt，绝不塞入原视频流水账，避免污染主 Agent 上下文。
- **增量进化而非覆盖**：若目标子 Skill 已存在，读取原有内容，将新收藏中的新规则/新工具去重合并，保留用户自己手写补充的条目，并在底部更新迭代记录。
- **隐私隔离**：不要在公开仓库提交用户的 `raw_favorites.json`、`curated.json`、`index.html` 或个人账号标识。
