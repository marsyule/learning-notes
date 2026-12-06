# LangGraph 架构学习笔记：从 StateGraph 到 Pregel Runtime

> 学习日期：2026-12-07  
> 学习目标：从软件架构角度理解 LangGraph 的核心抽象、状态管理、运行机制、控制流原语与持久化设计。

## 1. LangGraph 的设计定位

LangGraph 本质上是一个支持有状态计算、循环控制流、并行调度和持久化执行的图计算框架。

LangGraph 本身并不依赖 LLM 才能工作。LLM 只是计算图中可以使用的一种计算单元。

在 LangChain 生态中，三个框架具有不同的职责。

| 框架 | 定位 | 核心职责 |
| --- | --- | --- |
| LangGraph | Runtime | 状态管理、工作流调度、持久化恢复 |
| LangChain | Framework | 模型、工具、消息、Agent Loop |
| Deep Agents | Harness | 规划、文件系统、子 Agent、Skills、Memory |

```mermaid
flowchart TD
    A[Agent Application]
    B[Deep Agents Harness]
    C[LangChain Agent Framework]
    D[LangGraph Runtime]
    A --> B --> C --> D
```

LangGraph 并不负责决定 Agent 应当具备怎样的智能，而是负责让 Agent 的执行过程具有明确的结构、状态和恢复机制。

## 2. 整体架构与核心类

从逻辑上，可以将 LangGraph 划分为四个部分。

```mermaid
flowchart TD
    subgraph Definition[图定义层]
        SG[StateGraph]
        SS[State Schema]
        N[Node]
        E[Edge]
        SS --> SG
        N --> SG
        E --> SG
    end

    SG -->|compile| CG[CompiledStateGraph]

    subgraph Runtime[运行时层]
        P[Pregel]
        PN[PregelNode]
        P --> PN
    end

    CG -->|继承| P

    subgraph StateManagement[状态管理]
        CH[BaseChannel]
        R[Reducer]
        R -->|更新策略| CH
    end

    subgraph Persistence[持久化基础设施]
        CP[BaseCheckpointSaver]
        ST[BaseStore]
    end

    P --> CH
    P --> CP
    P --> ST
```

该图表示概念层面的组件关系，而非严格的 UML 类依赖图。

| 类或抽象 | 核心职责 |
| --- | --- |
| StateGraph | 构建计算图 |
| CompiledStateGraph | 提供可执行图接口 |
| Pregel | 图计算与任务调度 |
| PregelNode | 运行时计算单元 |
| BaseChannel | 状态字段及内部通信的管理 |
| Reducer | 状态合并策略 |
| Command | 动态控制流与状态更新 |
| Send | 动态任务分发 |
| Runtime | 运行时依赖注入 |
| BaseCheckpointSaver | 检查点存取 |
| BaseStore | 跨线程数据存储 |
| StateSnapshot | 工作流状态的上层视图 |

## 3. StateGraph：定义与执行分离

LangGraph 将图的构建阶段与执行阶段进行了分离。

```mermaid
flowchart LR
    A[StateGraph Builder]
    B[注册 Schema]
    C[注册 Node 与 Edge]
    D[compile]
    E[CompiledStateGraph]
    F[Pregel Runtime]

    A --> B --> C --> D --> E --> F
```

### 3.1 StateGraph

StateGraph 是 Builder，负责声明：

- State Schema：工作流的数据结构。
- Node：工作流中的计算逻辑。
- Edge：节点之间的控制流关系。
- Input / Output Schema：图的输入输出接口。
- Context Schema：运行时依赖的结构。

StateGraph 本身不是可执行图。

### 3.2 CompiledStateGraph

调用 `compile()` 后，StateGraph 转换为 CompiledStateGraph。

CompiledStateGraph 继承 Pregel，并提供以下接口：

| 接口 | 职责 |
| --- | --- |
| invoke / ainvoke | 同步或异步执行 |
| stream / astream | 流式执行 |
| get_state | 查询当前状态 |
| get_state_history | 查询历史状态 |
| update_state | 从外部提交状态更新 |
| get_graph | 获取图结构 |

这里的编译并非生成机器码，而是将图定义转换为运行时可以调度的计算节点、Channel 和控制流结构。

这种设计体现了定义与执行分离的思想。

## 4. State、Node 与 Edge

### 4.1 三个核心抽象

