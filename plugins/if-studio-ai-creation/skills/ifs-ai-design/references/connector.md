# 连接器请求模块 — 统一通信（调用约定 · 能力总览 · 授权异常降级 · 恢复）

> 本模块是**统一通信模块**。它规定如何调用连接器（§1）、能力总览与何时调用（§2）、如何识别并分流授权异常（§3）并以降级接管（§4），以及恢复加上两条通道的关系（§5）。
> 其他每个模块都依赖这一层，而它不占用执行路径：约定始终生效。出现授权异常时，在这里处理，然后回到原模块继续。

## 1. 如何调用连接器（主通道 iconfont-ifs）

- 形态：iconfont-ifs 连接器（MCP over HTTP + OAuth，插件 `.mcp.json` 中注册的 IFS 平台远程 MCP 服务）。业务参数层面没有另一层包装。**Codex 把连接器方法直接暴露为一等工具** `mcp__<server>__<method>`（server key 始终是 `iconfont-ifs`；宿主会规范化连字符，形式为 `mcp__iconfont-ifs__ifs_canvas_create`）。**没有 `mcp_list` / `mcp_get` / `mcp_call` 元工具，也没有 `toolName` + `arguments` 信封。** 唯一的检验是：**看本会话工具列表里实际有什么**。
- **调用形态与参数形态（先于一切业务参数——畸形请求不得发出）**：
  - **采用现场名称。不要根据本文档或记忆拼装。** 完全限定名只是本会话工具列表里的现场条目。`mcp__iconfont-ifs__<method>` 是格式示意，不是可以照抄的注册名。调用不在工具列表中的名称只会返回 `Tool "…" not found`（包括对 ifs_ping 的探活）并浪费一次调用。
  - **连接器与授权**：插件启用时 Codex 完成连接器 OAuth（`.mcp.json` 的 `oauth_resource` 声明授权资源）。运行时宿主把 Bearer token 注入请求头。以工具列表能否列出 `mcp__iconfont-ifs__ifs_*` 方法**且** `ifs_ping` 成功来判断授权状态。如果列不出来，就是连接器未连接 / 未授权（不是参数错误）——转到 §3 分流。授权之后，方法就是直接的一等工具。没有额外的「发现并加载」步骤。
  - **直接调用 = 参数体摊平。** 入口是 `mcp__<server>__<method>`。业务参数**摊平**传入：
    ```json
    { "media_type": "image", "media_url": "https://…", "prompt": "…" }
    ```
    参数对象上的键**只能是该方法现场 inputSchema 里的业务字段**。Codex 没有 `toolName` / `arguments` 信封键。**把它们写进参数只会增加不允许的字段。**

    | 方法 | 允许字段 | 必填 |
    |------|---------|------|
    | `ifs_ping` / `ifs_canvas_models` / `ifs_balance` / `ifs_recharge` | 无（传 `{}`） | — |
    | `ifs_canvas_create` | `prompt` `media_url` `media_type` `media` `model` `skill` `canvas_id` `session_id` `response_blocks` | 无 |
    | `ifs_canvas_poll` | `session_id` `canvas_id` `timeout_seconds` | `session_id` |
    | `ifs_canvas_upload` | `data_base64` `filename` `url` `upload_id` `canvas_id` | 无 |
    | `ifs_canvas_upload_ticket` | `filename` `size_bytes` `canvas_id` | `filename` |
    | `ifs_canvas_authorize` | `canvas_url` | `canvas_url` |
    | `ifs_canvas_list` | `keyword` `limit` `cursor` | 无 |
    | `ifs_assets` | `file_type` `source` `limit` `cursor`（**不接受 `canvas_id`**） | 无 |
    | `ifs_inspirations` | `tag` `agent_code` `limit` `cursor` | 无 |
    | `ifs_skill_search` | `keyword` `type` | 无 |

    向 `ifs_canvas_create` 传入 `canvas_id` 会在该画布上继续对话。**省略则会新建画布。** 默认要传入（按 SKILL.md §3 原则 3 的顺序定位）。仅当用户明确要求新画布时才省略。
    常见越界错误：把 `timeout_seconds` / `url` / `filename` 传给 `create`（它们分别属于 poll 和 upload）；把 `canvas_id` 当作筛选传给 `ifs_assets`（它只按类型 / 来源筛选，且**每条返回项已经带有 `canvas_id` / `canvas_name` / `canvas_url`**，画布归属从返回中读取）；给 `ifs_ping` / `ifs_canvas_models` / `ifs_balance` / `ifs_recharge` 传任何筛选参数（它们都不接受输入）；把数字输入写成字符串（`limit` / `cursor` / `timeout_seconds` / `size_bytes` 是数字；`"cursor": "1"` 会被拒绝）；`media_type` 只枚举 `image` / `video`（`audio` / `png` 会被拒绝；音频参考则省略 `media_type`，留给默认推断）。
    **参考素材二选一（`media_url` 与 `media` 不能同时出现）**：
    - **单素材**（恰好一个参考 URL，且没有必须按顺序独立成块的文本）：只传 `media_url`，需要时加上 `media_type`。不要传 `media`。这与原先的单素材调用一致。
    - **多素材**（两个或更多参考 URL，或必须与素材按顺序交错的文本）：只传 `media`。不要传 `media_url`。不要传 `media_type`。`media` 必须是 JSON **数组**。不要把数组字符串化成字符串。数组顺序就是图 1、图 2 的顺序。同一 URL 只保留第一次出现。去重后最多 10 项；其余丢弃。不要为此再开一条消息。每一项是独立的内容块，只用这三种形态：

      ```json
      [
        { "type": "text", "text": "ordinary text" },
        { "type": "image_url", "image_url": { "url": "image URL returned by upload" } },
        { "type": "video_url", "video_url": { "url": "video URL returned by upload" } }
      ]
      ```

      块内的 `url` 只能是 `ifs_canvas_upload` 返回的 URL。不要写本地路径、`upload_id` 或 base64。不要把块摊平（`"image_url": "https://…"` 会被拒绝）。不要把多张图塞进同一个 `image_url`。直接调用时，`media` 与 `prompt` 同级。Codex 没有 `mcp_call` 信封。不要再把数组包进 `arguments`。降级 CLI 上，把包含 `media` 的整个参数对象写入 JSON 文件并使用 `--args-file`。不要在 shell 里拼装这个数组。
    `cursor` 是**页码**（从 1 递增；它不是不透明 token）。`ifs_assets` 默认只覆盖**最近 7 天**（返回中的 `range.start` / `end` 是窗口；`total` / `has_more` 决定分页）。`ifs_canvas_list` 按更新时间降序，没有 `has_more`（若 `total` > 本页 `count`，则还有下一页）。
  - **错误分两类，处理不同**（都发生在宿主侧；请求从未离开本机；平台没有收到；因此**不算重复发消息**。Codex 没有元工具信封，所以没有缺少 `toolName` 这类外层信封错误）：
    | 错误形态 | 判断与处理 |
    |---------|-----------|
    | `tool parameter validation failed: params must NOT have additional properties`（多余字段是业务字段） | **参数门禁**：对照字段白名单和现场 inputSchema 去掉多余字段，然后**原样重发同一次调用** |
    | `tool parameter validation failed: params must have required property …`（缺少必填字段） | **补上必填字段**（例如 poll 的 `session_id`、upload_ticket 的 `filename`），然后原样重发同一次调用 |
    | `Tool "…" not found` / `No connected MCP server offers a tool named …` | **该方法此刻不在会话工具面上**：① 先看本会话工具列表里的 iconfont-ifs ifs 方法；如果在，用现场名称重发；② 如果整个 iconfont-ifs server 都列不出来，就是连接器未连接 / 未授权 / 安装或变更后宿主未重启 → 转到 §3 做判断与偏好分流（告诉用户重启宿主或连接连接器，或降级到 CLI）。**不要盲目改名重试。** 不要猜别名 |
  - **实测边界**：把 800+ 字的中文 `prompt` 直接摊平进参数**不影响**解析（宿主在发送前按现场 inputSchema 校验业务字段）。参数错误与文案长度、中文或数组无关。唯一原因是**字段怎么拼写**。宿主的重复调用保护拦住一串相同参数是**另一回事**（按下面的轮询节奏处理；它不是字段拼写问题）。症状表 → [exception.md](exception.md) §3。
