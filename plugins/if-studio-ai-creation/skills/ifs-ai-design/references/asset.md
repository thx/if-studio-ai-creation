# 资产管理模块 — 历史画布 · 资产查询 · 产物落盘整理

> 定位：管理**非对话内容**——历史画布、历史资产和本地产物文件。对话本身属于 [chat.md](chat.md)。
> 跨会话的历史画布 / 资产查询一律走**连接器查询**（工具以会话内实时 schema（tools/list）为准）。连接器不可用或没有对应方法时，**如实告诉用户「功能尚未就绪」**——不打开平台页面代查，不编造数据。
> 轻量看一眼资产也可以由用户信息模块承接（[user.md](user.md)）。回看 / 续聊 / 落盘整理等深管理属于本模块。

## 数据来源（两层）

| 情况 | 来源 | 说明 |
|------|------|------|
| 本会话生成的 | 会话内台账（上下文里的 `canvas_id` / `session_id` / 本地产物路径） | 直接用。不查询。「改一改 / 继续」去 [chat.md](chat.md) 续聊 |
| 跨会话 / 不在台账里 | 连接器查询（工具以 tools/list 实时为准） | 没有对应查询方法 → **如实告诉用户功能尚未就绪**。不编造画布 / 资产清单。用户能给出画布链接或 ID 时，直接用 |
| 连接器不可用 | 先按 [exception.md](exception.md) 处理授权 / 链路问题 | 处置完回到本口径。仍然没有对应方法 → 功能尚未就绪 |

## 回看画布（找画布 / 回看 / 续聊）

1. **已有 `canvas_id` / `canvas_url`**（在台账或历史消息里）→ 直接用：要回看，按 [screen.md](screen.md) 打开**画布页**（画布页在外挂屏呈现范围内；地址按 screen.md「4. 地址来源」整形——丢掉 `sessionId`，在 `?` 后整段照抄标准后缀 `session_panel=0&left_panel=0&top_panel=0&top_actions=1&top_actions_dropdown=1&zawarudo_add_to_chat=0&zawarudo_lineage_editing=1&zawarudo_add_to_clipboard=1&title=if%20Studio%20%E8%AE%BE%E8%AE%A1%E4%B8%93%E5%AE%B6&from=codex`（由平台配置段注入；不要逐个重拼参数）。**打开之前，按 screen.md「1. 打开」先取授权链接**。同一张画布的标签已经打开时，只聚焦它；不要再开一次）。要「继续改」，在 chat.md 阶段 ① 续聊
2. **没有 ID** → 查 `ifs_canvas_list`（只有三个参数：`keyword` 按画布名或画布 id 模糊过滤，`limit` 默认 20 / 上限 100，`cursor` 是从 1 递增的页码；返回按更新时间降序，带 id / name / thumbnail / time / 详情链接）。命中就按步骤 1。**方法未挂载 → 如实告诉用户功能尚未就绪**，并向用户要画布链接或 ID（拿到就按步骤 1）。**不编造路由，不编造画布清单，也不打开资产库这类管理页去翻。** 注意它**不收 `canvas_id`**（它查的是列表，不是单张画布；要按 id 找，把 id 放进 `keyword`）。
3. 回看看到什么：画布页读取会话和产物（[screen.md](screen.md)「6. 页内读取与操作」）。对话里转述一份摘要加预览
4. 用户想「继续改」→ 从画布页或台账取会话 ID → [chat.md](chat.md) 阶段 ① 续聊模式。拿不到会话 ID，就**只带画布 ID 继续**（默认取该画布的最新会话，chat.md 阶段 ①）

## 资产查询（历史创作 / 历史上传）

