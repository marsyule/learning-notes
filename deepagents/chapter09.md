# 第九章：Human-in-the-Loop——从工具审批到 Agent 控制体系

## 1. HITL 的设计本质

Human-in-the-Loop（HITL，人在回路）允许 Agent 在执行过程中暂停，将部分决策权交还给人类，并在获得人类决策后恢复执行。

我认为，HITL 不仅是弥补模型能力不足的机制，也是控制 Agent 权限和明确现实责任边界的重要组成部分。

Agent 的自主性与人类控制需要保持平衡。

| 控制模式 | 优点 | 缺点 |
| --- | --- | --- |
| 全部工具需要审批 | 控制严格 | 严重影响长程任务效率 |
| 风险分级审批 | 兼顾自主性与安全性 | 需要合理设计风险规则 |
| 完全自主执行 | 人工干预少 | 缺少必要的授权与风险控制 |

对于实际科研任务，我更倾向于风险分级审批。

随着模型能力提升，人工介入的频率可能降低，但 HITL 不会因此完全失去价值。

原因在于：

- 能力边界：Agent 可能产生错误判断。
- 授权边界：Agent 知道如何执行，不代表拥有执行权限。
- 责任边界：现实世界中的高风险操作需要明确的责任主体。

## 2. Deep Agents 的 HITL 机制

### 2.1 interrupt_on 与条件中断

Deep Agents 使用 `interrupt_on` 为指定工具配置人工审批策略。

通过 `when` 条件谓词，可以根据工具参数判断本次操作是否需要人工审批，而不是无条件拦截所有同名工具。

例如，修改普通实验文件可以自动放行，但修改生产环境配置则需要审批。

### 2.2 四种人工决策

| 决策 | 行为 |
| --- | --- |
| approve | 使用原始参数执行工具 |
| edit | 使用人工修改后的参数执行工具 |
| reject | 跳过工具执行，将拒绝反馈交还模型 |
| respond | 跳过工具执行，将人工回答作为成功的工具结果 |

```mermaid
flowchart TD
    A[模型提出工具调用] --> B{是否需要审批}
    B -->|否| C[执行工具]
    B -->|是| D[Interrupt]
    D --> E[人工决策]
    E -->|Approve| C
    E -->|Edit| F[修改参数]
    F --> C
    E -->|Reject| G[返回拒绝反馈]
    E -->|Respond| H[返回人工工具结果]
    C --> I[Agent 继续执行]
    G --> I
    H --> I
```

Reject 与 Respond 的区别尤其重要。

两者都不会执行原工具，但 Reject 表示本次调用未获得许可，而 Respond 表示人类代替工具提供了有效结果。

例如，当用户不同意删除实验文件时，应当使用 Reject，而不是 Respond。

否则，成功状态的 ToolMessage 可能使模型错误理解操作已经完成。

这说明工具返回不仅需要自然语言信息，还需要清晰的结构化执行状态。

## 3. LangGraph 的中断与恢复原理

### 3.1 Checkpointer 的作用

普通 Python `input()` 或持续等待的异步函数依赖当前进程及其执行上下文，无法直接支持跨进程工作流恢复。

LangGraph 的设计是持久化图状态，而不是持久化 Python 调用栈。

当节点调用 `interrupt()` 时，运行时捕获特殊的中断异常，通过 Checkpointer 保存状态及恢复所需的信息，并将控制权交还给调用方。

```mermaid
flowchart TD
    A[执行图节点] --> B[interrupt]
    B --> C[运行时捕获中断]
    C --> D[Checkpointer 保存状态]
    D --> E[等待人工决策]
    E --> F[Command resume]
    F --> G[加载同一 Thread 的状态]
    G --> H[从中断节点开头重放]
    H --> I[interrupt 返回人工决策]
    I --> J[继续执行]
```

恢复所需的信息主要包括：

- Thread ID 与 Checkpoint ID。
- Agent State，包括消息及其他运行状态。
- 待执行节点与工作流进度。
- 待处理的 Interrupt 及对应恢复信息。

恢复必须使用正确的 `thread_id`。

如果使用持久化 Checkpointer，在满足运行环境等恢复条件的情况下，即使服务器进程重启，也可以恢复等待人工决策的工作流。