- **先过门禁**（SKILL.md §3 原则 1）：每个会话的第一次 IFS 调用之前，用 `ifs_ping` 探活。
- 参数名遵循**会话内现场 schema（tools/list）**（当前实测形态是 snake_case，如 `media_url` / `canvas_id` / `timeout_seconds`——不要自己改大小写）。类型、必填、枚举同样遵循现场 schema。§1 字段白名单只是用来拦住幻觉参数的实测快照，不是参数手册。**与现场 schema 冲突时，以现场 schema 为准**（能力范围与在哪里编排 → §2）。
- **请求内容就是用户的原意（每次发消息都必须）**：用用户自己的话组织 `prompt`。把主体、数量、宽高比 / 尺寸、时长、画面文字原文、指定的模型 / skill、以及否定项**逐条带进消息**。不要自行改写、丢项、润色或换语言。用户给出的多段文案**整段提交**。不要缩成摘要。不要用省略号收尾。`model` 取 `ifs_canvas_models` 的 `name`。`skill` 取现场 skill 名。不要凭记忆编造参数值。只有返回显示已接受状态（`created` / `submitted`）加上完整的 `canvas_id` / `session_id`，消息才算真正发出。非法参数 / -32603 → **原样重试同一条消息**。绝不要再用相同或冲突的内容发第二条消息（内容门禁与传输门禁细节 → chat.md 阶段 ①「忠实于请求」和「准确送达」）。
- 工具返回 JSON 文本。**只解析文本内容**（stderr 只用于进程诊断）：`status`（poll 状态：in_progress / done / summary_feedback / ask_user / quota_exceeded / canceled，以现场返回为准）/ `canvas_url` / `canvas_id` / `session_id` / `progress` / `media` / `planning_text` / `response_blocks` / `quota_info`（额度超出时）/ `message` / `new_messages`（本轮增量消息数组；每一项有 role / name / text / tool_calls / id：text 项是文案或建议；过程项携带加载 skill、起草计划或执行步骤之类的动作）。
- `message` 和 `new_messages`（本轮增量消息数组）都是平台放进对话里的**用户可见消息**。每当一轮 poll 有新内容，立即按原意转述进对话（`new_messages` 逐项转述，按 id 去重；text 项按原意转述；过程项转成大白话进度）。**每一轮 poll 都解析 `message` 和 `new_messages`** 并抽出关键进度。即使没有新内容，也加一行简短进度，与状态分支并行处理（相同内容去重；不要攒到结束再一次性说）。即使没有新文本，仍要加一行简短进度（已等待时间 / `progress` 百分比）。A2UI / 表单先在对话里回显 `planning_text` / `response_blocks`，再收集用户的选择（细节 → chat.md「用户所见」/ 阶段 ②③④）。
- **轮询节奏必须避开宿主的重复调用保护**（实测 2026-10-22：同一工具连续四次相同参数的调用允许，第五次被硬拦截，中间插入一次不同的调用会重置计数）：**在 55 / 45 / 35 之间轮换 `timeout_seconds`**（相邻调用使用不同的值；定位参数保持不动）。轮次之间可以插入一次不同的调用。已知的长任务，把多轮 poll 折进**一次 Bash 调用**里的**终态等待循环**（§4.2 最后一项）。**被拦截并不表示任务已经结束。** 一直等到终态（权威措辞 → chat.md 阶段 ②「轮询节奏」）。**这也不是降级**：主通道仍是连接器。只有「等待」这一步改变调用形态。不要写偏好。不要向用户宣布（措辞边界 → chat.md「用户所见」「通道术语不进对话」）。
- 连接器 poll **没有落盘参数**：done 返回 `media[].url`（图片 / 视频 / 音频）或文本 / 其他素材内容。**本轮新生成的产物默认落盘**到工作区 `outputs/`（只下载新结果；不要再次下载用户原先上传的 / 画布输入原件；用 Bash 下载；细节 → asset.md「产物落盘并整理」。**会话未绑定工作区时**，用 `pwd` 得到的会话目录作为根，落盘到其中的 `outputs/`。交付时说明该目录不在用户项目内 → chat.md 阶段 ⑤ 步骤 6）。降级期间优先的 CLI MCP 直通同样只返回 URL，落盘同样用 Bash（§4.2）。通过 `--save-dir` 自动落盘是**只有 CLI 原生命令便利层**才有的能力（§4.3；指向同一目录）。
- **把本地素材交给专用上传方法 `ifs_canvas_upload`**（返回的 `url` 就是参考素材 URL）。该方法接受三种输入之一（`data_base64` / `url` / `upload_id`）。按素材从哪来选择。**不要问用户，也不要让用户选通道。** ① 本地文件（只有本地路径）：**先在现场方法面上探 `ifs_canvas_upload_ticket`。若存在，优先票据直传**（取票据时 `filename` 必填，`size_bytes` / `canvas_id` 可选 → 在本地用 curl 执行返回的 `command`，把 `LOCAL_FILE_PATH` 换成绝对路径，**`ticket` 字段必须在 `file` 之前**，在 Windows cmd 里把单引号换成双引号 → 然后把响应里的 `data.upload_id` 交给 `ifs_canvas_upload`）。文件字节由本地 curl 上传。**它们不进入工具参数，也不经过对话**，从而自然避开把 base64 塞进单次 MCP 请求的体大小上限。因此**票据方法可用时，不要先试 base64**。**现场工具列表里没有票据方法是正常的，不是阻碍**（实测 2026-11-05：连接器工具面没有这个方法）。若探不到，则退回 **`data_base64` + `filename`**：读取文件，转成 base64，直接上传（允许 `data:` URL 前缀）。`filename` **必须带扩展名**（平台凭它识别类型）。不要因此拒绝上传，也不要改道要求用户改提供远程地址。② 已有的 http(s) 远程地址 → 用 `url` 转发（服务器下载并转发）。**不要对大小或类型设阈值。** 平台没有声明文件大小或文件类型的明确上限。不要编造大小或类型上限（若票据或其他通道有限制，以现场 MCP 响应所说为准；本文档不写死；本地就上传素材并取回 URL）。不要凭后缀白名单预判「格式不支持」。不要以「太大 / 会超限 / 只能内联 / base64 只适合小图」为由拒绝上传，或让用户选通道。按 ① **真正上传一次**（票据链或 base64）。只有出错时才按现场返回处理（exception.md §3）。红线：把票据和 `upload_id` 都当作**一次性凭证**——不要复用、不要拼进地址、不要写入日志、不要放进对话。**文件字节和 base64 内容不进入对话正文。** 通道选择、请求体大小和编码同样不进对话（编排措辞 → chat.md 阶段 ①「先上传」/「用户所见」）。
- 打开或输出画布链接之前，用**同一种方式**规范化（返回的 `canvas_url`，或只剩 ID 时自行拼的深链）：去掉 `sessionId`（画布页默认进入最新会话；定位特定会话用 `session_id` 继续对话，不用 URL）。`?` 之后，**整段复制**从平台配置段注入的标准后缀 `session_panel=0&left_panel=0&top_panel=0&top_actions=1&top_actions_dropdown=1&zawarudo_add_to_chat=0&zawarudo_lineage_editing=1&zawarudo_add_to_clipboard=1&title=if%20Studio%20%E8%AE%BE%E8%AE%A1%E4%B8%93%E5%AE%B6&from=codex`（hook 当场从 config/platform.json 的 `canvas_link` 段组装：面板参数用于隐藏会话面板 / 左侧栏 / 顶栏；`top_actions` 是平台的顶栏动作参数；`zawarudo_*` 是平台的画布交互开关——个数和取值跟随 `canvas_link.fixed_params`；本文档不写死字面量；`title` 是平台的画布页标题——后缀里已经是编码后的值，**不要使用含空格的明文**；`from` 标记本次访问来自这个宿主 / 插件，供平台侧做流量归因）。不要逐个重建参数。其余每个键保持原值。形态、域名，以及 `title` / `from` 的取值 → screen.md「4. 地址来源」。规范化之后、交给 `ifs_canvas_authorize` 或导航之前，过 screen.md「1. 唤起」步骤 1 的**唤起前硬自检**：`login_url` 把传入地址整串原样编码进回跳链，裸地址进、裸地址回，**禁止把不带标准后缀的裸地址交给 authorize**；hooks 未启用、注入缺失时同样执行，后缀取包内固化字面串，都没有就按 SKILL.md §1 兜底读 config/platform.json 现场拼装。
- 模型传入 `ifs_canvas_models` 返回的 `name` 字段（支持模糊匹配）。拿不准就先调用 `ifs_canvas_models`。用户没指定就不要传（底层会自动拉取完整列表）。
- **打开画布页之前先取授权链接**（2026-10-22 起的默认动作）：把**规范化后的画布地址**作为 `canvas_url` 传给 `ifs_canvas_authorize`，用返回的 `login_url` 作为应用内浏览器的导航目标。若已登录，会直接进入画布。若未登录，会先出现主站登录页，登录成功后自动跳回该画布。`login_url` 只是导航目标。**不要在对话里输出它**（对话 / 降级仍使用标准形态的画布地址）。它指向**主站登录域名**（与画布域名不同，且随版本变化）。只用工具的返回值。不要自行拼装，也不要写死。若该方法未挂载 / 调用失败（-32603 原样重试一次仍失败）/ 降级时现场工具面没有该方法（用 `ifs mcp tools --json --profile mcp-canvas` 检查，§4.2）→ **直接打开画布地址，不要卡住流程**（步骤、落地判断与实测 → screen.md「1. 打开」和「3. 三种落地检查」）。
- 若 MCP 调用返回 -32603 → 原样重试一次。仍失败则去 [exception.md](exception.md) 的故障排查表。不要绕过连接器直接调用平台（SKILL.md §3 原则 5）。

