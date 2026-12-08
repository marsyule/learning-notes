# Task08 结营冲刺：综合项目开发与 Demo 复盘

> **状态说明**：本文为 Task08 结营综合项目 **DeepGBA** 的设计思路与阶段记录；最终完整 Demo 演示截图、真机跑通日志与结营复盘将随收尾进度持续补充。

## 1. 项目目标与选题方向：**DeepGBA**

**DeepGBA**（*An Asynchronous Hierarchical Agent for GBA Games* — *Think slowly. Act fast.*）是本次 DeepAgents In Action 课程的结营综合实战项目：基于 **Deep Agents** 构建一个能够自主理解目标、操作 GBA 模拟器（mGBA，首版聚焦《宝可梦 绿宝石》）并支持人工干预的游戏智能体。

- **核心目标**：不以“通关游戏”为目标，而是验证**具备任务规划、Skills、记忆与人机协作能力的高层 Agent，能够通过确定性 Controller 与真实游戏环境（mGBA）形成可验证的行动闭环**。
- **设计原则**：分层决策、异步协作、上下文隔离、按需加载知识、基于证据执行、可控自主性、最小闭环优先。

## 2. 核心架构与课程机制融合

DeepGBA 将课程前几章学到的核心机制拆解并落地到三层架构中：

```mermaid
flowchart TD
    U[User / HITL] --> R[Runtime]
    subgraph Cognitive[战略决策层]
        LLM[Deep Agents Planner]
        SK[Game Skills]
        MEM[Memory / VFS]
        TODO[TodoList]
        SK --> LLM
        MEM <--> LLM
        TODO <--> LLM
    end
    subgraph Tactical[战术决策层]
        JEV[Decision Loop / 视觉短动作闭环]
    end
    R --> LLM
    LLM -->|提交子目标| B[Shared State]
    B -->|游戏观察与反馈| LLM
    B -->|当前子目标| JEV
    JEV -->|动作提案| C[EmulatorClient / Controller]
    C -->|验证后状态| B
    C <--> E[mGBA Lua TCP Bridge]
```

课程核心机制在 DeepGBA 中的对应落地：

| 课程章节 | 核心机制 | 在 DeepGBA 中的应用 |
| --- | --- | --- |
| 第三章 | 虚拟文件系统与存储后端 | 工作区文件隔离、状态与实验日志落盘（JSONL / 存档管理） |
| 第四章 | 任务规划与分解 | 通过 `TodoListMiddleware` 与 `submit_goal` 通道进行事件驱动重规划 |
| 第五、六章 | 子 Agent 与异步执行 | 战略规划与低延迟决策通过共享状态 + `asyncio.Event` 异步解耦 |
| 第七章 | Skills 与渐进式披露 | System Prompt 保持通用，游戏知识收拢至 `skills/` 按需读取加载 |
| 第八章 | 长期记忆 | 跨任务沉淀游戏经验、失败复盘与状态快照 |
| 第九章 | Human-in-the-Loop | Controller 独占模拟器控制权，支持暂停/步进/存读档与人工介入边界 |

## 3. 阶段性实现与工程实践（持续更新）

- **模拟器通信闭环（已真机验证）**：基于 mGBA 0.10.5 内置 Lua 5.4 与 TCP 实现 `bridge/mgba.lua` 及异步 `EmulatorClient`，实测跑通帧步进精确控制、RAM 读取与截图落盘；同时封装了轻量的 `deepgba-mgba` MCP Server。
- **Deep Agents 规划与 Skills（已实测）**：基于 `deepagents` 验证了 `TodoListMiddleware` 与 `skills/` 渐进式披露加载（模型可按需 `read_file` 读取游戏技能），并通过 `RuntimeState` 版本校验防止过期计划被执行。
- **MVP 闭环迭代**：从最初“高层 LLM + System One 决策模型”双循环演进为 MVP 阶段先由视觉 LLM 直出受控短动作序列跑通闭环，降低联调复杂度，再逐步接入完整记忆与 HITL。

## 4. Demo 验证与踩坑复盘

> 待补充：最终 CLI 联调录屏/截图、完整闭环运行日志与结营演示复盘。

目前已记录的关键经验：
- `deepagents` 对 `SKILL.md` 的 frontmatter 格式敏感，格式错误会被静默跳过，需用单元测试兜底约束。
- 推理模型在多步规划时需预留足够的 `max_tokens`（实测 `>= 4096`），避免只输出推理过程而截断正文工具调用。
- 规划与执行必须做好计划版本（`plan_version`）与环境状态校验，避免模型思考期间画面已变化导致执行过期动作。

## 5. 参考资料

- [DeepAgents In Action 官方仓库](https://github.com/datawhalechina/deepagents-in-action)
- [DeepAgents In Action 在线阅读](https://datawhalechina.github.io/deepagents-in-action/)
- [第三章：虚拟文件系统与存储后端笔记](chapter03.md)
- [第四章：任务规划与分解笔记](chapter04.md)
- [第五章：子 Agent 与上下文隔离笔记](chapter05.md)
- [第六章：异步子 Agent 笔记](chapter06.md)
- [第七章：Skills 与渐进式披露笔记](chapter07.md)
- [第八章：长期记忆笔记](chapter08.md)
- [第九章：Human-in-the-Loop 笔记](chapter09.md)