### 3.2 节点重放与幂等性

LangGraph 恢复时并不是从 `interrupt()` 的下一行直接继续，而是从发生中断的节点开头重新执行。

例如：

```python
def node(state):
    deduct_balance(100)
    decision = interrupt("是否继续执行？")

    if decision == "approve":
        execute_task()
```

由于扣款发生在中断之前，恢复时可能再次扣款。即使用户最终拒绝，已经发生的外部副作用也不会被 Checkpointer 自动撤销。

将副作用放在中断之后可以避免本次审批导致的提前执行，但不能完全避免故障重试引起的重复操作。

更可靠的方案是使用幂等键：

```python
def node(state):
    decision = interrupt("是否继续执行？")

    if decision == "approve":
        deduct_balance(
            amount=100,
            idempotency_key=state["operation_id"]
        )
        execute_task()
```

这里的 `operation_id` 应在首次执行之前生成并可靠保存，底层服务通过事务、唯一约束或其他机制保证同一逻辑操作不会重复产生副作用。

上述代码仅用于说明原理。

**工作流可恢复不等于外部操作具有 Exactly-once 保证。**

此外，使用底层 `interrupt()` 时还需要注意：

- 不要使用宽泛的异常捕获吞掉中断异常。
- 不要随意改变同一节点内多个中断的调用顺序。
- 并行中断应使用 Interrupt ID 映射恢复值。
- 对不能重复执行的操作设计独立的幂等机制。

## 4. Middleware 的执行边界

第四章讨论了 Node-style 与 Wrap-style Middleware 的区别。

对于 HITL，我倾向于使用 Node-style Middleware，因为人工审批应当具有独立的执行与恢复边界，而不需要 Wrap-style 的洋葱结构。

```mermaid
flowchart LR
    subgraph A[Node-style]
        direction TB
        M1[Model] --> H1[独立审批节点]
        H1 --> T1[Tools]
    end
    subgraph B[Wrap-style]
        direction TB
        W1[Before handler] --> W2[Model 或 Tool]
        W2 --> W3[After handler]
    end
```

Deep Agents 的工具审批机制在 `after_model` 中间件节点检查模型提出的工具请求。

此时模型生成的工具请求已经进入 State。恢复审批时，可以复用原有请求，而不必重新生成模型输出。

如果在 Wrap-style Middleware 的 `handler()` 之后调用 `interrupt()`，恢复时可能重放整个所在节点，进而重复模型调用或工具调用。

| 需求 | 推荐位置 |
| --- | --- |
| 工具调用审批 | interrupt_on / after_model |
| 最终结果审查 | Node-style |
| 缺失信息补充 | before_model 或独立节点 |
| 模型重试与降级 | Wrap-style |
| 缓存与调用转换 | Wrap-style |

这进一步印证了第四章的结论：Wrap-style 负责单次调用生命周期内的闭环控制，Node-style 负责具有独立执行边界的工作流步骤。

## 5. 个人设计：多层级风险审批

### 5.1 风险分级

对于 Coding Agent，可以根据操作性质及执行环境划分风险。

| 操作 | 通常风险 | 建议 |
| --- | --- | --- |
| 阅读普通项目文件 | 低 | 自动执行 |
| 修改源代码 | 中 | Git、测试、独立工作区 |
| 安装新依赖 | 视环境而定 | 沙箱内受控执行 |
| 删除原始实验数据 | 高 | 人工审批 |
| Git Commit | 低至中 | 根据任务策略执行 |
| Git Push | 中至高 | 根据目标仓库与分支控制 |
| 修改通用 System Prompt | 高 | 实验验证及审批 |

风险不是工具名称的固定属性，而是操作参数、执行环境、影响范围及可逆性的综合属性。

LLM 可以主动发现风险并提出审批申请，但强制审批规则和权限检查应当由确定性程序执行。

Agent 不应该拥有绕过自身安全限制的权限。

### 5.2 从工具审批扩展到计划审批

如果一个科研 Agent 准备执行耗时十小时的实验，即使所有工具调用都是安全的，实验方案仍然可能存在理论错误，并浪费大量 GPU 资源。

因此，工具级安全不等于任务级正确。