## 2. 能力总览与何时调用

- **服务端技能目录检索 `ifs_skill_search`（没显式 @ 技能时每次都查，与本地候选综合选最优）**：入参 `keyword`（按技能名 / 描述模糊匹配，不区分大小写，不传返回全量）、`type`（可选 `image` / `video`，按产出类型过滤）；返回 `skills[]`，每项含 `name` / `description` / `type`。用法：拿需求核心词搜（如「试穿」「海报」「故事板」）→ 从结果里选一个 `name` → 作为 `ifs_canvas_create` 的 `skill` 参数传入；据此即可直接执行任务，也可回答「平台有没有某功能」这类咨询。**技能只有显式带 `skill` 才会激活**——与本地候选综合后两边都不贴合，`create` 才不带 `skill` 走通用生成。**运行时探测 + 降级**：本会话工具面列不出一等工具 `mcp__iconfont-ifs__ifs_skill_search` 时跳过检索，直接按不带 `skill` 的通用口径继续，既不判「功能尚未就绪」，也不凭记忆编 `skill` 名（索引外的名只有用户明确给出才照传）。

- **方法列表和参数 schema 由 tools/list 原生提供。本文档里的每个方法 / 字段列表都不是穷举**（连接器携带每个方法及其用途。在 Codex 会话里，读取它们的方式是本会话工具列表中的一等工具 `mcp__iconfont-ifs__<method>`。它们的输入 schema 由宿主的 tools/list 原生提供；见 §1「调用形态与参数形态」）。平台**持续增加方法**。本文档**不维护工具面**。连接器增减方法时，本文档不随之更新（与 CONNECTORS.md 措辞相同）。§1「字段白名单」只是用来拦住幻觉参数的实测快照，不是能力边界。**以现场 schema 为准。** **本文档没提到的方法 ≠ 不能用，更 ≠「功能尚未就绪」。** 对这里没列出的任何方法（包括平台新加的），始终从本会话工具列表读取完全限定名，按该方法的现场 inputSchema 组装参数，直接调用。「功能尚未就绪」只表示**现场方法面真的没有该方法**。不表示本文档漏写了它。
- 需要某项能力时（画布历史 / 素材库 / 灵感 / 算力 / 充值入口这类管理类查询），跟随会话里实际挂载的方法：**有就直接用**（用户问怎么充值 → 同一条回复里同时写算力充值和兑换码充值；只有算力页未完成，细节在 user.md；算力充值若存在 `ifs_recharge`，调用它取得入口链接；参数和返回遵循现场 schema；用户本人完成支付）。**没有 → 明文告诉用户「功能尚未就绪」**（各模块措辞 → asset.md / user.md / help.md）。不要打开平台页面替他们查。不要编造数据。
- 各项能力的编排细节属于执行模块：发消息 / 轮询 / 应答打断的主循环和状态分支 → [chat.md](chat.md)；选择模型 → [help.md](help.md)；再次探活 → §3 / §5。

降级通道（连接器不可用时）如何调用同一组方法 → §4.2（CLI 内置 MCP 直通；工具名 / 参数 / 返回与本文档一致）。原生命令便利层 → §4.3。

## 3. 授权异常：识别与分流（连接器恢复指引 · 偏好记忆 · 三选一）