| 抽象 | 本质 |
| --- | --- |
| State | 数据 |
| Node | 计算 |
| Edge | 控制流 |

传统程序中，函数往往需要同时负责数据处理、参数传递和调用其他函数。

LangGraph 将这些职责进行了拆分。

```mermaid
flowchart TD
    S[Shared Graph State]
    A[Planner]
    B[Researcher]
    C[Verifier]

    S <-->|读取与提交更新| A
    S <-->|读取与提交更新| B
    S <-->|读取与提交更新| C

    A -->|Edge| B
    B -->|Edge| C
    C -->|验证失败| A
    C -->|验证成功| D[END]
```

Node 通常读取当前状态并返回部分更新，而不是直接修改整个共享状态，也不需要直接调用下一个 Node。

Edge 描述执行关系，Pregel 负责实际调度。

### 4.2 为什么采用共享 State？

这是我在学习过程中比较困惑的一个设计。

传统函数式数据流倾向于让上一个节点的输出成为下一个节点的输入，而 LangGraph 使用图级别的共享状态。

| 维度 | 独立输入输出模型 | 共享 State 模型 |
| --- | --- | --- |
| 数据传递 | 节点之间显式传递 | 通过共享状态交换 |
| 节点依赖 | 输入输出契约 | State 字段契约 |
| 历史信息 | 逐级传递或额外查询 | 从 State 中按需获取 |
| 循环工作流 | 需要组织状态传递 | 更容易表达状态演化 |
| 模块隔离 | 较为自然 | 需要主动设计 |
| 持久化恢复 | 需要额外机制 | 可以统一管理 |

共享状态对于具有大量历史信息、循环控制流和人工审批机制的 Agent 特别有价值。

但如果所有组件无节制地向 State 添加字段，也可能产生类似全局变量滥用的问题。

因此，State 应当只保存工作流真正需要的状态。

## 5. Shared State Schema 的构建机制

### 5.1 Schema 是共享的，但可以分散声明

LangGraph 支持主 State Schema、图输入输出 Schema，以及各节点的局部输入 Schema。

例如：

| Schema | 声明字段 |
| --- | --- |
| OverallState | question, result |
| PlannerState | question, plan |
| ResearcherState | plan, evidence |

在构建阶段，StateGraph 会提取这些 Schema 对应的 Channel 定义，并将其注册到全局 Channel 集合。

```mermaid
flowchart TD
    A[OverallState]
    B[PlannerState]
    C[ResearcherState]

    A --> D["_add_schema()"]
    B --> D
    C --> D

    D --> E[统一 Channel Registry]

    E --> F[question]
    E --> G[plan]
    E --> H[evidence]
    E --> I[result]
```

StateGraph 源码中的两个重要属性：

| 属性 | 职责 |
| --- | --- |
| schemas | 记录每个 Schema 对应的 Channel 定义 |
| channels | 维护整个图的 Channel 集合 |

因此，所谓共享 Schema，实际上是在构建阶段进行字段级注册与合并。

它并不是将多个 TypedDict 动态合成为一个新的 TypedDict。

如果不同 Schema 对同名字段提供了不兼容的 Channel 定义，可能发生注册冲突。源码对默认 LastValue 声明存在特殊处理，因此不能将这一机制理解为严格的全局类型检查。

### 5.2 节点输入 Schema 与全局 State

Node 可以声明自己需要读取的字段。

| 字段 | Planner | Researcher | 全局 Channels |
| --- | --- | --- | --- |
| question | 读取 | — | 存在 |
| plan | — | 读取 | 存在 |
| evidence | — | — | 存在 |
| result | — | — | 存在 |

即使 Planner 的输入 Schema 只有 question，它仍然可以返回对 plan 字段的更新。

因此：

**输入 Schema 用于限定常规输入的数据结构，而不是字段写入权限。**

局部 Schema 也不是安全隔离机制。

### 5.3 运行时的状态演化

```mermaid
flowchart TD
    A[Global State]
    A -->|Projection| B[Node A Input]
    B --> C[Node A Computation]
    C --> D[Partial State Update]
    D -->|Channel + Reducer| E[Updated Global State]
    E -->|Projection| F[Node B Input]
    F --> G[Node B Computation]
    G --> H[Partial State Update]
    H --> I[Next State]
```

对于普通的顺序执行节点：