我认为 HITL 应当扩展至三个层级。

| 层级 | 审批内容 |
| --- | --- |
| Task-level | 任务目标、预算与资源使用 |
| Plan-level | 理论基础、实验设计、执行方案 |
| Tool-level | 具有高风险或外部副作用的操作 |

```mermaid
flowchart TD
    A[科研目标] --> B[理论分析与实验设计]
    B --> C[计划及资源预算]
    C --> D{人工审批}
    D -->|Reject| B
    D -->|Edit| C
    D -->|Approve| E[异步执行]
    E --> F{风险与计划变更检查}
    F -->|需要重新审批| C
    F -->|正常执行| G[实验结果验证]
    G --> H{满足验收条件}
    H -->|是| I[结果交付]
    H -->|否| B
```

在长程科研实验开始前，Agent 应当说明实验计划、理论依据、资源预算及验收标准。

人类批准计划后，Agent 可以在授权范围内自主执行普通工具，避免频繁打扰用户。

如果发生重大计划变更、预算超支或新的高风险操作，则应当重新申请审批。

这种设计将任务规划、异步子 Agent 与 HITL 结合为一个完整的科研执行流程。

## 6. 审批的时效性与环境一致性

假设 Coding Agent 提交了修改文件的审批申请，但在等待人工决策的过程中，另一个 Agent 已经修改了该文件。

此时不应该直接执行之前申请的操作，因为审批时依赖的环境可能已经发生变化。

这一问题类似于 TOCTOU（Time of Check to Time of Use）。

### 6.1 版本绑定审批

审批记录应当绑定具体的操作参数和环境版本。

例如：

```json
{
  "approval_id": "approval_001",
  "agent_id": "coding_agent",
  "task_id": "task_001",
  "action": "edit_file",
  "arguments": {
    "path": "/workspace/train.py"
  },
  "expected_file_hash": "abc123",
  "expected_commit": "commit_v1",
  "status": "approved"
}
```

以上为个人提出的简化审批记录设计，不是框架原生格式。实际系统还需要记录完整操作参数、审批人、授权范围、有效期限及执行状态。

```mermaid
flowchart TD
    A[提交审批申请] --> B[绑定参数与环境版本]
    B --> C[等待人工批准]
    C --> D{环境是否仍然一致}
    D -->|是| E[受控执行]
    D -->|否| F[原审批失效]
    F --> G[重新规划与申请审批]
```

执行前应由确定性程序验证审批内容与实际环境是否一致。

此外，还需要通过锁、事务或条件写入等机制，防止检查之后、真正执行之前再次发生环境变化。

人类批准的是特定条件下的一次操作授权，而不是允许 Agent 在任意环境中无限期执行该操作。

## 7. 多 Agent 系统中的集中审批

在异步多 Agent 系统中，科研 Agent、Coding Agent、实验执行 Agent 和 Memory Agent 都可能产生人工审批请求。

我认为应当允许子 Agent 主动提出审批，但通过统一审批中心管理请求和人工决策。

```mermaid
flowchart TD
    U[用户] <--> H[统一审批中心]
    P[主协调 Agent] --> A[Research Agent]
    P --> B[Coding Agent]
    P --> C[Experiment Agent]
    P --> D[Memory Agent]
    A --> H
    B --> H
    C --> H
    D --> H
    H --> S[审批状态存储]
    S --> T[权限与版本检查]
    T --> R[任务恢复与调度]
```

各组件的职责应当明确分离：

| 组件 | 职责 |
| --- | --- |
| 子 Agent | 发现风险并提出审批 |
| 审批中心 | 请求管理、权限检查及人工决策 |
| 主 Agent | 调整全局计划 |
| 调度器 | 管理任务依赖与执行状态 |
| 人类 | 对需要授权的决策负责 |

某个子 Agent 等待审批时，不应该阻塞其他无关 Agent。

结合第四章提出的任务 DAG，可以让依赖于待审批任务的后续节点暂停，而其他无依赖关系的节点继续执行。

共享资源的访问冲突，则应通过独立工作区、版本检查或确定性并发控制解决，而不是仅依赖 Agent 自觉避免修改相关环境。

### 7.1 任务状态机