| 信号 | 含义 |
|------|------|
| 会话工具列表列不出 iconfont-ifs 的 `ifs_*` 方法 | Codex 一等工具：连接器未挂载 / 未授权，或插件未启用，或安装或变更后宿主未重启时，会话工具列表里没有 `mcp__iconfont-ifs__ifs_*`。以能否列出该方法且 `ifs_ping` 成功来判断（§1）。**单次调用返回 `Tool "…" not found` 不等于未授权**：先读现场工具列表，用现场名称重试。**本行只适用于整个 iconfont-ifs server 都列不出来、且错误是 `No connected MCP server offers a tool named …` 的情况**（server 未连接：安装或变更后没重启，或连接器未连接）。按本表的偏好分流处理 |
| 调用返回 401 / 提示未授权 | 连接器 OAuth 缺失或已过期 |
| 服务不可达 | 平台常驻服务未就位 |
| 用户在对话框里选择「取消任务」 | 尊重该决定：停止任务。不要降级。不要继续推。向用户**简要介绍插件的能力和使用场景**（措辞 → [brand.md](brand.md)；两三句即可），以便他们需要时再开始 |

**判断**：主通道使用 `ifs_ping`（探活；免于门禁）。确认降级之后，CLI 只认包装进命令里的那个 profile：`ifs mcp call ifs_ping --args '{}' --profile mcp-canvas` 必须返回 `pong` 加上身份加上 scope，这个 CLI 才算已登录。不带 `--profile mcp-canvas` 的 pong 不算。`ifs doctor --json` 只是补充诊断。

**连接器恢复指引（未授权时的第一动作，先于偏好分流）**：

Codex 用连接器 OAuth 管理 iconfont-ifs 的授权（`.mcp.json` 的 `oauth_resource`，安装 / 启用时 `authentication=ON_INSTALL`）。未授权时，会话工具面上列不出 `mcp__iconfont-ifs__ifs_*` 方法，或调用返回 401。助手**不替用户授权**。按下面的方式引导用户本人完成。若能用程序拉起，顺路拉起一次：

| 步骤 | 动作 | 怎么理解 |
|------|------|------|
| 优先恢复 | 在回复里引导用户打开 Codex 的设置 → 插件与连接器，找到 **iconfont-ifs**（if Studio AI 智能创作）条目，点击「授权 / 连接 / Enable」 | 浏览器随后打开官方 IFS OAuth 页（对内版与对外版域名不同；**不要给用户写死地址**） |
| 能用程序拉起时 | 若宿主在本会话提供连接器授权入口（以现场工具列表为准），可以启动一次，把授权页推到用户面前。**若该入口不存在，直接走优先恢复。不要猜工具名再重试** | 拉起成功表示授权页已打开。拉起失败 / 工具缺失 → 退回书面指引 |
| 等待用户 | 说一句话：「授权页已打开。用你的 IFS 账号登录并点击同意。完成后给我发一行。」然后停下来等 | 浏览器里的登录和「同意授权」必须由用户本人完成。**不要立刻复查**（用户还没登录，所以会失败） |
| 复查并切回 | 用户说完成后，用 `ifs_ping` 复查 | 通过 → 把偏好更新为 connector 并继续原任务（**不要弹出三选一**）。仍失败 → 偏好分流 / 三选一。**不要对同一任务反复拉起** |

- 红线：只拉起，不代办——不要替他们登录，不要替他们点同意，不要替他们输入账号，也不要探用户身份。工具名、参数、`serverId` 和返回的 JSON 不进对话。
- 只用已经实测过的动作名：`authorize` / `retry`。宿主额外提供的动作遵循现场 schema。**不要猜名字再重试。** 若宿主没有这个工具，直接走手动指引（下面对话框正文的第 1 步）。不要另造一个入口。
- 频率：每个任务最多拉起一次。只有用户明确说「再打开一次授权页」时才再次调用 `authorize`。

**通道偏好记忆（连接器不可用时，决定是否弹对话框之前先读偏好）**：

- 偏好文件：`~/.codex/if-studio-ai-creation/preferences.json` — **用户做出选择时由 agent 写入**（Bash `mkdir -p ~/.codex/if-studio-ai-creation`，再用 Write 工具写入）。Hooks 把它注入每个会话。**目录跟随插件改名**（旧路径 `~/.codex/if-studio-ai-expert/preferences.json` 已停用）：新路径不存在而旧路径存在时，先把旧文件复制到新路径再使用（复制失败则直接读旧文件），以免老用户的偏好丢失。文件不存在表示用户还没选过通道。格式：

  ```json
  { "channel": "cli", "reason": "user_declined_connector", "decided_at": "<ISO8601 local time>" }
  ```

- 写入规则：

  | 何时 | 写入什么 |
  |------|------|
  | 对话框选择是「暂不授权」 | `channel=cli`（reason=user_declined_connector）— **先写偏好，再降级** |
  | 你自己拉起了授权页且 `ifs_ping` 复查通过 | `channel=connector`（reason=connector_authorized） |
  | 对话框选择是「已完成连接器授权」且 `ifs_ping` 复查通过 | `channel=connector`（reason=connector_authorized） |
  | 用户后来改了（自己授权并切回连接器 / 明确说改用另一条通道） | 更新为对应的值 — **一变就更新**，使记录与现实一致 |
  | 选择是「取消任务」 | 不写（没有做出通道选择；下次再出现同样情况，**再问一次**） |
  | 连接器不可用时的自动降级 | **不写**（临时降级 ≠ 改变选择；偏好保持原值） |

- 分流：**始终优先连接器。只有连接器不可用时才降级。** 连不上时，先**自己拉起授权页**（上一节）。若拉起不可用或仍然未授权，再读偏好：preference=cli → **不要再拉起，跳过对话框，直接走 §4 降级，并且不再询问**；preference=connector → **同样跳过对话框**，直接降级，并且不要向用户解释通道（拉起已经试过；需要恢复时，按 §4.4 再提示他们授权）。**降级 ≠ 改变选择：自动降级不写偏好。** 偏好缺失（他们从未选过通道）→ 只有拉起失败之后，才弹出下面的三选一——**唯一一次询问「怎么跑」。**
- 只要连接器可用，就优先连接器（此时偏好不适用；若偏好是 cli 且 `ifs_ping` 通过，顺路更新为 connector，使记录与现实一致）。
- **降级读取**：若某次会话没有注入偏好段（hook 失败之类），agent **在门禁处直接读文件并决定**（路径和格式如上；文件很小）。决定与注入后的措辞一致。
- **重置**：若用户想把主动询问找回来（再次出现三选一），删除该文件（`rm ~/.codex/if-studio-ai-creation/preferences.json`，或让 agent 删除）。删除后回到「未设置」分流。连接器可用时这套机制完全不适用。用户可以随时授权并自己切回连接器（授权后的下一次门禁复查会切回，偏好顺路更新）。

**三选一（唯一一次询问「怎么跑」——拉起授权页不可用且他们从未选过通道时的第一响应；推荐启用连接器，同时也支持先用 CLI 跑；与 SKILL.md §5 措辞相同）**：
门禁失败后（会话列不出 ifs 方法 / 401），**连接器恢复指引不可用或仍然未授权**，且没有偏好记录，**先停下来。不要自行降级。** 先在回复里给出**具体步骤**（下面的指引正文，让用户知道每一步点哪里），再用 Codex 设计模式下的 `request_user_input` 提问工具（与 A2UI 采集同一机制；非设计模式没有该工具时回退正文编号选项）弹出三选一，让用户直接选。
**花括号是平台配置占位符**（单一来源 config/platform.json，会话开始时注入；若注入缺失，自行读该文件，SKILL.md §1「配置读取降级」；输出给用户前替换成注入值；不要把花括号原样输出）：

