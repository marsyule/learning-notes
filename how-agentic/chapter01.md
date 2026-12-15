# 第一章：认识智能体——从 Agent Loop 到 Harness

> **课程**：How-Agentic · 第一章  
> **学习状态**：已完成原理梳理与课后思考题整理  
> **资料依据**：[课程第一章](https://datawhalechina.github.io/how-agentic/zh/#chapter01) · [原始 Markdown](https://github.com/datawhalechina/how-agentic/blob/main/docs/zh/part01/chapter01.md) · [配套代码](https://github.com/datawhalechina/how-agentic/tree/main/code/chapter01)  
> **内容边界**：归纳课程核心机制与个人思考题；标注“工程延伸”的内容用于完善架构视野，不代表教材代码已经实现。

## 0. 核心结论

对于 LLM 驱动的智能体（Agent），可以用一条简化关系理解其核心组成（非严格数学定义，也不意味着所有智能体都必须基于 LLM）：

> **Agent ≈ LLM + Harness**（面向目标与环境持续交互，通过执行反馈调整后续决策的系统）

本章贯穿始终的核心设计问题是：**哪些决定应该交给模型，哪些机制和约束应该由程序负责？**

由此引出三条关键认知边界：

1. **决策权 ≠ 执行权限**：模型通过 Function Calling 提出操作请求，但是否合法、是否允许执行由 Harness 决定。
2. **终止（Termination） ≠ 完成（Completion）**：循环结束只说明模型停止请求工具或触及上限，不自动证明结果满足要求，仍需验证（Verification）。
3. **感知工具 ≠ 拥有信息**：知道文件路径或收到“读取成功”不足以支撑决策，必须将有效文件内容作为工具结果注入上下文。

---

## 1. 智能体的运行闭环与组件分工

**智能体（Agent）定义**：一种面向目标并与环境交互的系统，能够持续获取环境信息、选择并执行行动，再根据执行反馈调整后续决策。对于 LLM 驱动的 Agent，通常由 `LLM + Harness` 协同构成（并非所有智能体都必须基于 LLM）。

### 1.1 感知、决策、行动与反馈

| 环节 | 含义 | 文件整理示例 |
| --- | --- | --- |
| Goal（目标） | 给出任务方向与约束 | 图片和文档分别存放，不覆盖文件 |
| Perception（感知） | 获取环境信息 | 查看文件列表、目录结构 |
| Reasoning / Decision（思考与决策） | 基于目标及已有信息选择行动 | 判断文件类别、确定目标目录 |
| Action（行动） | 执行具体操作 | 创建目录、移动文件 |
| Observation / Feedback（观察与反馈） | 获取行动结果并用于后续判断 | 移动成功、权限不足、同名冲突 |

**观察**强调获得了什么信息，**反馈**强调信息如何影响下一步决策；读取文件列表本身也可以是一次工具行动，其结果再反过来用于感知环境。

### 1.2 LLM 与 Harness 分层架构

**Agent Harness（运行系统）定义**：围绕模型构建的运行支撑系统，承担输入组织、模型调用、工具执行协调、结果反馈、状态管理与运行约束等职责，使模型的输出能够转化为持续的任务行动。

系统中的核心角色分工：

- **LLM**：负责理解任务、分析材料、选择下一步行动并生成回答。
- **Tool**：实现与外部环境交互的具体能力（如文件读取、网页搜索）。
- **Environment**：工具所操作或访问的外部对象及其运行条件。

```text
Agent System
├── LLM                       # 理解、推理、决策、生成
└── Harness
    ├── Agent Loop             # 核心控制流程
    ├── Model Client           # 模型请求与响应
    ├── Tool Registry          # 工具注册与描述
    ├── Tool Dispatcher        # 工具解析、校验、调度
    ├── Tool Implementations   # 具体执行能力
    ├── Context / State        # 上下文、任务状态
    ├── Permission / HITL      # 权限与人工审批
    ├── Verification / Recovery# 验证与恢复
    └── Logging / Budget       # 日志、额度及成本管理
```

> 以上为广义工程架构示意（组件划分因系统而异），本章仅实现其中的基础部分。

**Harness Engineering（工程延伸）**：通过优化工具设计、上下文组织、权限机制和验证策略，让同一 LLM 更稳定、低成本地完成任务。

---

## 2. Agent Loop 与上下文流转

### 2.1 核心循环与最小实现

**Agent Loop（智能体循环）定义**：Harness 中持续推进任务的核心控制机制，将模型调用、行动选择、工具执行与结果回传组织为反复运行的过程，使模型能够利用最新反馈决定下一步，直到满足停止条件。

```mermaid
flowchart TD
    A[初始化任务与上下文] --> B[调用 LLM]
    B --> C[保存模型消息]
    C --> D{包含工具请求?}
    D -->|是| E[调度并执行工具]
    E --> F[将工具结果写入消息历史]
    F --> B
    D -->|否| G[返回回答]
    G -.-> H[检查任务完成质量]
```

> 图中虚线质量检查为工程验收建议，本章最小循环未包含独立验收模块；异常、取消与上限退出路径略去。

等价核心逻辑示意（假设 `model(messages)` 返回已规范化的 `assistant` 消息字典，非完整项目源码）：

```python
def agent_loop(messages, model, run_tool, max_calls=6):
    for step in range(max_calls):
        response = model(messages)
        messages.append(response)
        requests = response.get("tool_calls") or []
        if not requests:
            return response.get("content") or ""
        for request in requests:
            messages.append(dict(
                role="tool",
                tool_call_id=request["id"],
                content=run_tool(request),
            ))
    raise RuntimeError("Model call limit reached")
```

运行细节与边界：

- **批量与关联**：一次模型调用可返回多个工具请求，本章依次执行，并通过 `tool_call_id` 关联结果与原请求。
- **额度控制**：本章限制模型调用 6 次、工具调用 8 次、实际网页搜索 4 次；后两项在 `run_tool` 内通过 `counts` 控制，搜索超额返回错误反馈，模型或工具超限则抛出异常。
- **与 ReAct 的关系**：ReAct 是“推理与行动交替”的方法范式，Agent Loop 是工程控制机制，两者并不等价；Agent Loop 同样可承载规划、反思等其他策略，且不要求暴露模型内部思维链。

| 状态概念 | 含义 |
| --- | --- |
| Termination（停止） | 运行结束（无工具请求正常返回，或异常/超限终止） |
| Completion（完成） | 产出实际满足任务要求 |
| Verification（验收） | 核查结果是否满足约束，必要时触发重试或重规划 |

### 2.2 Function Calling 与权限边界

Function Calling 是模型以结构化形式（工具名、参数、调用 ID）提出请求的接口机制，**模型输出调用请求并不等于函数已经被执行**。

```text
Tool Definition → LLM → Tool Call → Dispatcher → Tool Function
                        ↑                              │
                        └── 下一次模型输入 ← Tool Result ┘
```

| 阶段 | 职责 |
| --- | --- |
| Tool Definition | 向模型声明可用工具与参数约束 |
| Tool Call | 表达模型期望执行的操作 |
| Dispatcher | 解析、校验并路由请求（不能仅依赖模型自觉遵守说明） |
| Tool Function | 实际执行外部交互 |
| Tool Result | 将执行结果或错误信息回传给程序 |

**HITL（Human-in-the-Loop，工程延伸）**：在删除文件等高风险操作前，Harness 可暂停等待人工确认。审批交互本身不必作为工具消息进入上下文，批准或拒绝的结果可由 Harness 组织为反馈或直接改变运行状态（本章未实现独立 HITL 流程）。

### 2.3 上下文（Context）与反馈传递

**上下文（Context）定义**：模型在当前这一次调用中获得、可用于生成输出的全部输入信息，典型包括系统指令、用户任务、历史消息、工具结果以及工具定义。

| 角色/字段 | 作用 |
| --- | --- |
| `System` | 行为规范与约束边界 |
| `User` | 本次任务与用户要求 |
| `Assistant` | 历史回答及工具调用请求 |
| `Tool` | 具体工具执行结果 |
| `Tool Definitions` | 工具能力及参数约定（通常通过 API 独立字段传入） |

多轮传递过程示意：

```text
调用 1：System + User + Tools
         ↓ 模型请求读取 A.md / B.md
         ↓ 程序执行并获取文件内容
调用 2：System + User + Assistant(tool_calls)
       + Tool(A.md 内容) + Tool(B.md 内容) + Tools
```

**上下文工程（Context Engineering，工程延伸）定义**：围绕目标任务，在有限的上下文窗口与成本预算内，系统性地选择、组织、更新、检索和压缩模型输入，使模型在每一步都能获得足够且相关的信息来做出决策。

---

## 3. Workflow 与 Agentic 的设计取舍

二者的本质区别在于**任务推进路径的决策权归谁**，而非是否使用了 LLM 或工具：

| 维度 | Workflow | Agentic 系统 |
| --- | --- | --- |
| 步骤与流转 | 主要预先编排 | 模型依据执行反馈动态决定 |
| 工具调用 | 多数由程序固定安排 | 模型选择工具及参数 |
| 适用场景 | 稳定、清晰、确定性高的流程 | 开放、需要探索与多步调整的任务 |
| 可控性与成本 | 更容易预测 | 取决于模型动态决策 |

```text
Workflow: 读取 → 搜索一次 → 生成回答
Agentic:  模型决策 → 执行 → 反馈 → 模型重新决策 → ...
```

两者并非非此即彼：Workflow 也可包含分支、循环与模型判断，Agent 也可调用确定性工作流。工程实践通常是**确定性操作与安全预算交由程序约束，开放式语义判断与探索交由模型**。

---

## 4. 本章案例与代码映射：杭州旅行助手

### 4.1 任务设定与示例轨迹

- **输入文档**：`A.md`（用户偏好：历史文化、博物馆、自然风景、公共交通、步行限制）与 `B.md`（约束：杭州两日游、1 人、预算约 1500 元、次日 17:00 前取行李）。
- **工具与交付**：提供 `read_document` 和 `search_web`，最终交付含路线、交通、预算、待确认事项及真实搜索来源的方案。

教材中的一次示例运行轨迹（非程序硬编码的四步流程，随输入与反馈动态变化）：

| 模型调用 | 行为 |
| --- | --- |
| 第 1 次 | 请求读取 `A.md`、`B.md` |
| 第 2 次 | 结合偏好与约束搜索候选景点资料 |
| 第 3 次 | 补充交通及参观信息 |
| 第 4 次 | 不再请求工具，生成最终旅行方案 |

> 生成结果后仍需人工或程序核验预算、步行限制、取行李时间、路线可行性与引用来源；日期未定时不应声称特定日期开放情况已确认。

### 4.2 教材代码职责划分

| 组件 | 职责 |
| --- | --- |
| `SYSTEM` / `TASK` | 行为规则与用户任务描述 |
| `TOOLS` | 工具名称、功能说明与参数 Schema |
| `call_model(messages, config)` | 组装 API 请求、发送消息与工具定义并解析响应 |
| `read_document(name)` / `search_web(client, query)` | 封装本地文档读取与网页搜索能力 |
| `run_tool(call, search_client, counts)` | 解析参数、合法性检查、控制额度并序列化返回结果 |
| `agent_loop(messages, model, run_tool)` | 串联模型调用、工具调度与消息反馈 |
| `messages` / `counts` | 维护对话历史与调用计数 |
| `main()` | 初始化客户端和状态，绑定回调后启动循环 |
| `answer.md` / `messages.json` | 落盘最终回答与消息轨迹（异常退出也尝试保存轨迹） |

在 `main()` 中通过回调包装具体模型与工具资源，使 `agent_loop()` 与具体 API 或工具实现解耦。

---

## 5. 思考题与解答

以下六题对应课程思考题顺序，保留核心答题思路并补充工程细节：

**思考题 1｜感知、决策与行动：文件整理中的列表查看、类别判断与移动有何作用？为什么还要回传移动结果？**  
查看列表用于获取文件名和目录结构，属于感知；根据类别决定目标位置属于决策；移动文件属于行动。模型发出的只是操作请求，实际可能因权限不足、文件不存在或同名冲突而失败，因此必须回传结果，模型才能依据新状态继续整理、调整操作或向用户求助（执行前也可按需经 Harness 的 HITL 审批，审批过程本身无需进入上下文）。

**思考题 2｜模型与程序：哪个函数执行模型提出的文件读取请求？为什么工具说明本身无法读取文件？**  
由 `run_tool()` 解析并校验工具调用请求后，调度 `read_document()` 完成实际读取并序列化结果。工具说明只是告知模型“有哪些能力、需要什么参数”，LLM 通过 Function Calling 输出结构化请求，自身不具备读写文件的执行能力，必须交由具备环境权限的程序执行。

**思考题 3｜上下文与反馈：两份文件内容如何进入下一次模型调用？只回传成功状态是否足够？**  
循环先将包含 `tool_calls` 的 `assistant` 消息写入 `messages`，执行后再把每个文件内容封装为 `role="tool"`、带有对应 `tool_call_id` 的消息追加进去，从而进入下一次模型输入。只返回“读取成功”不够，因为模型无法凭状态字面获知具体偏好，必须把原文或有效提取信息一并传回。

**思考题 4｜循环与结果：`agent_loop` 何时返回回答？为什么还要检查生成的旅行建议？**  
当模型正常响应且不包含 `tool_calls` 时，返回 `content` 并正常退出；若达到调用上限则会触发异常终止。循环正常结束只说明模型选择停止调用工具，不保证结果满足预算、步行、取行李时间及真实引用要求，因此仍需核验并在必要时修正。

**思考题 5｜Workflow 与 Agentic：预设“读取 → 一次搜索 → 生成”流程与本章循环有何区别？模型决定哪些事项？**  
预设流程的流转路径由代码写死；本章 `agent_loop` 允许模型依据最新反馈动态调整下一步，具备更强的开放探索能力。模型决定是否调工具、选哪个工具、传什么参数、是否继续补充查询以及何时收尾作答；程序则提供工具能力、执行校验、权限边界与调用额度上限。

**思考题 6｜系统组成：Agent Loop 与 Harness 是什么关系？循环之外的模型调用与工具函数负责什么？**  
Agent Loop 是 Harness 内部推进任务的核心控制流程，Harness 则是围绕模型提供输入组织、工具调度、状态与预算控制的完整运行系统。循环之外，`call_model()` 负责通信与响应处理，`run_tool()` 负责参数校验与分发，具体工具函数负责环境交互；这种职责分离让替换模型、扩展工具或升级上下文管理时无需改动核心循环。

---

## 6. 总结与延伸地图

1. **控制流与能力解耦**：`agent_loop` 只维护“请求 → 执行 → 反馈”循环，模型适配、工具实现、额度与权限约束全部下沉到 Harness 外围组件。
2. **明确人机权责边界**：把动态语义探索交给模型，把合法性校验、高风险审批与运行预算交给程序。
3. **建立验证意识**：结构化工具请求不等于成功执行，模型自然停止也不等于任务高质量完成。

后续章节将进一步展开的能力模块：

| 概念 | 解决的核心问题 |
| --- | --- |
| MCP | 标准化连接外部工具与服务 |
| Agent Skills | 组织可复用的任务指导与配套资源 |
| Context Engineering | 在有限窗口内高效选择、组织和压缩信息 |
| RAG | 按需检索外部知识并注入模型 |
| Memory | 跨轮次、跨任务的长期信息持久化与复用 |
| Planning | 复杂长程任务的步骤拆解与调度 |
| Verification / Recovery | 执行结果的自动验收与失败恢复 |

## 参考资料

- [Datawhale《How-Agentic》在线阅读：第一章](https://datawhalechina.github.io/how-agentic/zh/#chapter01)
- [How-Agentic 第 1 章正文源码](https://github.com/datawhalechina/how-agentic/blob/main/docs/zh/part01/chapter01.md)
- [第 1 章配套代码说明](https://github.com/datawhalechina/how-agentic/blob/main/code/chapter01/README.md)
- [ReAct: Synergizing Reasoning and Acting in Language Models](https://arxiv.org/abs/2210.03629)
- [Anthropic: Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