对于具有人工审批能力的异步任务，应当增加独立的 AwaitingApproval 状态。

```mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Running
    Running --> AwaitingApproval
    AwaitingApproval --> Running
    Running --> Verifying
    Verifying --> Success
    Verifying --> Running
    Running --> Failed
    Running --> Cancelled
    AwaitingApproval --> Cancelled
    Success --> [*]
    Failed --> [*]
    Cancelled --> [*]
```

这是个人提出的业务状态机设计，并非 Deep Agents 原生状态枚举。

同一个任务可以经历多次审批，局部审批完成并不代表整个任务完成。

只有全部必要步骤执行完毕，并满足最终验收条件，才能将任务标记为 Success。

## 8. 课程实验：工具审批与执行恢复

> 本节依据官方 Notebook 整理实验设计与预期现象，未附个人运行日志，因此不将预期结果表述为已经独立验证的结果。

课程通过教学工具模拟邮件发送和人工输入，验证 HITL 的实际行为。

其中，`send_email` 只将调用参数记录到内存列表，不会发送真实邮件；`ask_user` 用于模拟需要人工回答的占位工具。

运行命令：

```bash
uv run --project notebooks --locked \
  python -m course_notebooks.run ch09-human-in-the-loop
```

实验统一验证以下场景：

| 实验场景 | 预期行为 |
| --- | --- |
| Interrupt | 存在工具请求，但工具尚未执行 |
| Approve | 按原参数执行一次 |
| Edit | 按修改后的参数执行一次 |
| Reject | 工具不执行，返回拒绝反馈 |
| Respond | 工具不执行，人工回答成为成功结果 |
| 批量审批 | 人工决策与工具请求按顺序对应 |
| 决策数量不匹配 | 框架报告不合法的恢复输入 |
| 多次中断 | 第一次恢复后仍可进入下一次审批 |

### 实验验证方法

不能仅根据 Agent 最终声称“邮件已成功发送”判断实验是否通过。

应当检查以下证据：

| 验证对象 | 验证内容 |
| --- | --- |
| Agent State | 模型提出的实际工具请求 |
| Interrupt | 是否在工具执行前暂停 |
| Execution Records | 工具执行次数及真实参数 |
| ToolMessage | 成功或错误状态、结果与调用 ID |
| Checkpoint | 暂停位置与后续恢复状态 |

```mermaid
flowchart TD
    A[模型工具请求] --> B[人工决策]
    B --> C[框架处理审批]
    C --> D[实际执行记录]
    C --> E[ToolMessage]
    C --> F[Checkpoint]
    D --> G[确定性验证]
    E --> G
    F --> G
    G --> H[判断是否通过]
```

默认 Offline 模式使用脚本模型安排工具调用，但审批中间件、工具函数、Checkpointer 及恢复流程真实执行。

因此，实验验证的是框架的审批和恢复机制，不代表真实模型的决策能力，也不能证明外部邮件系统具备 Exactly-once 执行保证。

本实验最重要的启发是：验证对象应当是系统的实际行为，而不是模型对系统行为的描述。

## 9. 总结

HITL 不仅是一种工具审批功能，更是一种 Agent 工作流控制机制。

我的主要收获是：

- 模型能力提高可以减少人工干预，但不能消除授权和责任边界。
- 人工审批应当覆盖任务、计划和工具三个层级。
- LangGraph 恢复的是图状态，而不是 Python 调用栈。
- 节点重放要求对外部副作用进行幂等性设计。
- Node-style Middleware 更适合具有独立恢复边界的人工审批。
- 审批应当绑定具体操作、权限及环境版本。
- 多 Agent 系统应通过集中审批和任务依赖管理实现局部阻塞。
- 系统是否成功应由实际执行证据和确定性验收条件决定。

## 参考资料

- [第九章官方教程](https://github.com/datawhalechina/deepagents-in-action/blob/main/content/ch09-human-in-the-loop.md)
- [第九章课程实验](https://github.com/datawhalechina/deepagents-in-action/blob/main/notebooks/ch09/01-tool-approval-and-resume.ipynb)
- [Deep Agents Human-in-the-Loop](https://docs.langchain.com/oss/python/deepagents/human-in-the-loop)
- [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