> IFS 连接器尚未完成授权。接下来两步需要你自己做：
> 1. 打开 Codex「设置 → 插件与连接器（Plugins & Connectors）」，找到 **iconfont-ifs**（if Studio AI 智能创作）条目，点击「授权 / 连接 / Enable」
>    — 浏览器会打开 IFS 授权页（第 2 步，授权页，已经自己弹出来了；你不需要输入地址——平台域名在对内版与对外版之间不同，也不会给用户具体地址）；
> 2. 用你的 IFS 平台账号登录，核对账号正确，并点击「**同意授权**」。完成后说一声，
>    或在下面的选择框里选「已完成连接器授权」。我会立刻复查并继续。
>
> 授权页上的登录和同意必须由你点击。我不能替你登录或点击授权。
> 注意：连接器列表里**没有 iconfont-ifs**，表示插件未安装，或安装后没有重启 Codex（连接器列表是启动时的快照）。
> 重启后再看一次。授权会保持。复查通过后，会切回主通道并继续创作。

| 用户选择 | 处理 |
|---------|------|
| 已完成连接器授权 | 若宿主的连接器管理工具可用，先 `action=retry`，再复查 `ifs_ping`：通过 → 切回主通道并继续任务；仍不可见 → 按判断链排查（平台常驻服务 / 重启 Codex → [exception.md](exception.md) §1）。排查之后，**再次弹出这个对话框**，让用户重新选择 |
| 暂不授权 | **先写偏好**（上面「通道偏好记忆」一节，channel=cli）→ 立即走 §4 降级（官方 ifs CLI）并继续任务。本会话不再弹出对话框，并且**跨会话也不再询问**（preference=cli 时直接降级、不弹对话框）。工作过程中不要继续催授权 |
| 取消任务 | 停止任务：不要降级，不要重试。**简要介绍插件的能力和使用场景**（措辞 → [brand.md](brand.md)；两三句即可）。收尾时说他们需要时可以随时开始任务，想要完整能力时也可以按上面的步骤授权 |

- 授权页上的登录和同意始终由**用户本人**完成。助手可以**拉起**授权页（上一节），但不得替他们点提交、替他们选身份，或替他们输入账号。也不要替用户走完 OAuth（实测：受限名称的引用，以及代用户走 PKCE，都不行；见 CONNECTORS.md）。
- **只问一次**：对话框只在「连接器不可用**且他们从未选过通道**」时出现。任一选择（已完成连接器授权 / 暂不授权）写入偏好后，本会话和之后的会话都不再问（preference=cli 时直接降级）。「取消任务」表示没有作答；下次再出现同样情况时，再问一次。复查失败后再次弹出，仅限于「已完成连接器授权」分支（排查之后，以便用户改选择）。

## 4. 降级通道（官方 ifs CLI — 优先使用内置 MCP 直通）

降级通道是官方 `ifs` CLI（平台分发的单个二进制，零依赖，全局命令）。用户在 §3 对话框里选择「暂不授权」，或授权失败、或连接器不可用时，agent 通过 Bash 调用 CLI 并继续任务。CLI 有内置的 `mcp` 子命令，**把连接器的同一工具面搬到命令行上**（同样的工具名、同样的 snake_case 参数、同样的返回结构）。降级期间**不需要做能力转译**——原样复用 §2 / chat.md 的主循环措辞，只把「调用 `ifs_xxx`」换成「`ifs mcp call ifs_xxx`」。原生命令（`canvas run` / `canvas poll` 等）仍是**便利 / 兜底层**（§4.3）。管理类查询（画布历史 / 素材 / 灵感 / 算力充值）在两条通道上都跟随现场方法面（算力充值若存在 `ifs_recharge`，调用它取得入口；参数遵循 `ifs mcp tools --json` 的现场 schema。用户问怎么充值时，同一条回复里同时写算力充值和兑换码充值；只有算力页未完成；见 user.md）。没有匹配的方法 → 按各模块措辞**明文告诉用户「功能尚未就绪」**。**不要编造**（是否存在由 `ifs mcp tools --json --profile mcp-canvas` 和 `ifs <command> --help` 实测；细节 → asset.md / user.md / help.md）。只要主通道可用，始终优先连接器。

> **CLI 方案（硬规则，先于本节的每一条命令）**：registry 和 profile 已经由包装写进本文档的命令里。照抄。不要读配置。不要改地址。**每条 CLI 命令都带 `--profile mcp-canvas`。** 不带的话，调用会落到本机的 `current`。预发包里带的 CLI 仍是该版本的生产线。它不会跟着画布 / 连接器走到预发。
> **登录门禁**：只有 `ifs mcp call ifs_ping --args '{}' --profile mcp-canvas` 返回 `pong` 之后才执行。若该 profile 不存在、结果是 401，或不带这个 profile 也返回了 pong，先按 §4.1 用 `--registry https://ifs.iconfont.cn/ --profile mcp-canvas` 登录。复查通过之前，不要发消息，不要 poll，不要做任何 IFS 调用。不要换成另一个 profile。

> **术语边界（不要和降级混在一起）**：本节的「MCP 直通 / 降级」专指**连接器不可用时整条路径由 CLI 承载**。§4.2 末尾的**终态等待循环**复用同一条 `ifs mcp call` 命令，但它发生在连接器正常工作时。它只把「等待」折进一次调用。**它不是降级，也不改变偏好。** 两种说法的对外措辞 → chat.md「用户所见」「通道术语不进对话」。

### 4.1 首次接入（第一次使用，只做一次）

1. **安装与更新**：用 `command -v ifs` 检测。若缺失，用下面已经写好的命令安装（地址由包装写入；照抄；安装后用 `ifs --version` 验证——打出版本号即成功）：
   - macOS / Linux：`curl -fsSL 'https://ifs.iconfont.cn/openapi/v1/assets/install.sh' | bash`
   - Windows（PowerShell）：`irm 'https://ifs.iconfont.cn/openapi/v1/assets/install.ps1' | iex`

   macOS / Linux 安装到 `~/.local/bin/ifs`。若不在 PATH 上，`export PATH="$HOME/.local/bin:$PATH"`。
   **版本门禁**：MCP 直通需要 `ifs mcp` 子命令（实测：0.16.0 提供它）。若 `ifs mcp --help` 报 unknown command，先 `ifs update`。只有仍然缺失时才退到 §4.3 便利层。
   **CLI 安装不成功**（下载失败 / 网络受限等）→ 不要硬上 CLI：**本任务只能通过连接器完成授权和执行**——按 §4.4 提示用户授权连接器（单点请求；不要弹出选项）。
   **每天 `ifs update` 一次**（标记文件 `~/.ifs/.last_update` 记录日期；今天已经更新过就跳过；更新失败不阻断流程）。CLI 迭代频繁。过期版本可能工具面不匹配或行为怪异（报 unknown command / unknown flag 时，先更新再重试）。