- 经连接器查 `ifs_assets`（只有四个参数：`file_type`（`image` / `video` / `audio`），`source`（`ai` = 历史创作 / `user_upload` = 历史上传），`limit`，`cursor`——**不收 `canvas_id`**。返回的每一项已经带 `url` / `thumbnail_url` / `canvas_id` / `canvas_name` / `canvas_url`，所以画布归属从字段里读。默认窗口是**大约近 7 天**（实际窗口是返回的 `range.start` / `end`）。`total` / `has_more` 决定翻页）
- 本会话产物直接从台账报（本地产物路径）。不查询
- 已有资产的**导出**：连接器没有导出工具 → 需要落盘时，把 `ifs_assets` 返回的 `url` 下载到用户点名的目录。用户也可以自己去 IFS 平台资产库下载（助手不代开管理页，不代下载，不编造下载地址）

## 项目与分组查询

连接器**没有项目查询工具**（画布不挂在 projectId 上）。CLI 侧用 `ifs mcp tools --json` 实时核对，同样没有 → 用户问「我有哪些项目 / 项目里有什么」时，**如实告诉他们「项目查询功能尚未就绪」**。不编造项目分组。以后 tools/list 出现项目查询工具，就直接用。

## 产物落盘与整理（本会话产物）

- **默认落盘。不要等用户来要。** **本轮新生成的产物**，凡是 done 返回的（图片、视频、音频、文本资产、未知类型的其他资产，以及其他 `media[]` 结果）全部进入**工作区 `outputs/`**——`mkdir -p <workspace absolute path>/outputs`。文件名跟 `media[].url` 的资源名（文本资产取 `media[].name` / `media[].title`；没有就按内容类型命名，如 `笔记正文.md`；其他资产取 `media[].name` / `media[].id`；没有就用 `素材_<index>.json`）。重名就加序号。不覆盖。用户明确点了另一个目录，就用用户的。没点，就用 `outputs/`。不要再问。
- **只落盘新资产。原始资产不回流到本地磁盘。** `media[]` 里与用户上传资产或画布输入原图 / 原视频同源的项（同一个 URL、同一个资源名，或本轮被当作参考的原件）**不下载**——用户本地已经有，再下载等于把原始资产重新导进来。分不清时，只保存本轮 `message` 点名的结果。宁可少存，不要多存。
- **没有工作区的会话**：用 `pwd` 的当前目录当根，保存到 `<that directory>/outputs/`。宿主为会话临时打开的目录（路径里含点前缀宿主目录，如 `/.codexwork/workspace/` 或 `/.codex/`；实测，**`outputs/` 和 `uploads/` 已经预创建**）也按这条规则。**不要随便写进家目录，也不要自己另造一个位置。** 交付时说清楚「这是本会话的工作目录，不在你的项目里」，并问一次要不要复制一套到用户点名的目录（用户说不要，就留着；不删除、不清空、不挪走）。
- 连接器侧：poll done 返回 `media[].url`（图像 / 视频 / 音频）或 `media[].content` / `media[].text`（文本资产）。有 URL 的用 Bash 下载保存（`curl -L -o <workspace>/outputs/<filename> <url>`）。文本资产用 Bash 写成 `.md` 文件（`cat <<'EOF' > <workspace>/outputs/<filename>.md` 或 `printf`）。文本原样保存。不截断。不改写。
- CLI 降级侧：优先的 MCP 直通（`ifs mcp call ifs_canvas_poll`）与连接器一致——done 返回 `media[].url` 或文本内容，落盘同样用 Bash 下载 / 写入。只有原生命令便利层的 `canvas poll/run --save-dir` 会自动保存，结果在 `downloaded[].local_path`。`--save-dir` 传工作区内的绝对路径（建议 `<workspace>/outputs`；相对路径以 CLI 进程 cwd 为基准，容易丢）。
- 用户要「整理进某个目录」→ 用 Bash 把已经在磁盘上的文件复制过去。目标目录必须由用户明确给出。没点名，文件就留在 `outputs/`。
- 重复下载去重：同一个文件可能因为重试落盘两次。用 shasum 比较，留一份。
- 复核 / 补上漏掉的落盘：再 poll 一次原会话，把缺的 `media[].url` 下载进 `outputs/`（chat.md 阶段 ⑤）。
- **落盘之后必须把位置报回去**：回复里给出文件链接和它所在的目录（Markdown 指向绝对路径，再加上一句「已落盘在 `<directory>`」）。不要只说「已保存」。
- **文本资产**（画布返回的文本类产物，如笔记正文、文案、脚本）：怎么认——`media[]` 里 `type` 为 `text` 的项，或没有 `url` 但带 `content` / `text` 的项，或 done 返回的独立文本产物字段（以实际返回结构为准）。保存成 `.md` 文件（文件名取 `media[].name` / `media[].title`；没有就按内容类型命名）。文本原样保存。不截断、不改写、不加额外格式。对话里的呈现：**把文本资产的全文直接展示在对话里**（和图像 / 视频不同，文本可以直接渲染），同时给出已保存的文件链接和所在目录。
- **其他资产（通用对象兜底）**（不是图像 / 视频 / 音频 / 文本的任何其他产物，如 3D 模型文件、SVG、文档，或以后新增的未知类型）：怎么认——`media[]` 里不属于上面图像 / 视频 / 音频 / 文本情形的项（不是图像 / 视频 / 音频类型，没有 text / content，或 `type` 是认不出的值，如 `model`、`document`、`file`、`3d`）。保存按资产实际形态分两条：
  - 有 `url` 字段（如 .glb / .obj / .fbx 模型文件、.pdf 文档）：用 Bash 下载原文件（`curl -L -o`）。文件名跟 URL 资源名（保留原扩展名）。重名就加序号。不覆盖。
  - 没有 `url`，但是结构化数据（如一个纯 JSON 对象，或结构未知的新类型）：把该项整体序列化成 JSON，写成 `.json` 文件（文件名取 `media[].name` / `media[].title` / `media[].id`；没有就命名为 `素材_<index>.json`；**每个字段都保持完整。不删除、不改写、不截断**）。
  对话里的呈现：给出已保存的文件链接和所在目录，再加上一句关于资产类型和关键信息的摘要（如「3D 模型文件，已落盘为 `outputs/model.glb`」或「PDF 文档，已落盘为 `outputs/report.pdf`」）。