1. 从全局 State 提取节点需要的字段。
2. 执行节点计算。
3. 节点返回部分状态更新。
4. Runtime 将更新应用到对应 Channel。
5. 下一个节点从新的 State 中获取所需输入。

对于并行节点，更新通常在同一个 Superstep 结束时合并。

Send 则允许直接为目标节点指定独立输入。

这里最重要的区别在于：

**构建阶段合并的是 Schema 对应的 Channel 定义，运行阶段合并的是 State 的实际数值。**

另外，图内部存在某个 Channel，并不代表它一定会出现在 invoke 的返回结果中。图的输入输出仍受到 Input Schema 和 Output Schema 的约束。

## 6. Channel 与 Reducer：状态管理机制

### 6.1 Channel

我将 Channel 理解为单个 State 字段的运行时管理器。

例如：

| State 字段 | Channel 类型 |
| --- | --- |
| question | LastValue |
| messages | BinaryOperatorAggregate |
| evidence | BinaryOperatorAggregate |
| status | LastValue |

需要注意，Channel 的作用不局限于业务状态字段。LangGraph 内部还使用其他 Channel 支持节点触发、通信和同步。

Channel 主要负责保存当前值、提供读取接口、接收并应用更新，以及提供检查点和恢复相关能力。

常见 Channel 类型：

| 类 | 职责 |
| --- | --- |
| BaseChannel | Channel 抽象基类 |
| LastValue | 单次写入覆盖旧值 |
| BinaryOperatorAggregate | 使用二元函数合并更新 |
| Topic | 多值通信与累积 |
| EphemeralValue | 临时步骤间信息 |

### 6.2 Reducer

Reducer 是状态更新逻辑，定义旧值和新值之间的合并方式。

| 旧值 | 新值 | 合并策略 | 结果 |
| --- | --- | --- | --- |
| [A, B] | [B, C] | 覆盖 | [B, C] |
| [A, B] | [B, C] | 列表追加 | [A, B, B, C] |
| [A, B] | [B, C] | 去重合并 | [A, B, C] |

Reducer 通常是普通的 Callable，不需要继承专门的 Reducer 基类。

### 6.3 Channel 与 Reducer 的关系

```mermaid
classDiagram
    class BaseChannel {
        +get()
        +update(values)
        +checkpoint()
        +from_checkpoint()
    }

    class LastValue {
        value
        +update(values)
    }

    class BinaryOperatorAggregate {
        value
        operator
        +update(values)
    }

    class Reducer {
        merge(old, new)
    }

    BaseChannel <|-- LastValue
    BaseChannel <|-- BinaryOperatorAggregate
    BinaryOperatorAggregate --> Reducer : 使用更新策略
```

这是概念类图，Reducer 并不是 LangGraph 中要求实现的独立类。

Channel 与 Reducer 的组合关系类似于 Strategy Pattern。

- Channel 管理状态。
- Reducer 提供更新算法。

并非所有 Channel 都必须接收自定义 Reducer，例如 LastValue 内部已经实现了自己的更新规则。

### 6.4 并行更新与冲突处理

假设两个 Researcher 同时写入 evidence 字段：

```mermaid
flowchart TD
    A["Evidence = [A]"]
    A --> B["Researcher 1: [B]"]
    A --> C["Researcher 2: [C]"]
    B --> D[Channel.update]
    C --> D
    D --> E[Reducer]
    E --> F["Evidence = [A, B, C]"]
```

如果使用列表追加 Reducer，两个节点的结果都可以保留。

如果使用默认 LastValue，同一个 Superstep 中的多个写入通常会触发 InvalidUpdateError，而不是随机选择某个结果覆盖其他结果。

因此，Reducer 不仅用于更新数据，也是一种显式的并发合并策略。

对于不应依赖执行顺序的业务，Reducer 应尽量具有结合性，必要时具备交换性和幂等性。

但 Reducer 仅管理图内状态，不能代替外部数据库事务或文件并发控制。

### 6.5 MessagesState

MessagesState 是 Agent 开发中的重要预定义状态结构。

其中 messages 字段采用 add_messages 作为 Reducer。

与简单的列表追加不同，add_messages 可以根据消息 ID 更新已有消息，并支持消息删除指令。

这为 LangChain Agent 的消息历史管理和上下文维护提供了底层基础。

## 7. Pregel：底层图计算运行时