2. **登录（OAuth——MCP 直通只接受这个；若这个 profile 没有 `pong`，先登录再执行）**：
   降级工作开始前，运行 `ifs mcp call ifs_ping --args '{}' --profile mcp-canvas`。**只有返回 `pong` 才直接执行、不启动登录。** 若该 profile 不存在、结果是 401、OAuth 无效，或不带 `--profile mcp-canvas` 也返回了 `pong`，先用下面已经写好的命令登录。不要开始工作。不要改地址。按这个节奏：

   - 先清掉旧的 Token 环境变量，再用 `--oauth` 显式启动登录（命令会打开系统浏览器并等待回调。**放到后台跑**，否则前台堵住时无法跟用户说话）：

     ```sh
     unset IFS_TOKEN
     ifs auth login --oauth --registry https://ifs.iconfont.cn/ --profile mcp-canvas
     ```

   - **启动后立刻回复，然后停下来等确认**：只说「登录页已为你打开。请用你的 IFS 账号登录并点击同意。完成后给我发一行。」然后停——**用户确认之前，不要发消息，不要 poll，不要做任何 IFS 调用**。登录页在**系统浏览器**里完成（不是会话的应用内浏览器；助手不进入那个页面）。账号、身份和「同意」始终由用户本人完成（不要替他们点，不要替他们选，不要替他们输入账号）。
   - **用户说完成后**，再跑一次 `ifs mcp call ifs_ping --args '{}' --profile mcp-canvas`：`pong` → 继续原任务（授权会保持；之后不要再打断）。仍不通 → **同一登录最多再启动一次**。两次之后仍不通 → 按 §4.4 说明卡点。不要继续拉起登录页。不要换成另一个 profile。
   - 登录命令的退出码 0 **并不表示**通路可用（它只表示本地回调结束了）。始终以 `ifs_ping` 返回 `pong` 为准。

   `--oauth` 是 OAuth2 授权码加上 PKCE（`IFS_TOKEN` 里残留的旧 `sr_` Token 会让直通直接报错："MCP 需要 OAuth2 access token…IFS_TOKEN 若仍为 sr_ 请先移除"，退出码 1）。`--registry` 和 `--profile` 就是上面命令里已经写好的两个值。照抄。不要从别处取。不要改成 `current`。profile 的站点决定 `ifs mcp` 打到哪个环境，所以登录必须显式带上这两个值，并且不得跟随画布域名。多个账号用 `--profile <name>` 区分，用 `ifs auth switch <profile>` 切换（环境变量 `IFS_PROFILE` 作用相同）。登录成功后，CLI 的 `current` 会切到该 profile，但**之后的每条命令仍然显式带 `--profile`**（这台机器上可能还有其他 profile，例如预发）。CLI 会自动打开浏览器。**用户本人操作登录页**（CLI 只在本地等待回调，不碰账号或密码；`--no-browser` 只打印授权地址，用户仍在自己的浏览器里完成）。凭证默认存在系统钥匙串里（`--credential-store file` 是显式明文；非必要不要用）。撤销登录：`ifs auth logout --profile <name>`。
3. **验证**：`ifs mcp call ifs_ping --args '{}' --profile mcp-canvas` 必须返回 `pong` 加上 `user` 加上 `scopes`，这个 CLI 才算可用（**这是降级期间的标准**；不带 `--profile mcp-canvas` 的 pong 不算）。`ifs doctor --json`（环境 / auth / 网络的全貌）只是补充诊断，不能代替这次检查。两者都只输出状态。它们不输出 token。

### 4.2 MCP 直通（优先的降级：同一工具面 · 同一参数 · 同一返回）

**连接器调用和降级命令是同一件事，一一对应**：`ifs_canvas_create { … }` → `ifs mcp call ifs_canvas_create --args '{…}' --profile mcp-canvas`。参数名和返回字段不变（下表是这一期的锚点；方法面跟随 `ifs mcp tools --json` 的现场；本文档不维护硬性计数）。

| 步骤 | 降级命令 |
|------|---------|
| 协议可达性 | `ifs mcp ping --profile mcp-canvas` |
| 探活 `ifs_ping` | `ifs mcp call ifs_ping --args '{}' --profile mcp-canvas`（返回身份和 scope） |
| 工具面与参数 schema | `ifs mcp tools --json --profile mcp-canvas`（= 连接器的 tools/list：工具名 + 完整 inputSchema） |
| 发消息 / 继续 / 应答打断 `ifs_canvas_create` | `ifs mcp call ifs_canvas_create --args-file create.json --profile mcp-canvas`（`prompt` / `model` / `skill` / 单素材 `media_url` + `media_type`；多素材改用 `media` 数组且不带 `media_url` / 继续时成对传入 `canvas_id` + `session_id` / 表单回填带 `response_blocks`；把 `media` 写在 JSON 文件里；不要在 shell 里拼装） |
| 等待回复 `ifs_canvas_poll` | `ifs mcp call ifs_canvas_poll --args-file poll.json --profile mcp-canvas`（`session_id` 必填，`canvas_id` 可选，`timeout_seconds` 1-55） |
| 上传素材 `ifs_canvas_upload`（平台的**专用上传方法**） | `ifs mcp call ifs_canvas_upload --args-file up.json --profile mcp-canvas`（三种输入之一：`data_base64` + `filename`（本地文件的**默认**；`filename` 必须带扩展名）/ 用 `url` 转发 / `upload_id`（票据直传的草稿 id；见下一行）；返回的参考素材 URL：只有一个时，用作 create 的 `media_url`；有多个时，按顺序写入 `media`；**不要编造大小或类型阈值**） |
| 本地直传票据 `ifs_canvas_upload_ticket`（可选，不是必需） | `ifs mcp call ifs_canvas_upload_ticket --args-file tk.json --profile mcp-canvas`（`filename` 必填）→ 取返回的 `command` 在本地跑 curl，得到 `data.upload_id`。**现场方法面没有这个方法是正常的，不是阻碍**（用 `ifs mcp tools --json` 检查）→ 直接走 `data_base64` + `filename` 默认路径，或用便利层 `--image` 做本地直传（§4.3）。**不要因此拒绝上传，也不要让用户改用远程地址** |
| 模型列表 `ifs_canvas_models` | `ifs mcp call ifs_canvas_models --args '{}' --profile mcp-canvas`（仍取 `name` 字段） |
| 算力余额 `ifs_balance` | `ifs mcp call ifs_balance --args '{}' --profile mcp-canvas`（无输入；**只在 create / poll 返回算力不足时用来复查余额**；判断措辞 → user.md；若现场方法面没有它，退回 `quota_info`） |
| 充值入口 `ifs_recharge` | `ifs mcp call ifs_recharge --args-file … --profile mcp-canvas`（参数遵循 `ifs mcp tools --json` 的现场 schema；把充值入口链接交回用户；用户本人完成支付；若现场方法面没有它 → 按 user.md 退回） |
| 画布授权链接 `ifs_canvas_authorize` | **若在现场工具面上，用同名 `mcp call`**（同样带 `--profile`）；若不在 → 直接打开标准形态的画布地址，并请用户本人操作一次，落地按 screen.md「3. 三种落地检查」判断 |

**调用约定**：

- **执行与呈现与连接器一致（降级不是豁免）**：降级只改变调用形式。它不丢掉任何呈现步骤。`created` 之后，**同样必须在会话的应用内浏览器中打开画布页**（硬门禁，chat.md 阶段 ① 步骤 2）：地址按同样方式规范化（去掉 `sessionId`，补上标准后缀）。若现场方法面有 `ifs_canvas_authorize`，用同名 `ifs mcp call` 换成 `login_url` 再导航。若没有，直接打开标准形态的画布地址。若落到登录页，按 screen.md「3. 三种落地检查」停下来等用户本人登录。**CLI 的 OAuth 登录态与应用内浏览器的网页登录态彼此独立。** CLI 授权并不表示画布页已经有登录态。落到登录页是正常分支。请用户本人登录一次（不要因此再启动 CLI 登录）。轮询节奏、进度转述、A2UI / ask_user 问卷、产物落盘、以及采信什么，逐项与连接器一致。