- **视频 / 音频**：对话渲染面板的 CSP 禁止媒体，所以视频和音频在对话里播不出来（chat.md 阶段 ⑤「视频为什么不能在对话内播」）。落盘的本地文件是唯一能播放的交付物。拉起系统播放器（macOS `open "<local path>"`，Windows `start "" "<local path>"`，Linux `xdg-open "<local path>"`；每个任务只拉起一次；用户说「不要自动打开」就跳过）。用户问「文件在哪」→ macOS `open -R "<local path>"`（在 Finder 里选中），Windows `explorer /select,"<local path>"`，Linux `xdg-open "<directory>"`。**图像**：端内先把文件同步到本地，确认写完，再在对话里嵌一张 Markdown 图片，源是**本地绝对路径**。文件还没落地不要先发预览。不要嵌远程 `media[].url` 或 `agi.alicdn.com`，聊天客户端不加载这类 CDN，会显示成灰色或空白占位；含中文的本地路径可以显示。已保存的文件就是交付物。不要把 `data:` 载荷贴进回复。

## 典型组合

- 「找我以前生成的那张海报」→ 不在台账里 → `ifs_canvas_list`（用 `keyword` 找画布）→ 打开画布页回看或续聊
- 「上周五那张图在哪」→ `ifs_assets`（近 7 天，`file_type=image`）→ 按时间和画布名对上 → 给出 `url` 或画布页
- 「我上传过哪些资产」→ `ifs_assets`（`source=user_upload`）
- 「把上一批图保存到 ./exports」→ 本会话产物用 Bash 直接复制；已有资产没有导出工具 → 把 `ifs_assets` 返回的 `url` 下载到点名的目录（不打开平台管理页，不编造地址）
- 「这张画布里有什么」→ 有画布 ID → 读画布页（[screen.md](screen.md)）→ 转述资产清单加会话摘要；没有 ID → 查 `ifs_canvas_list` 或请用户提供一个