Pregel 是 LangGraph 的核心执行引擎，其设计受到 Google Pregel 图计算模型的启发。

它采用 Bulk Synchronous Parallel（BSP）执行模型，将图的执行组织为多个 Superstep。

```mermaid
flowchart TD
    A[Plan]
    A --> B[Node A]
    A --> C[Node B]
    A --> D[Node C]

    B --> E[Update]
    C --> E
    D --> E

    E --> F{是否仍有待执行任务}
    F -->|是| A
    F -->|否| G[结束执行]
```

| 阶段 | 职责 |
| --- | --- |
| Plan | 选择本轮需要执行的节点 |
| Execution | 调度节点执行并收集更新 |
| Update | 应用 Channel 更新与 Reducer |

同一 Superstep 中的节点通常读取当前步骤可见的状态，而不会实时读取其他并行节点尚未提交的更新。

这种阶段式执行模型为状态一致性和并行计算提供了明确的边界。

### 7.1 两种不同的 Planning

| 类型 | 执行者 | 职责 |
| --- | --- | --- |
| Task Planning | LLM | 决定完成目标所需要的任务 |
| Runtime Scheduling | Pregel | 决定下一步实际执行哪些节点 |

LLM 可以通过状态或控制流指令影响执行路径，但底层调度仍由程序完成。

这与之前学习 Deep Agents 时提出的观点一致：

LLM 负责开放性的任务规划与语义推理，确定性程序负责状态维护、任务调度和执行控制。

## 8. 核心控制与状态原语

LangGraph 的控制流与状态管理涉及多个不同层次的 API。

为了理解这些 API 的职责边界，可以从以下三个维度进行区分：

- 谁负责发起执行或调度？
- 在什么阶段触发？
- 是否同时修改 State？

### 8.1 核心原语全景总结

| 原语或方法 | 本质定位 | 触发位置 | 是否更新 State | 核心作用 |
| --- | --- | --- | --- | --- |
| graph.invoke | 图执行入口 | 图外或节点内部 | 可以 | 驱动可执行图运行 |
| add_edge | 静态边 | 构建阶段注册 | 否 | 定义固定执行关系 |
| add_conditional_edges | 分离式条件路由 | 构建时注册，运行时选路 | 本身不更新 | 根据状态选择后续节点 |
| Send | 动态任务分发指令 | 图内部 | 本身不更新 | 为目标节点创建具有独立输入的任务 |
| Command | 状态与控制流指令 | 节点返回、工具返回或外部恢复 | 可以 | 更新状态、动态跳转及中断恢复 |
| interrupt | 暂停原语 | 节点内部 | 不直接更新业务状态 | 暂停图并等待外部输入 |
| graph.update_state | 外部状态更新接口 | 图外 | 是 | 创建更新后的检查点 |

这些机制虽然都可以影响图的执行过程，但并不属于同一个抽象层级。

```mermaid
flowchart TD
    subgraph External[图外调用者]
        I["graph.invoke(input)"]
        R["invoke(Command resume)"]
        U["graph.update_state()"]
    end

    I --> P[Pregel Runtime]
    R --> P
    U --> P
    P <--> C[Checkpointer]

    subgraph Internal[图内部]
        N[Node]
        E[Static Edge]
        CE[Conditional Edge]
        CMD[Command]
        S[Send]
        INT[Interrupt]
    end

    P --> N
    N --> E
    N --> CE
    N --> CMD
    N --> INT

    CE --> S
    CMD --> S
    E --> P
    CE --> P
    CMD --> P
    S --> P
    INT --> C
```

### 8.2 invoke：图执行入口

`graph.invoke(input, config)` 是调用者启动已编译计算图的执行方法。

它可以用于：

- 图外部发起新任务。
- 节点内部主动调用一个子图。
- 在已有 Thread 中发起新一轮对话。
- 配合 Command 恢复中断。
- 从已有 Checkpoint 继续执行。

这里的 invoke 更接近传统函数调用：调用者发起执行，并获得运行结果。

同步 invoke 会等待本次执行返回；异步场景可以使用 ainvoke。

### 8.3 Conditional Edge：分离式条件路由

add_conditional_edges 在构建阶段注册路由函数。

运行时，源节点执行后，根据路由函数所获得的状态选择后续执行路径。

路由函数可以返回：

- 单个目标节点。
- 多个目标节点。
- Send 指令或指令列表。
- 通过映射确定目标的路由值。