- **每条命令都带 `--profile mcp-canvas`**（不带的话，调用会落到本机的 `current`，那种 pong 不算）。`--registry` 只在登录时使用。**CLI 降级之后，不要跨环境继续一段对话**（预发包的画布 / 连接器在预发，而 CLI 提交到生产；它们的产物和画布 ID 不互通。停在本会话第一次 create 所在的通道上，一直到结束）。

- **参数放进文件**：当 `prompt` 含有中文、引号或换行，或必须提交 `response_blocks` 数组时，**始终写 JSON 文件并使用 `--args-file <path>`**（`-` 表示 stdin）。不要在 shell 里拼装 JSON（转义容易出错，也会吃掉用户的原文）。简单参数可以用 `--args '{…}'`。写文件时，**用 Write 工具直接写入完整的原始 `prompt`**（JSON 字符串里的换行写成 `\n`；不要手拼 heredoc）。提交前用 `wc -c` / 读回一次，确认整段没有被截断。降级期间最常见的失真是把长文案缩成摘要。
- **stdout 是 MCP 信封**：`{"content":[{"type":"text","text":"<business JSON>"}]}` — **解析两层**（先取 `content[].text`，再把 `status` / `media` / `message` / `canvas_url` … 当作 JSON）。业务字段与连接器返回完全一致。stderr 只有 `Error:` 行，不属于解析。
- **失败退出码非零**（实测：1）：`Unknown tool: <name>`（-32602）表示该方法不在当前工具面上 → 先用 `ifs mcp tools --json` 核对名称。**不要一遍遍改名重试。** 非法参数 / 缺少必填字段，实测也会落到 -32603 `Internal error` → 检查参数并原样重试一次。仍失败则按 §4.4 / exception.md 处理（与连接器相同的 -32603 重试措辞）。
- **未完成的工作只返回 `in_progress`**：继续调用同一会话。不要把等待拉长（SKILL.md §3 原则 2）。`ifs mcp --timeout` 是**命令的总超时**（默认 6m；可以传 `--timeout 90s`）。它和工具参数 `timeout_seconds`（单次等待 1-55）是两回事。**但 `session_id` 错误时，poll 不报错，也返回 `in_progress`**（实测 2026-11-03：不存在的 `session_id` 也返回 `poll_again=true`，并且永远不会自己结束）。`session_id` 只取这次 `create` 返回的原值。如何判定卡住、如何收尾 → chat.md 阶段 ②「轮询不会自行结束」。`polls` / `elapsed_seconds` 是**单次调用内部**的 poll 次数和已用时间，不是任务进度。
- **终态等待循环**（长任务把多轮 poll 折进一次 Bash 调用；§1 与 chat.md 阶段 ②「轮询节奏」的对策 ③）：在 shell `while` 循环里用 `ifs mcp call ifs_canvas_poll` 等待同一会话，绕开宿主的重复调用保护。**连接器通道上同样可用，但它只改变「等待」的调用形态。它不改变主通道，也不是降级。** 发消息 / 上传 / 应答打断仍然走连接器。不要写偏好。不要向用户宣布（措辞边界 → chat.md「用户所见」）。仅当本机该 profile 已经登录时使用（`ifs mcp call ifs_ping --args '{}' --profile mcp-canvas` 返回 `pong`；若不满足，改用那两种轮换超时的做法）：在 `while` 内反复 `ifs mcp call ifs_canvas_poll --args-file /tmp/ifs_poll.json --profile mcp-canvas`，用 python3 解开 `content[].text` 并每轮打印 `status` / `progress` / `message`，终态时 `exit 0`，预算用尽时 `exit 2`（再跑同一循环一次，但若累计等待超过经验上限，或 `new_messages` 与 `media` 连续几轮都没有增量，则判定卡住并停止（实测 poll 不返回 `progress` 字段，不要拿它当判据））。单轮取 `timeout_seconds: 50`，并配 100 秒预算，**并且给这次 Bash 调用 3 分钟超时**（宿主默认的 2 分钟会先把它掐断）。脚本形态 → chat.md 阶段 ②「轮询节奏」对策 ③。**循环内只 poll。绝不要重复 `create`。**
- **落盘与连接器一致**：done 返回 `media[].url`（图片 / 视频 / 音频）或文本 / 其他素材内容。用 Bash 下载 / 写入工作区 `outputs/`（只有 §4.3 便利层的 `--save-dir` 会自动落盘）。

> 实测 2026-10-22（同一个 OAuth profile 跑完全程）：`ifs_ping`（`pong` / user / scopes）→ `ifs_canvas_create`（新画布 `status=created` 加上 `canvas_id` / `session_id` / `canvas_url`）→ poll `in_progress`（49 秒，带 `message`）→ poll `done`（`media[].url` 图片加上 `markdown` 加上 `canvas_url`）。在同一画布上继续（成对传入 `canvas_id` + `session_id`）返回 `status=submitted` 加上 `baseline_msg_count`。之后的 poll 仍会产生 `summary_feedback`（一次 A2UI 打断，带 `message`）和 `done`。**打断状态的表达方式与连接器上相同。** chat.md 阶段 ②–④ 的分支不需要改。`ifs_canvas_upload` 用 `data_base64` 上传了一张本地小图，返回 `file_id` 加上 `url`。字段和语义逐项与连接器一致（仍以现场返回为准；不要照抄本文档猜字段）。
>
> **上传返回字段以现场 JSON 为准**：base64 通道的一次历史实测给出 `file_id` 加上 `url`。票据链的方法说明说它换成 `media_url`。取哪个字段取决于那次返回。**不要根据本文档猜。** 如果拿不到 URL，上传就没有成功。按 §1 的 -32603 重试措辞和 [exception.md](exception.md) §3 处理。**不要编造 URL。不要把本地路径直接传给 create。**

### 4.3 原生命令便利层（`ifs canvas run` / `canvas poll` / `models` / `upload` / `doctor`）

只在两种情况下使用：**① MCP 直通不可用**（CLI 太旧，没有 `mcp` 子命令，且 `ifs update` 也补不上）；**② 只有便利层才有的能力**——`--save-dir` 自动落盘、`--image` 直接上传本地路径、`--timeout <seconds>` 在单条命令上长时间阻塞，以及 `ifs doctor` 路径诊断。**便利层命令同样带 `--profile mcp-canvas`**（环境绑定与 §4 开头的硬规则一致）。

> **凭证路径拆分（实测 2026-10-22；不要踩这里）**：原生 `canvas run` / `canvas poll` / `upload` / `models` 走**旧 Token 通道**（`IFS_TOKEN` 环境变量，或 `--legacy` 登录得到的 token）。`ifs mcp` 走 **OAuth 通道**。用 `--oauth` 登录的 profile，实测每条原生命令都返回 401，而且错误文本也会误导（"Token 可能已过期，请运行 ifs auth login"）。**原生 401 ≠ CLI 不可用。** 按 §4.2 改走 MCP 直通，任务可以继续。**不要让用户一遍遍重新登录。** 不要因此触发 §4.4 反向升级。若确实需要原生命令，按它的 `--help` 用 `--legacy` 登录该 profile。`ifs doctor` / `ifs auth status` 在 OAuth profile 上正常工作（它们只报告状态；不打旧的业务端点）。

