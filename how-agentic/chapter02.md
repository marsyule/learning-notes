# 第二章：工具与执行

> **课程**：How-Agentic · 第二章  
> **学习状态**：已完成原理梳理、全部实验（2-1~2-5）与思考题整理  
> **资料依据**：[课程第二章](https://datawhalechina.github.io/how-agentic/zh/#chapter02) · [正文源码](https://github.com/datawhalechina/how-agentic/blob/main/docs/zh/part01/chapter02.md) · [配套代码](https://github.com/datawhalechina/how-agentic/tree/main/code/chapter02)

这一章没有改 `agent_loop` 本身，重点放在工具这一层：怎么登记和校验、反馈怎么设计、文件写冲突或超时怎么恢复，以及怎么用 MCP 和 Skill 把外部能力与任务方法接进来。

## 1. 模块分工

代码都在 `code/chapter02/travel_assistant/` 下。MCP 和 Skill 之间互不导入，都挂在同一个 `ToolRegistry` 上，由 `harness.py` 统一装配并在结束后释放连接：

| 文件 | 职责 |
| --- | --- |
| `loop.py` | 第 1 章的 `agent_loop`，这次基本没动 |
| `registry.py` | `ToolRegistry`，登记 Schema、做参数校验、限预算、脱敏异常 |
| `plan_tools.py` | `read_plan` / `save_plan`，只准操作 `itinerary.md`，用 SHA-256 哈希做版本校验 |
| `harness.py` | `assemble()` 把基础工具和可选插件装在一起，用 `AsyncExitStack` 管连接生命周期 |
| `plugins/documents_server.py` | 本地资料 MCP 服务端（示例） |
| `plugins/mcp_bridge.py` | 本地资料 MCP 客户端桥接（stdio 子进程） |
| `plugins/maps.py` | 高德官方地图 MCP 接入（Streamable HTTP） |
| `plugins/skill.py` | 按需加载 `skills/travel-plan/SKILL.md` |
| `plugins/discovery.py` | 按需暴露工具定义（动态维护 `registry.visible`） |

## 2. 工具校验与有效反馈

### 2.1 参数校验和执行条件要分开

`ToolRegistry.execute()` 在调真正函数之前会依次过几步：总调用数有没有超 `max_tools`、开了按需发现时工具是不是已在 `visible` 里、JSON Schema 参数校验。未预期异常统一转成通用错误提示，不把原始异常正文塞给模型，避免泄漏 API Key 或内部堆栈。

但 Schema 只能拦格式问题。像 `{"name": "../.env"}` 这种非空字符串完全能通过类型和长度检查，所以路径越界、是不是符号链接、文件版本对不对这些条件，必须放在工具函数自己里面拦。

### 2.2 反馈要告诉模型“下一步能干什么”

模型回复“接下来保存行程”只是计划，发出 `save_plan` 才是行动，拿到返回结果才算有执行依据。教程里对反馈设计有三个很实用的提醒：

- **结构化字段 + 简短说明**：比如版本冲突时返回 `{"ok": false, "error": "version_conflict", "message": "行程已变化，请重新读取后修改。"}`，比笼统的“保存失败”有用得多——程序能按字段分支，模型也知道下一步该先回读。
- **交代信息的覆盖范围**：搜索工具返回的是有限长度摘要，不是网页全文。摘要里没写某个细节，不能直接推断原网页也没有。
- **先保存再截断**：单次工具结果太长时，如果要截断返回，必须先把完整原文存下来再给预览和读取入口，只丢回一个路径字符串并不能让模型自动看到内容。

## 3. 版本冲突、超时与幂等

### 3.1 乐观锁与原子替换

`plan_tools.py` 用 **文件内容 SHA-256 哈希** 做版本号（文件不存在时是 `"missing"`）。它反映的是“内容有没有变”，不是“改了第几次”。

写入时做了两件事：用 `threading.Lock` 把“读当前版本 + 写文件”包在一起，防止同一进程内别的调用插进来；写文件时先写临时文件再 `os.replace` 替换目标，避免写到一半中断留下半截损坏文件。不过这两样都只管单进程——如果有多个独立进程或外部编辑器同时改这个文件，还是得上文件锁或数据库事务。

### 3.2 为什么超时不能直接重试

教程里用“给计数器加 5”举了个很直观的例子：请求根本没送到服务端（计数还是 0），和服务端已经改完但响应在路上丢了（计数已经变成 5），在调用方看来**都是超时**。

| 情况 | 实际状态 | 下一步怎么处理 |
| --- | --- | --- |
| 参数格式错误 | 确定未执行 | 按提示修参数后重调 |
| 版本冲突（`version_conflict`） | 确定未覆盖 | 重新 `read_plan` 拿最新内容和版本，合并后再写 |
| 超时 / 反馈丢失 | **状态未知** | 先 `read_plan` 确认到底写进去没，再决定要不要重试 |

另外两个容易混在一起的概念：

- **退避重试 vs 安全重试**：外部服务暂时不可用时，拉长间隔并加一点随机抖动（exponential backoff + jitter）能避免客户端同时扎堆重试，但这只解决“等多久再试”，不解决“这项操作能不能重复执行”，重试次数和总时长也要设上限。
- **`tool_call_id` vs 幂等键**：`tool_call_id` 只在单轮对话里把请求和返回配对；对于“加 5”“扣款”“发货”这类非幂等操作，跨重试要靠服务端真正落地并核对的**幂等键**。而且去重记录和数据修改必须保持协调——先改数据再记键，中途挂了会重复改；先记键再改数据，中途挂了会留下“已处理”却没生效。在单数据库里要把两者放进同一事务。

> 哪怕参数合法、版本也对，写进去的内容仍可能漏掉业务约束（比如把 16:00 前返程删掉了）。所以“写成功”之后还是得结合内容回读和人工/规则核验。

## 4. MCP、Skill 与工具选择

### 4.1 接高德 MCP 时的几个细节

`plugins/mcp_bridge.py`（本地 stdio 子进程）和 `plugins/maps.py`（高德官方 Streamable HTTP）走的是同一套流程：`initialize` 握手 → 拉工具清单（处理分页）→ 按需挑选并注册到 `ToolRegistry` → 整个循环期间保持连接，退出 `async with` 时统一释放。`maps.py` 只注册了 4 个只读工具：`maps_text_search`、`maps_geo`、`maps_direction_walking`、`maps_search_detail`，并且不把带 Key 的 URL 写进日志或抛给模型。

实际查路线时，模型通常先搜名称拿到 POI ID，再查详情拿坐标，最后才查两段步行路线。这么绕一圈是有原因的：同一个景点名可能同时对应景点本体、入口或附近停车场，不能直接抓第一条结果就算路线。而且地图返回的预计耗时不含景区内部步行、排队和停留。

### 4.2 Skill 的加载与真正采用

工具决定“能干什么”，Skill 决定“按什么步骤检查和交付”。把所有任务的步骤都塞进 system prompt 会让每次调用都背着一大堆无关文本，所以 `plugins/skill.py` 做了渐进式加载：初始只把名称和一句用途放进系统提示，模型判断需要时再调 `load_skill` 把 `SKILL.md` 正文作为工具结果读进来。

教程里特别强调了几个边界：

- **加载 ≠ 采用**：`messages.json` 里出现 `load_skill` 成功只证明模型拿到了规则，有没有真按规则核对 3 公里上限、超限后有没有重查路线，得看后续工具调用和最终 `itinerary.md`。
- **文档不授予能力或权限**：Skill 正文里写了某个工具名，不代表程序真接了这个工具；写了“回读”，也不会自动触发读取函数；版本检查这种硬约束依然要靠代码落实。
- **改文件不改历史**：修改磁盘上的 `SKILL.md` 只影响之后的读取，不会自动替换之前已经进入上下文的旧文本。

### 4.3 工具拆分/合并与按需发现

**拆分还是合并**：看两步之间需不需要模型介入判断。如果只是“保存完立刻回读”这种固定动作，合并可以省一轮模型调用；如果需要模型先看结果再决定怎么改，就该拆开。确定性计算（比如预算求和）交给函数，需要结合语境的判断留给模型。

**全量提供 vs 按需发现**：工具多了以后，完整 Schema 很占上下文，名字相近也容易选错。`plugins/discovery.py` 用 `registry.visible` 在原登记表上加了一层过滤——不传 `names` 调 `discover_tools` 返回目录（名称+用途），传了 `names` 才把对应工具放进 `visible` 并返回完整定义，`execute()` 也会拦住未加载的工具。但要记住两件事：如果模型在发现阶段漏掉了保存工具，任务照样完不成；工具总数本来就不多时，多出来的发现轮次反而可能把首轮省下的 token 吃回去。

## 5. 实验记录与思考

### 5.1 环境配置与踩坑

本章主程序和 5 个实验共用 `code/chapter02/travel_assistant/` 的 `uv` 锁定环境：

```bash
cd code/chapter02/travel_assistant && uv sync --locked --extra mcp --python 3.13
# 进任意实验目录复用该环境：
uv run --locked --project ../travel_assistant python run_experiment.py
# 或直接调解释器，省得 uv 反复检查：
../travel_assistant/.venv/bin/python run_experiment.py
```

踩到的几个坑：
1. 一开始 `.venv` 建在了外层 `code/chapter02/` 下，结果是个空环境；删掉后在含 `pyproject.toml` 和 `uv.lock` 的 `travel_assistant/` 里建就对了。
2. `.python-version` 锁了 `3.13.9`，本机 `uv` 装的是 `3.13.17`（满足 `>=3.12,<3.14`），加 `--python 3.13` 直接复用就行。
3. 高德 Key 一开始没通，`route_experiment.py --check` 把原始异常吞掉了只打印通用提示，得直接调 `route_experiment.check()` 看真实报错；高德控制台新建 Key 的服务平台必须是 **Web 服务**。

### 5.2 实验 2-1：参数检查与版本冲突

不调大模型。依次传 `text=42` → 模拟他人先修改 → 用旧版本覆盖 → `read_plan` 后合并保存。

结果：数值正文被 Schema 校验直接拒掉，原文件字节没变；旧版本写入虽参数合法但触发 `version_conflict`；重新读取合并后才保留了 `上午参观，下午改为室内活动，16:00 前返程。`。

**思考**：这个实验把“参数对不对”和“修改依据过没过期”拆开了。还可以按教程建议把最后一步改成只写“下午改为室内活动”再跑一次——这时候版本校验能过，但返程要求会丢掉，正好说明版本一致并不等于业务内容没问题。

### 5.3 实验 2-2：未知结果与回读恢复

同样不调大模型。包装了 `save_plan`，让它真实写完文件后再恢复原实现并抛 `TimeoutError`。

结果：首次反馈 `ok: false`；按原参数直接重试触发 `version_conflict`；调用 `read_plan` 回读确认目标正文其实已经落盘（`desired_state_reached: true`）。

**思考**：如果把异常注入挪到写文件**之前**，调用方看到的报错几乎一模一样，但回读会发现文件压根不存在。所以面对报错不能套用统一的“失败即重试”。更进一步，如果在回读之前有人手动改了文件，也不能只看文件“存在”就当成功，还得核对正文。

### 5.4 实验 2-3：高德 MCP 真实路线

跑了 3 次（输出在 `travel_assistant/runs/`），每次都是 **7 轮对话、11 次工具调用**，路径高度一致：3 次 `maps_text_search` 拿 POI ID → 3 次 `maps_search_detail` 查详情拿坐标 → 2 次 `maps_direction_walking` 查两段步行 → `read_plan` / `save_plan` / `read_plan`。

第一次运行（`20261220-005650-3ac490`）结果：

| 段次 | 路线 | 距离 | 预计时间 |
| --- | --- | --- | --- |
| 1 | 龙翔桥地铁站 → 断桥残雪 | 1,831 米 | 24分25秒（1,465 秒） |
| 2 | 断桥残雪 → 平湖秋月 | 831 米 | 11分05秒（665 秒） |
| 合计 | — | 2,662 米 | 35分30秒（2,130 秒） |

模型在 `itinerary.md` 里主动标明了 POI 坐标不等同于景点入口坐标、步行时间不含排队和停留，没有把工具返回当成到达承诺。

### 5.5 实验 2-4：Skill 步行检查对照

输出目录：`travel_assistant/runs/20261220-012959-762099/experience.html`。

| 组别 | 轮次 | 工具调用 | Prompt Tokens | Completion Tokens | 结果 |
| --- | ---: | ---: | ---: | ---: | --- |
| 未加载技能 | 7 | 11 | 43,896 | 3,322 | 2,662 米（少 338 米），已完成上限核对与改前改后对照 |
| 按需加载技能 | 10 | 14 | 65,156 | 4,741 | 调了 `load_skill`，表格更规整；同样 2,662 米未超限 |

**观察**：有 Skill 那组中间误调了 1 次 `read_document`（失败），还多读了 2 次 `read_plan`，总 prompt token 比无 Skill 组多了约 49%。这正好印证了教程的提醒：任务本身不复杂、模型不靠 Skill 也能做对时，不能预设加载 Skill 一定更好。

### 5.6 实验 2-5：全部工具定义 vs 按需发现

输出目录：`travel_assistant/runs/20261220-013134-b164e0/experience.html`。

| 组别 | 轮次 | 工具调用 | Prompt Tokens | Completion Tokens | 结果 |
| --- | ---: | ---: | ---: | ---: | --- |
| 全部工具定义 | 7 | 11 | 46,081 | 3,501 | 2,662 米（未超限），未调 `load_skill` |
| 按需发现工具 | 11 | 16 | 58,702 | 3,043 | 调了 4 次 `discover_tools`，主动加载了 `load_skill` 和所需地图/文件工具，完整交付 2,662 米 |

**观察**：按需组虽然首轮工具定义更短，但这一章可用工具本来就少，多出来的 4 次 `discover_tools` 往返让总 prompt token 反而比全量组高了约 27%（58,702 vs 46,081）。这说明“初始定义更短”不等于“整次任务更省”。

## 6. 思考题笔记

1. **新增工具为什么不用改 `agent_loop`？** 往登记表填好名字、描述、JSON Schema 和处理函数就行。`agent_loop` 只管取定义、调模型、转给 `execute`、回填结果。
2. **`../.env` 能过非空字符串检查，为什么还要拦？** Schema 只管格式（在 `ToolRegistry.execute` 查）；路径越界、符号链接、版本核对这些执行条件在 `path_for`、`save_plan` 里查。
3. **`tool_call_id` 和幂等键的区别？** `tool_call_id` 把单轮对话里的请求和返回对上号；幂等键是服务端用来识别同一笔业务操作别重复执行的。只靠工具名没法区分是新操作还是重试。
4. **接了 MCP 后多了哪些环节，为什么要保持长连接？** 多了客户端封装、传输层、JSON-RPC、`initialize` 握手、`tools/list` 和 `tools/call`。多轮循环里留着连接，省得每次调工具都重新启停握手。
5. **消息里有 Skill 正文能说明模型用了吗？** 不能，只能说明读到了。还得看后续有没有核对 3 公里上限、超限后有没有重查路线、`itinerary.md` 里有没有保留对照。
6. **版本冲突和请求超时有什么区别？** 冲突确定没写进去，超时不知道写没写进去。但两者下一步都是先 `read_plan` 看最新状态和版本号，再决定怎么改。
7. **进程内锁和临时文件替换为什么不算跨进程事务？** `threading.Lock` 只管当前进程内存，`os.replace` 只防写一半坏掉；多个进程同时读写还得靠文件锁或数据库事务。

## 参考资料

- [How-Agentic 第二章](https://datawhalechina.github.io/how-agentic/zh/#chapter02) · [正文源码](https://github.com/datawhalechina/how-agentic/blob/main/docs/zh/part01/chapter02.md) · [配套代码](https://github.com/datawhalechina/how-agentic/tree/main/code/chapter02)
- [Model Context Protocol 规范（2025-11-25）](https://modelcontextprotocol.io/specification/2025-11-25) · [Agent Skills 文档](https://agentskills.io/home) · [高德 MCP 快速接入](https://lbs.amap.com/api/mcp-server/gettingstarted)
- [Anthropic: Writing effective tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents)