这种设计将业务计算与路由逻辑分离。

```mermaid
flowchart TD
    A[Node A]
    A --> R[独立路由函数]
    R -->|条件一| B[Node B]
    R -->|条件二| C[Node C]
    R -->|条件三| D[Node D]
```

当工作流具有明确的预定义分支，且希望保持节点职责单一时，Conditional Edge 是较自然的选择。

### 8.4 Send：动态并发任务分发

Send 是图内部的动态任务分发指令，主要包含目标节点与该次执行的输入。

```mermaid
flowchart TD
    A[Planner]
    A -->|Send: Topic A| B[Researcher Task 1]
    A -->|Send: Topic B| C[Researcher Task 2]
    A -->|Send: Topic C| D[Researcher Task 3]

    B --> E[Reducer]
    C --> E
    D --> E
    E --> F[结果汇总]
```

多个 Send 可以指向同一个已注册节点，但携带不同的任务输入。

这里的独立输入并不意味着每个任务拥有完全隔离的持久化 State。各任务产生的状态更新仍然可以被归并到同一个父图的 Channel 中。

这种机制特别适合 Map-Reduce 和动态 Fan-out 工作流。

Send 也可以作为 Command.goto 的目标，由节点直接描述动态分发需求。

### 8.5 Send 与 invoke 的区别

| 维度 | invoke | Send |
| --- | --- | --- |
| 本质 | 可执行对象的调用方法 | 调度指令 |
| 调度目标 | Graph 或 Runnable | 图内部的指定节点 |
| 执行控制 | 调用者发起执行 | 当前 Pregel 负责调度 |
| 输入 | 被调用对象的输入 | 指定节点的独立输入 |
| 并行组织 | 调用者组织或使用批处理接口 | Runtime 调度 |
| 状态合并 | 调用者处理返回结果 | Channel + Reducer |

我的理解是：

invoke 更接近普通函数调用，而 Send 更接近向运行时调度器提交任务描述。

Send 并不是 HTTP API，也不是独立的后台消息队列。它仍然属于当前计算图的执行生命周期。

因此，Send 本身不等于 Deep Agents 中通过独立 Thread 和 Run 实现的 Async Subagent。

### 8.6 并发不只有 Send

LangGraph 支持多种并发任务调度方式。

| 方式 | 目标数量 | 节点输入 | 适用场景 |
| --- | --- | --- | --- |
| 静态多出度边 | 构建时确定 | 共享 State | 固定并行分支 |
| Conditional Edge 返回列表 | 运行时选择 | 共享 State | 根据状态选择多个分支 |
| Command.goto 返回列表 | 运行时选择 | 共享 State | 节点内部动态并行路由 |
| Send 列表 | 运行时确定 | 每个任务可具有不同输入 | 动态拆分、Map-Reduce |

```mermaid
flowchart TD
    subgraph Fixed[固定并发]
        A[Planner]
        A --> B[Research Agent]
        A --> C[Coding Agent]
        B --> D[Aggregate]
        C --> D
    end

    subgraph Dynamic[动态并发]
        E[Planner]
        E -->|Send A| F[Worker]
        E -->|Send B| G[Worker]
        E -->|Send N| H[Worker]
        F --> I[Aggregate]
        G --> I
        H --> I
    end
```

Send 的核心优势不是并发本身，而是能够在运行时确定任务数量，并为每个任务提供不同的输入。

实际并发度还会受到 Runtime 配置与资源限制的影响。

对于并发节点的共享状态写入，仍然需要合理的 Channel 与 Reducer。

### 8.7 Command：状态与控制流合一

Command 将状态更新与动态控制流组织在一个对象中。

| 字段 | 职责 |
| --- | --- |
| update | 提交状态更新 |
| goto | 指定后续节点或 Send 任务 |
| graph | 指定目标图，如父图 |
| resume | 提供中断恢复值 |

Command 与 Conditional Edge 的区别在于：

Conditional Edge 将路由逻辑独立于业务计算；Command 则允许节点在完成计算后，同时描述状态更新与执行去向。

```mermaid
flowchart TD
    subgraph Separated[Conditional Edge]
        A[Node] --> B[State Update]
        B --> C[Router]
        C --> D[Next Node]
    end

    subgraph Integrated[Command]
        E[Node] --> F["Command update + goto"]
        F --> G[State Update]
        F --> H[Next Node]
    end
```