便利层保持这套措辞：

- **两个阶段**：`canvas run --create-only` 立即返回 `status=created` 加上 `canvas_id` / `session_id` / `canvas_url`（立刻出示画布链接——去掉 `sessionId`，`?` 之后填入整段标准后缀 `session_panel=0&left_panel=0&top_panel=0&top_actions=1&top_actions_dropdown=1&zawarudo_add_to_chat=0&zawarudo_lineage_editing=1&zawarudo_add_to_clipboard=1&title=if%20Studio%20%E8%AE%BE%E8%AE%A1%E4%B8%93%E5%AE%B6&from=codex`；见 §1 / screen.md「4. 地址来源」——并保留这些 ID）→ `canvas poll` 阻塞到完成。简单情况可以一步跑完。
- **多词旗标始终是 kebab-case**（`--canvas-id` / `--save-dir`）。禁止下划线（会报 unknown flag）。
- **交互状态是正常分支（退出码 0，不是错误）**：每当一轮 poll / run 返回的 `message` / `new_messages` 有新内容，立即按原意转述进对话（去重；过程项转成大白话进度）。`summary_feedback` → **先在对话里转述 `planning_text`** 并列出建议编号，然后继续对话发出确认（**禁止反复 poll**）。`ask_user` → **先在对话里呈现表单标题 / 描述 / 字段**，再按 §4.2 create 那一行回填表单（便利层写 form.json 并使用 `--response-blocks-file`）。`done` → 先回显 `message` / 摘要，再出示产物。`quota_exceeded` → **先查余额并复查**（`ifs mcp call ifs_balance --args '{}'`；判断措辞 → user.md）再决定：不够 → 转述额度通知加上充值入口（优先用返回里的链接；没有则调用 `ifs_recharge` 去取）并且不要重试；够 → 在原会话上继续；`timeout` → **不是终态**：加大 `--timeout` 并继续 poll 原会话，直到 done / error / quota / cancel。不要把消息再发一遍。不要提前结束。不要问用户要不要继续等。
- **本地文件**：主通道和直通层上的参考素材**必须先上传拿到 URL，才能进入 create**（chat.md 阶段 ①「先上传」；禁止把本地路径直接传给 create）。本地文件默认用 `data_base64` + `filename` 经 `ifs_canvas_upload` 上传（§1 / §4.2；现场工具面有 `ifs_canvas_upload_ticket` 时也可以换票据得到 `upload_id`；没有是正常的，不是阻碍）。便利层的 `--image` 可以直接上传本地路径（本地路径或 URL 都可以；相当于先上传再提交）。要单独拿到 URL，用 `ifs upload`（注意它同样受上面的凭证路径拆分约束）。
- **落盘**：便利层 `--download` 默认为 true。把工作区 `outputs/` 的绝对路径传给 `--save-dir`（与主通道同一默认目录；它会自动落盘；`downloaded[].local_path` 是本地文件）。`media` / `planning_text` / `response_blocks` / `new_messages` 等结果字段的解析与主通道 §1 措辞一致。
- **两套模型列表字段**：直通 / 连接器的 `ifs_canvas_models` 使用 `name`。原生 `ifs models --json` 使用 `display_name` / `id`（而且它有本地缓存，所以 401 提示行之后仍可能吐出缓存）。**降级期间始终走直通并取 `name`。** 不要混用两套字段。
- 参数细节不清楚时，运行 `ifs <command> --help`（例如 `ifs canvas run --help`、`ifs mcp call --help`）。

### 4.4 反向升级：CLI 做不完而连接器可以时

正在使用 CLI 降级时（preference=cli 的用户，或 preference=connector 但连接器不可用时的自动降级），如果一路跑得通，就一直用 CLI。一旦 **CLI 做不完这项任务**——没装上而且装不上（网络受限等）、OAuth 登录回调走不通（`ifs mcp call ifs_ping` 甚至启动不了）、错误不断（unknown command / 版本缺陷且 `ifs update` 也补不上），或 CLI 确实缺少该能力（`ifs mcp tools --json` 和原生命令都没有）——而任务本身**可以在连接器通道上做完**（**MCP 直通可用时，便利层原生 401 不算做不完**；改走直通并继续，§4.3 凭证路径拆分）：

1. **停下来。不要硬上。** 告诉用户卡点（哪一步、看起来什么样）加上替代路径（「这一步可以通过连接器做完」）。
2. **提示他们恢复（重新授权）连接器**：输出与 §3 相同的指引正文（宿主入口、授权按钮、用户本人点击同意——绝不替他们点）。**不要弹出三选一**——这是单点授权请求，不是重新选择通道。
3. 用户授权之后：复查 `ifs_ping` → 若通过，切回连接器并继续这项任务（ID 可互换；直接继续对话），并把偏好更新为 connector。若用户拒绝 → 报告受阻结论加上替代建议（管理类查询则明文说功能尚未就绪）。不要继续推。

频率：每个任务最多提示一次。免打扰原则与 §3 一致。

## 5. 与主通道的关系（ID 可互换 · 不要来回切换 · 恢复）

- ID 可互换：降级期间得到的 `canvas_id` / `session_id` 与连接器通道完全互通。连接器恢复后，直接切回 iconfont-ifs 并继续对话。不需要迁移。
- 两套凭证彼此独立：CLI 登录态（系统钥匙串里的 OAuth token；`~/.ifs/config.json` 里的旧 Token）和 Codex 连接器托管的 OAuth 互不影响。连接器失败不影响 CLI，退出 CLI 登录也不碰连接器。CLI 内部仍有两条通道：**MCP 直通使用 OAuth**，**原生命令使用旧 Token**（§4.3 凭证路径拆分）。所以「原生 401」并不表示降级通道已经失败。
- 同一项任务内，**不要在两条通道之间来回切换**（选定一条跑到结束；§4.4 反向升级「CLI 做不到，改走连接器」是真正必要且已经告诉过用户的例外）。
- 连接器授权恢复之后：回到门禁并复查（`ifs_ping`）→ 切回 iconfont-ifs 通道并继续（降级期间产生的 canvas_id / session_id 同样有效；用它们继续对话）。

**红线**：`~/.ifs/config.json` 含有 access token——**不要 cat、不要读、不要外发**（插件的 Bash 守卫已经拦截这一点；只使用 `ifs auth status` 检查授权状态）。IFS 登录页和连接器授权页始终由用户本人操作。用户问怎么充值时，同一条回复里同时写算力充值和兑换码充值；只有算力页未完成（细节在 user.md）。算力充值仍然只提供入口（若存在 `ifs_recharge`，用它取得入口链接）。兑换码充值要说先购买兑换码再使用，并给出兑换码购买 https://market.aliyun.com/detail/cmgj00074132.html#sku=yuncode6813200001 然后兑换码使用 https://ifs.iconfont.cn/#/iconfont-redeem-code?from=ifs&host=codex 。不要把购买文档放在兑换码条目下。两种方式之后，输出间隔开的充值版式，充值文档链接放在最后。支付和兑换始终由用户本人完成。绝不要代他们充值或兑换。
