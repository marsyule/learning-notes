# 第五章：子 Agent 与上下文隔离

> **课程**：DeepAgents In Action · Task05  
> **版本范围**：Deep Agents v0.7  
> **学习方式**：理论学习、苏格拉底式讨论与实验分析  
> **课程来源**：[第五章官方教程](https://github.com/datawhalechina/deepagents-in-action/blob/main/content/ch05-subagents.md)

## 1. 子 Agent 的设计动机

### 1.1 上下文容量与上下文质量

即使 LLM 拥有足够大的上下文窗口，也不意味着它能够有效利用其中的全部信息。在长程任务中，多个相对独立的子任务共享同一个上下文，可能产生以下问题：

- 无关信息干扰当前任务的推理。
- 模型难以准确检索和利用相关信息。
- 大量中间工具结果占用上下文空间。
- 历史信息被反复处理，增加推理成本。

| 概念 | 含义 |
| --- | --- |
| Context Capacity | 模型能够容纳的信息量 |
| Context Quality | 上下文中信息的相关性、准确性与可利用程度 |

子 Agent 的核心价值不仅是缓解上下文容量限制，更重要的是提高任务相关信息的密度。

### 1.2 Context Quarantine

Context Quarantine（上下文隔离）是 Deep Agents 引入子 Agent 的核心设计动机。主 Agent 通过 `task` 工具委派任务，子 Agent 在独立上下文中完成任务，并将最终结果返回主 Agent。

```mermaid
flowchart TD
    P[主 Agent：规划与协调]
    P -->|委派| A[子 Agent A]
    P -->|委派| B[子 Agent B]
    A --> A1[独立上下文与工具调用]
    B --> B1[独立上下文与工具调用]
    A1 -->|精炼结论| P
    B1 -->|精炼结论| P
```

主 Agent 不需要处理所有子任务的中间信息，可以更加专注于全局规划、任务协调和结果整合。

### 1.3 上下文压缩与上下文隔离

| 维度 | Summarization | Context Quarantine |
| --- | --- | --- |
| 核心操作 | 压缩历史信息 | 隔离子任务信息 |
| 作用维度 | 时间维度 | 任务维度 |
| 主要目的 | 控制上下文长度 | 减少任务之间的干扰 |
| 潜在风险 | 摘要导致信息丢失 | 委派导致信息传递不完整 |

两种机制不能完全互相替代，但可以组合使用。子 Agent 执行复杂长程任务时，也可以使用上下文压缩。

### 1.4 多 Agent 的收益与代价

| 收益 | 代价 |
| --- | --- |
| 减少无关信息干扰 | Agent 间通信开销 |
| 提高任务专注度 | 重复的系统提示词 |
| 支持专业化分工 | 任务协调成本 |
| 支持不同模型与工具 | 公共背景可能被重复处理 |

多 Agent 不一定能够减少系统总 Token 消耗。其优化目标应该是任务质量、执行效率、经济成本与系统可靠性之间的平衡。

## 2. 上下文隔离与状态共享

### 2.1 消息与状态的区别

子 Agent 的内部消息不会自动合并到主 Agent 的消息历史中。但是，主 Agent 和子 Agent 可以通过 Backend 共享文件等资源。

```mermaid
flowchart TD
    P[主 Agent 上下文]
    C[子 Agent 上下文]
    P -->|task 委派| C
    C -->|ToolMessage 返回结论| P
    P <-->|读取与写入| F[共享 Backend]
    C <-->|读取与写入| F
```

| 信息 | 默认传递机制 |
| --- | --- |
| 子 Agent 内部消息 | 不自动传递 |
| 子 Agent 工具调用记录 | 不自动传递 |
| 子 Agent 最终回答 | task 的 ToolMessage |
| 虚拟文件更新 | Backend 或状态更新 |
| 子 Agent Todo 清单 | 独立管理 |

对于默认 StateBackend，子 Agent 的文件更新可以合并回主 Agent 的状态。但这并不意味着子 Agent 的整个 AgentState 都会返回给主 Agent。

### 2.2 三种隔离机制

| 隔离机制 | 目标 |
| --- | --- |
| Context Isolation | 减少任务之间的信息干扰 |
| Resource Isolation | 避免共享资源竞争 |
| Security Isolation | 防止越权访问与危险操作 |

**上下文隔离不等于资源隔离，也不等于安全隔离。**

例如，两个具有独立上下文的子 Agent 仍然可能修改同一个文件，产生覆盖或者更新冲突，具体行为取决于 Backend 的实现及状态合并机制。

可以通过独立工作目录、文件权限、写入协调或者沙箱等机制进一步实现资源与安全隔离。这一设计思想与 Git Worktree 的工作空间隔离具有一定相似性。

## 3. 子 Agent 的配置

### 3.1 声明式 SubAgent

Deep Agents 支持通过字典声明子 Agent。主要配置字段如下：

| 字段 | 是否默认继承 | 职责 |
| --- | --- | --- |
| name | — | 唯一标识 |
| description | — | 指导主 Agent 进行任务路由 |
| system_prompt | 否 | 定义子 Agent 的行为 |
| model | 是 | 指定推理模型 |
| tools | 是 | 指定自定义工具 |
| middleware | 否 | 扩展子 Agent 行为 |
| skills | 否 | 提供专业技能 |
| interrupt_on | 是 | 配置人工审批 |
| permissions | 是 | 配置文件系统权限 |
| response_format | 否 | 定义结构化输出 |

需要注意：

- `name`、`description`、`system_prompt` 为声明式子 Agent 的必填字段。
- 显式指定 tools 会替换继承的自定义工具，但不会因此移除默认中间件注入的文件工具。
- 显式指定 permissions 会整体替换继承规则，而不是合并。
- TodoListMiddleware 需要为子 Agent 独立配置。

### 3.2 为什么不继承 System Prompt？

主 Agent 通常负责理解用户目标、任务规划、协调与结果整合，而子 Agent 负责边界更加明确的专项任务。

子任务不一定比主任务简单，但其职责通常更加集中。因此，独立的 System Prompt 可以使 Agent 的行为指令与任务粒度相匹配，减少不相关的指令干扰。

### 3.3 General-purpose 子 Agent

Deep Agents 默认提供 general-purpose 子 Agent，主要用于通用任务委派与上下文隔离。

- 默认继承主 Agent 的模型、显式工具和 Skills。
- 使用自身的默认系统提示词。
- 不继承主 Agent 自定义的 System Prompt。
- 不自动继承主 Agent 额外添加的 TodoListMiddleware。

可以通过同名 SubAgent Spec 覆盖默认配置，也可以通过 Harness Profile 禁用。

### 3.4 CompiledSubAgent

CompiledSubAgent 可以将预先编译的 LangGraph 图封装为子 Agent，其 Graph State 必须包含 `messages` 字段。

| 类型 | 适用场景 |
| --- | --- |
| General-purpose | 通用任务与上下文隔离 |
| 声明式 SubAgent | 具有专业角色、模型和工具的开放任务 |
| CompiledSubAgent | 具有预定义步骤、分支及执行约束的工作流 |

```mermaid
flowchart TD
    P[主 Agent]
    P -->|task| A
    subgraph C[CompiledSubAgent]
        A[数据处理] --> B[LLM 分析]
        B --> D[程序校验]
        D --> E[返回结果]
    end
    E --> P
```

CompiledSubAgent 不要求整个工作流都是确定性的，可以在预定义 Graph 中嵌入 LLM 推理节点。这种设计能够让主 Agent 保持自主性，同时约束局部任务的执行过程。

## 4. 多 Agent 协作设计

### 4.1 模型路由

不同子 Agent 不需要使用相同能力或价格的模型。应该根据任务难度、领域能力、工具调用可靠性、延迟和错误成本进行模型分配。

| 任务类型 | 模型选择倾向 |
| --- | --- |
| 信息提取、格式转换 | 轻量模型 |
| 资料检索与整理 | 中等能力模型 |
| 科研分析与方法创新 | 强推理模型 |
| 全局规划与协调 | 综合能力较强的模型 |

这种思想属于 Model Routing（模型路由），目标是在满足任务质量要求的前提下，降低整体推理成本。

### 4.2 结构化通信

默认情况下，子 Agent 返回文本结果。通过 `response_format` 可以配置结构化输出，使子 Agent 在成功生成结构化响应后返回 JSON。

对于科研 Agent，可以定义以下结果字段：

| 字段 | 职责 |
| --- | --- |
| summary | 任务结论 |
| findings | 关键发现 |
| sources | 信息来源 |
| artifacts | 产物文件路径 |
| limitations | 不确定性与局限性 |

结构化输出可以降低主 Agent 解析结果的难度，但 Schema 合法不代表内容正确，仍然需要结果验证。

### 4.3 最佳实践

- Description 应明确描述适用场景，减少错误路由。
- System Prompt 应明确职责、执行要求与返回格式。
- 工具集和权限遵循最小权限原则。
- 大量原始资料保存至 Backend，只返回必要结论与证据路径。
- 对于固定流程，优先考虑预定义工作流，减少不必要的模型自主决策。

## 5. 课程实验：子 Agent 委派与上下文隔离

> 实验依据官方 Notebook 的 Offline 模式及其随附记录整理，尚未独立运行复现。以下代码为教学机制摘录，并非独立可运行的完整脚本。

[官方实验 Notebook](https://github.com/datawhalechina/deepagents-in-action/blob/main/notebooks/ch05/01-subagent-delegation.ipynb)

### 5.1 实验目的

1. 验证主 Agent 通过 task 委派给 researcher。
2. 验证子 Agent 内部工具记录不自动进入主 Agent 消息。
3. 验证 StateBackend 文件更新能够传递给主 Agent。
4. 验证主 Agent 主动读取文件后，文件正文才通过工具结果进入模型消息上下文。

### 5.2 实验方法

实验使用 ScriptedChatModel 代替真实 LLM，通过预定义规则返回模型响应。

| 组件 | 实现方式 |
| --- | --- |
| 模型响应 | 预设规则 |
| Agent Loop | 真实执行 |
| task 工具 | 真实执行 |
| lookup_case 工具 | 真实执行 |
| write_file / read_file | 真实执行 |
| StateBackend | 真实执行 |

这种方法能够排除模型推理的随机性，单独验证 Harness 的委派机制与状态传递行为。它不能证明真实 LLM 会主动进行合理的任务委派，也不能证明多 Agent 架构优于单 Agent。

### 5.3 实验案例

实验使用固定的 A/B 缓存方案资料。

| 指标 | 方案 A：实时汇总 | 方案 B：缓存 |
| --- | --- | --- |
| p95 延迟 | 420 ms | 95 ms |
| 错误率 | 0.4% | 0.6% |
| 数据更新 | 实时 | 每 5 分钟 |

任务约束：

- p95 延迟低于 150 ms。
- 数据最多延迟 5 分钟。
- 错误率低于 1%。

预期结论：方案 B 满足全部约束。

### 5.4 实验执行流程

```mermaid
sequenceDiagram
    participant P as 主 Agent
    participant C as researcher
    participant F as StateBackend

    P->>C: task 委派
    C->>C: lookup_case
    C->>F: write_file
    C-->>P: 简短结论与文件路径
    Note over P: 内部工具记录未自动传入
    P->>F: 第二轮 read_file
    F-->>P: 报告正文
```

### 5.5 核心实验代码

以下代码是官方实验的关键机制摘录，省略 ScriptedChatModel、lookup_case 等前置定义。

#### 创建主 Agent 与子 Agent

```python
from deepagents import create_deep_agent

researcher = {
    "name": "researcher",
    "description": "研究缓存方案并生成报告",
    "system_prompt": (
        "读取案例资料，比较方案，"
        "将报告写入虚拟文件系统，"
        "仅返回简短结论和文件路径。"
    ),
    "tools": [lookup_case],
}

agent = create_deep_agent(
    model=model,
    tools=[],
    system_prompt="将研究任务委派给 researcher。",
    subagents=[researcher],
)
```

主 Agent 的 `tools=[]` 仅表示未额外注册自定义工具，并不意味着没有 task 或文件操作等内置工具。

#### 验证消息隔离

```python
from langchain_core.messages import ToolMessage

parent_tools = [
    message.name
    for message in first_result["messages"]
    if isinstance(message, ToolMessage)
]

assert "task" in parent_tools
assert "lookup_case" not in parent_tools
assert "write_file" not in parent_tools
```

上述断言验证子 Agent 的内部工具记录没有自动进入主 Agent 的消息历史。

#### 验证文件状态共享

```python
REPORT_PATH = "/research/cache-choice.md"

report = first_result["files"].get(REPORT_PATH)

assert report is not None

report_text = report["content"]
```

Python 程序可以直接检查返回状态中的文件内容，但这不意味着主 Agent 的模型已经看到了文件正文。

#### 跨调用传递状态

```python
second_result = agent.invoke({
    "messages": [
        *first_result["messages"],
        {
            "role": "user",
            "content": f"请使用 read_file 读取 {REPORT_PATH}",
        },
    ],
    "files": first_result["files"],
})
```

本实验没有配置 Checkpointer，因此需要显式传递上一轮的 `messages` 和 `files`。如果仅传递 messages，模型虽然知道报告路径，但新的运行状态中并不存在该文件。

### 5.6 对照实验

| 实验条件 | 预期结果 |
| --- | --- |
| 保留 messages 与 files | 可以读取报告 |
| 仅保留 messages | 无法读取原报告 |
| 报告缺少关键证据 | 内容完整性断言失败 |

实验体现了一个重要原则：**知道资源的路径，不等于实际拥有或能够访问该资源。**

### 5.7 运行方式

官方实验支持 Offline 模式：

```bash
uv run --project notebooks --locked \
  python -m course_notebooks.run ch05-subagents
```

配置模型 API 后，可以使用 Live 模式：

```bash
uv run --project notebooks --locked \
  python -m course_notebooks.run ch05-subagents --mode live
```

Offline 主要验证框架机制，Live 则可以进一步观察真实模型的委派行为。

## 6. 个人思考：如何评估多 Agent 架构

> 本节是课程之外的实验设计思考，尚未实际开展对比实验。

多 Agent 架构并不必然优于单 Agent，需要通过受控实验进行评估。

### 6.1 实验指标

| 维度 | 评价指标 |
| --- | --- |
| 资源效率 | 总 Token 消耗、峰值上下文长度 |
| 时间效率 | 端到端运行时间 |
| 经济成本 | 模型调用总费用 |
| 最终质量 | 报告准确性、完整性与证据可靠性 |
| 过程质量 | 中间产物质量、子任务完成质量 |
| 系统可靠性 | 任务成功率与重复运行稳定性 |

### 6.2 控制变量

为了公平比较单 Agent 和多 Agent，应尽量保持以下条件一致：

- 模型及推理参数。
- 输入任务及研究资料。
- 工具能力与执行预算。
- 最终结果的验收标准。

同时进行多次重复实验，避免将 LLM 的随机性误认为架构带来的收益。如果需要评价异构模型路由，应将其作为独立实验变量，而不是与多 Agent 架构同时改变。

### 6.3 模型能力与 Harness 能力分离

| 实验层次 | 验证目标 |
| --- | --- |
| Scripted Model | 验证委派、工具执行与状态传递 |
| Real LLM | 验证任务理解、路由决策及结果质量 |

这种分层实验设计能够减少变量之间的混淆，帮助定位问题究竟来自模型能力，还是 Harness 的实现。

## 7. 总结

| 核心概念 | 设计原则 |
| --- | --- |
| Context Quarantine | 提高任务相关信息密度 |
| State Sharing | 消息隔离与状态共享可以共存 |
| SubAgent | 根据任务职责配置提示词、模型与工具 |
| CompiledSubAgent | 将预定义工作流封装为可委派组件 |
| Model Routing | 匹配任务需求与模型能力 |
| ScriptedChatModel | 排除模型随机性，验证框架机制 |

本章的核心收获：

- 上下文容量不等于上下文质量。
- 上下文隔离不等于资源隔离和安全隔离。
- 子 Agent 的划分应该依据任务边界，而不是简单依据任务难度。
- 多 Agent 架构的收益需要通过受控实验验证。
- 模型能力与 Agent Harness 能力应该分别评估。

第四章解决任务如何规划，第五章解决任务如何委派与隔离。两者结合，为构建具有专业化分工的长程 Agent 奠定基础。

## 参考资料

- [DeepAgents In Action 第五章](https://github.com/datawhalechina/deepagents-in-action/blob/main/content/ch05-subagents.md)
- [第五章实验 Notebook](https://github.com/datawhalechina/deepagents-in-action/blob/main/notebooks/ch05/01-subagent-delegation.ipynb)
- [Deep Agents Subagents 官方文档](https://docs.langchain.com/oss/python/deepagents/subagents)