当一个节点的计算结果与后续路由密切相关时，Command 可以减少额外路由函数。

Command 还支持通过 Command.PARENT 从子图跳转到最近的父图，适用于多 Agent Handoff 等场景。更新父子图共有字段时，应遵守父图的 Reducer 要求。

需要特别注意：

- Command 不需要显式注册对应的普通 Edge，但已有的静态 Edge 仍然有效。
- 如果同时定义静态 Edge 和 Command.goto，可能导致两条路径都被执行。
- 使用 Command 的节点应通过 `Command[Literal[...]]` 等返回类型注解声明可能的目标，以支持图结构可视化。

因此，Command 并不是取消或修改原有静态边的指令。

### 8.8 graph.update_state：外部状态更新

graph.update_state 允许图外调用者在不立即运行节点的情况下更新持久化状态。

它与节点返回 Command(update=...) 的区别在于，前者是外部状态管理接口，后者是图执行过程中的状态更新指令。

使用 update_state 时：

- 需要配置 Checkpointer。
- 更新仍然会经过相应的 Channel 写入逻辑与 Reducer。
- 创建新的 Checkpoint，而不是原地修改历史 Checkpoint。
- 返回指向新 Checkpoint 的 config。
- 可以通过 as_node 指定此次更新被视为由哪个节点产生。

as_node 通常可以由运行时根据检查点历史推断。只有无法确定来源，或者需要明确控制后续执行路径时，才需要显式指定。

这一机制是 LangGraph Time Travel 中 Fork 功能的重要基础。

```mermaid
flowchart TD
    A[Checkpoint 1] --> B[Checkpoint 2]
    B --> C[Checkpoint 3]
    C --> D[Original Result]

    B -->|update_state| E[New Checkpoint]
    E -->|"invoke(None, new_config)"| F[Alternative Execution]
    F --> G[Alternative Result]
```

与普通历史回放相比，Fork 可以在历史检查点的基础上修改状态，探索其他执行路径，同时保留原来的执行历史。

需要注意，Time Travel 不会自动撤销已经发生的外部副作用。

### 8.9 四个容易混淆的边界

#### 边界一：invoke vs Send

两者的区别不是内部调用与外部消息。

invoke 是执行入口；Send 是 Pregel 图内部的动态任务分发指令。

#### 边界二：并发 vs 动态任务分发

并发可以通过普通 Edge、Conditional Edge 或 Command 实现。

Send 专门解决任务数量与输入在运行时才能确定的问题。

Reducer 则负责处理多个任务对共享 State 的更新。

#### 边界三：Command vs Conditional Edge

Command 直接表达状态更新与后续目标，不需要独立路由函数。

但 Command 不会移除已经定义的静态 Edge。设计不当可能引起意外的并行执行。

#### 边界四：Command vs update_state

Command 作为图外 invoke 或 stream 的输入时，官方推荐用于中断恢复。

允许在 Command(resume=...) 中同时提供 update，但不应使用单独的 Command(update=...) 作为普通多轮对话的输入。

非中断场景下，如果需要从外部修改持久化 State，应使用 graph.update_state。

如果需要从修改后的检查点继续执行，应使用 update_state 返回的新 config，而不是盲目复用旧 config。

若新的执行位置存在待恢复的动态 interrupt，则仍然需要提供相应的 resume 值。

### 8.10 选型速查

| 需求 | 推荐机制 |
| --- | --- |
| 发起新一轮运行 | graph.invoke(input, config) |
| 固定执行顺序 | add_edge |
| 分离式条件选路 | add_conditional_edges |
| 固定拓扑的并行执行 | 多条 Edge |
| 根据状态选择多个分支 | Conditional Edge 返回列表 |
| 动态拆分 N 个任务并传入不同参数 | Send |
| 节点内同时修改 State 和跳转 | Command(update, goto) |
| 子图跳转到父图 | Command(graph=Command.PARENT) |
| HITL 中断后恢复 | graph.invoke(Command(resume=...), config) |
| 外部修改持久化 State | graph.update_state |
| 从历史检查点重新执行 | graph.invoke(None, checkpoint_config) |
| 修改历史状态并建立分叉 | update_state + invoke(None, new_config) |

从架构角度看，这些 API 可以归纳为三种操作：

**执行入口、图内控制流、图外状态管理。**

区分这三个层级，比孤立地记忆每个 API 更有意义。

## 9. Checkpointer：持久化工作流执行现场

### 9.1 Checkpointer 不只是保存 State

如果系统只保存业务 State，而不保存运行进度，那么恢复后仍然无法确定下一步应该执行什么。

LangGraph 的 Checkpointer 需要支持保存工作流恢复所需的信息。

包括：

- Channel 中的状态值。
- Channel 版本与节点消费进度。
- 待处理任务及写入。
- Thread ID 和 Checkpoint ID。
- 检查点之间的历史关系。

这些信息共同构成图级别的执行现场。

### 9.2 如何记录执行位置？

由于 LangGraph 支持并行节点，执行位置不能简单表示为 current_node。

```mermaid
flowchart TD
    A[Planner 已完成]
    A --> B[Researcher A]
    A --> C[Researcher B]
    B --> D[Verifier]
    C --> D

    CP[Checkpoint]
    CP -.->|待执行| B
    CP -.->|待执行| C
```

此时可能存在多个待执行节点。

底层 Checkpoint 使用 Channel 版本等信息辅助调度恢复。

| 底层字段 | 职责 |
| --- | --- |
| channel_values | 保存 Channel 的值 |
| channel_versions | 记录 Channel 版本 |
| versions_seen | 记录节点已消费的版本 |
| updated_channels | 记录发生更新的 Channel |

Pregel 根据这些信息、图结构以及待处理写入等恢复数据，确定下一步需要调度的任务。

### 9.3 Checkpointer、Checkpoint 与 StateSnapshot

这是本次学习中另一个容易混淆的概念。

| 组件 | 本质 |
| --- | --- |
| BaseCheckpointSaver | 检查点存储接口 |
| Checkpoint | 底层检查点数据结构 |
| CheckpointTuple | 包含检查点、配置、元数据及待处理写入等信息 |
| StateSnapshot | 面向调用者的状态视图 |

```mermaid
flowchart TD
    A["graph.get_state(config)"]
    A --> B[Pregel Runtime]
    B --> C["Checkpointer.get_tuple()"]
    C --> D[CheckpointTuple]
    D --> E[Checkpoint]
    D --> F[Metadata]
    D --> G[Pending Writes]

    E --> H[重建状态视图]
    F --> H
    G --> H
    H --> I[StateSnapshot]
```

StateSnapshot 主要提供以下属性：

| 属性 | 职责 |
| --- | --- |
| values | 当前状态值 |
| next | 后续待执行节点 |
| tasks | 任务及中断信息 |
| config | 当前检查点配置 |
| metadata | 执行元数据 |
| parent_config | 父检查点配置 |
| created_at | 创建时间 |

Checkpointer 并不是直接保存 StateSnapshot。

StateSnapshot 是 Runtime 基于底层检查点数据和图结构构造的上层访问视图。

这一设计体现了持久化模型与应用访问模型的分离。

| 软件架构概念 | LangGraph |
| --- | --- |
| Repository | Checkpointer |
| 持久化数据记录 | Checkpoint |
| 完整查询结果 | CheckpointTuple |
| 查询 DTO | StateSnapshot |

真正理解检查点执行语义并恢复任务的是 Pregel，而不是 Checkpointer 单独一个组件。

## 10. Interrupt 与 Durable Execution

Interrupt 是建立在图状态持久化基础上的控制流暂停机制。

```mermaid
sequenceDiagram
    participant U as Caller
    participant P as Pregel
    participant N as Node
    participant C as Checkpointer

    U->>P: invoke
    P->>N: 执行节点
    N-->>P: interrupt
    P->>C: 保存恢复信息
    P-->>U: 返回中断
    U->>P: Command resume
    P->>C: 读取检查点
    P->>N: 重放节点
    N-->>P: 状态更新
    P-->>U: 执行结果
```

LangGraph 保存的是图执行状态，而不是 Python 调用栈。

当中断恢复时，发生中断的节点通常需要从开头重新执行。

因此，在 interrupt 之前执行的外部副作用可能被重复触发。即使将副作用移到 interrupt 之后，仍然需要考虑故障重试造成的重复执行。

这也是之前第九章 HITL 中强调幂等性设计的原因。

需要明确区分：

- 图状态恢复不等于进程现场恢复。
- Checkpoint 回溯不等于外部资源回滚。
- Durable Execution 不等于外部副作用的 Exactly-once 执行。

## 11. Runtime Context 与 Store

LangGraph 还提供了用于传递运行环境的 Runtime 对象，以及跨线程存储抽象 BaseStore。

这里需要区分 Pregel Runtime 和提供给节点的 Runtime 对象。

前者是执行引擎，后者是节点访问运行环境及依赖的接口。

```mermaid
flowchart TD
    N[Node]
    N --> S[State]
    N --> R[Runtime]

    R --> C[Context]
    R --> ST[Store]
    R --> W[Stream Writer]

    P[Pregel] --> CP[Checkpointer]
    P --> S
```

不同类型的数据应采用不同的组织方式。

| 数据类型 | 建议存放位置 |
| --- | --- |
| 工作流进度 | State |
| 当前任务中间结果 | State |
| 用户身份、运行配置 | Runtime Context |
| 数据库连接等依赖 | Runtime Context |
| 跨线程知识及用户偏好 | Store |
| 图执行恢复信息 | Checkpointer |
| 大型文件及实验日志 | 外部文件系统 |
| 独立子工作流的状态 | Subgraph State |

Checkpointer 与 Store 的职责不同，即使两者最终使用相同的数据库，也不应该将它们视为同一种存储机制。

## 12. 个人理解与架构设计原则

经过本次学习，我认为 LangGraph 最值得关注的不是图 API 本身，而是其对不同软件职责的拆分。

| 职责 | 对应抽象 |
| --- | --- |
| 数据结构声明 | State Schema |
| 状态管理 | Channel |
| 状态更新策略 | Reducer |
| 业务计算 | Node |
| 控制流描述 | Edge |
| 动态任务分发 | Send |
| 状态与控制流指令 | Command |
| 计算图定义 | StateGraph |
| 运行时调度 | Pregel |
| 持久化存取 | Checkpointer |
| 状态观察 | StateSnapshot |
| 外部状态管理 | update_state |

其核心设计思想可以概括为以下五点。

### 12.1 数据与计算分离

Node 不负责管理整个工作流状态，而是读取必要数据并提交更新。

### 12.2 计算与调度分离

Node 可以描述后续执行需求，但具体的任务调度由 Pregel 完成。

### 12.3 状态管理与更新策略分离

Channel 管理状态，Reducer 定义状态更新规则，避免将复杂的并发合并逻辑分散到各个节点中。

### 12.4 定义与执行分离

StateGraph 描述程序结构，CompiledStateGraph 提供可执行接口，Pregel 实现运行时调度。

### 12.5 持久化与执行语义分离

Checkpointer 负责可靠地存取恢复数据，而 Pregel 负责理解这些数据并恢复工作流。

## 13. 总结

LangGraph 将传统程序中隐式的函数调用、数据传递、状态更新和执行顺序转换为显式的计算图及运行时机制。

本次学习中最重要的几个结论是：

- 共享 State 并非可以任意修改的全局变量。
- Schema 在构建阶段注册，State 的值在运行阶段更新。
- Node 的普通输出是状态更新，而不是下一个 Node 的直接输入。
- Channel 是状态字段的管理器，Reducer 是更新策略。
- Send 是动态调度指令，而 invoke 是执行方法。
- Conditional Edge 将计算和路由分离，Command 则允许同时表达状态更新和路由。
- 并发不等于 Send，Send 主要解决动态数量与独立输入的问题。
- update_state 是外部状态管理接口，也是 Time Travel 分叉的重要基础。
- Checkpointer 保存图级执行现场，而不只是业务 State。
- StateSnapshot 是基于检查点构建的上层状态视图。
- Pregel 是整个计算图真正的执行与调度引擎。

理解这些机制之后，再学习 LangChain 的 Agent Loop、Middleware 以及 Deep Agents 的 Harness 设计，就能够清楚地判断每一个组件究竟属于哪一层。

## 参考资料

- [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)
- [LangGraph Pregel Runtime](https://docs.langchain.com/oss/python/langgraph/pregel)
- [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)
- [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [LangGraph Time Travel](https://docs.langchain.com/oss/python/langgraph/use-time-travel)
- [StateGraph 官方源码](https://github.com/langchain-ai/langgraph/blob/main/libs/langgraph/langgraph/graph/state.py)
