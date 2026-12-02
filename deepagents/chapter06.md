# 第六章：异步子 Agent（Async Subagents）

## 1. 设计动机

同步子 Agent 实现了上下文隔离，但主 Agent 仍需要等待子任务返回。对于科研调研、代码开发、批量实验等长程任务，这种机制会限制用户与主 Agent 的持续交互。

异步子 Agent 将任务交给后台服务执行，主 Agent 在启动成功后获得任务 ID，无需等待子任务完成。

| 维度 | 同步子 Agent | 异步子 Agent |
| --- | --- | --- |
| 执行方式 | 等待子任务返回 | 启动后返回任务 ID |
| 上下文 | 独立 | 独立 |
| 会话状态 | 通常每次委派独立 | 独立 Thread |
| 追加指令 | 无专用工具 | 支持 |
| 任务取消 | 无专用工具 | 支持 |
| 运行环境 | Python 进程 | 兼容的 Agent Server |

同步子 Agent 也可以并行执行，但主 Agent 仍然需要等待工具调用完成。因此，**并行与异步非阻塞是不同的概念**。

## 2. 系统架构

Async Subagent 是 Deep Agents 自 0.5.0 引入的预览特性，本章按照 0.7.10 的机制讨论。

```mermaid
flowchart TD
    U[用户] <--> P[Supervisor]
    P <-->|任务控制| S[Agent Server]
    S --> R1[Researcher]
    S --> R2[Coder]
    S <--> T[Thread 与 Run 状态]
```

| 组件 | 职责 |
| --- | --- |
| Supervisor | 任务规划、委派与协调 |
| Agent Protocol | 定义 Agent 交互的 API 规范 |
| Agent Server | 后台任务调度与状态管理 |
| AsyncSubAgentMiddleware | 提供异步任务控制工具 |
| LangSmith Observability | 执行追踪与诊断 |

Agent Protocol 是接口规范，Agent Server 是实际运行服务，而 Observability 是可观测性能力。

### ASGI 与 HTTP 传输

| 维度 | ASGI 进程内传输 | HTTP 远程传输 |
| --- | --- | --- |
| 部署方式 | 主、子 Agent 同部署 | 可以独立部署 |
| 通信方式 | 进程内调用 | 网络请求 |
| 鉴权 | 相对简单 | 通常需要额外配置 |
| 适用场景 | 本地或单服务 | 分布式服务 |

这里对比的是两种调用路径，而不是同层网络协议。

同部署模式下，主、子 Agent 注册在同一个 `langgraph.json` 中，通过 `graph_id` 定位子 Agent。ASGI 模式需要异步调用入口，以及足够的 Worker 槽位。

## 3. 异步任务生命周期管理

### 3.1 Thread、Task 与 Run

| 概念 | 含义 |
| --- | --- |
| graph_id | 工作流标识 |
| thread_id | 保存消息与状态的会话标识 |
| task_id | 主 Agent 跟踪的任务标识 |
| run_id | 某个 Thread 上的一次执行标识 |

Thread 是逻辑会话，而不是操作系统线程。

本章实现中，task_id 等于子 Agent 的 thread_id。

```mermaid
flowchart TD
    T[Task / Thread]
    T --> R1[Run 1]
    R1 --> I[被新指令打断]
    T --> R2[Run 2]
    R2 --> S[Success]
```

更新任务时保留原有 Task 和 Thread，但创建新的 Run。

### 3.2 五个异步控制工具

| 工具 | 职责 |
| --- | --- |
| start_async_task | 启动后台任务 |
| list_async_tasks | 列出已跟踪任务 |
| check_async_task | 查询状态及完成结果 |
| update_async_task | 追加指令并启动新 Run |
| cancel_async_task | 请求取消任务 |

需要注意：

- check 默认不提供步骤级进度或预计完成时间。
- update 通过 interrupt 策略打断旧 Run，在同一个 Thread 上启动新 Run，而不是直接修改正在执行的提示词。
- cancel 返回成功后，仍应核验服务端的实际运行状态。

### 3.3 独立状态通道

主 Agent 使用独立的 `async_tasks` State Channel 保存任务元数据，包括 Task ID、Thread ID、Run ID、状态和时间信息。

```mermaid
flowchart LR
    S[Agent State] --> M[messages]
    S --> T[async_tasks]
    S --> F[files]
    S --> P[todos]
    M --> C[上下文压缩]
    T --> R[任务追踪与恢复]
```

这一机制使关键任务信息不会仅因消息历史被压缩而丢失。但跨进程恢复仍然依赖持久化机制。

其设计思想与虚拟文件系统和 TodoList 一致：关键运行状态应独立于自然语言消息管理。

## 4. 课程实验：异步子 Agent 的完整生命周期

> 本节根据本人实际运行产生的实验日志整理。

实验启动仅本机可访问的 Agent Server，注册 supervisor 与 researcher，并创建主 Thread。

课程默认 Offline 模式使用脚本模型选择工具，researcher 使用延时后回显指令的教学工作流，而服务、SDK 和后台任务调度真实执行。

运行命令：

```bash
uv sync --project notebooks --locked --extra server

uv run --project notebooks --locked --extra server \
  python -m course_notebooks.run ch06-async-subagents
```

### 实际实验输出

以下保留完整生命周期，重复 UUID 使用 T1、T2、T3 简化。

```text
Agent Server 已就绪（仅本机访问）
已创建本次主 thread

阶段一：启动 → 列举 → 完成

start_async_task
Launched async subagent. task_id: T1
主 Agent 已返回，后台 run 仍为：pending

list_async_tasks
T1: running

check_async_task
status: running

check_async_task
status: success
result: Research completed: 总结异步任务的状态变化

阶段二：更新 → 新 run → 读取新结果

start_async_task
Launched async subagent. task_id: T2

update_async_task
Updated async subagent. task_id: T2

check_async_task
status: running

check_async_task
status: success
result: Research completed: 追加要求：使用三条要点

已验证：
task ID 不变、run ID 更新、追加指令传递成功。

阶段三：取消 → 服务端确认

start_async_task
Launched async subagent. task_id: T3

cancel_async_task
Cancelled async subagent task: T3

list_async_tasks
3 tracked task(s):
T1: success
T2: success
T3: cancelled

本次创建的任务、thread、服务进程与临时状态已清理。

生命周期验证结果：
完成 → success
更新 → success
取消 → interrupted
```

### 实验结果分析

| 实验项目 | 实际观察 | 结论 |
| --- | --- | --- |
| 非阻塞委派 | 主 Agent 返回时 Run 仍为 pending | 无需等待子任务完成 |
| 状态查询 | pending、running、success | 可以追踪后台生命周期 |
| 动态更新 | Task ID 不变，Run ID 更新 | 任务身份与执行实例分离 |
| 指令传递 | 新结果包含追加要求 | 新指令成功到达子图 |
| 取消任务 | cancelled / interrupted | 服务端执行已中断 |
| 资源清理 | 日志确认清理完成 | 实验资源得到释放 |

```mermaid
sequenceDiagram
    participant P as 主 Agent
    participant S as Agent Server
    participant C as 子 Agent

    P->>S: start_async_task
    S-->>P: task_id
    S->>C: 后台执行
    Note over P: 无需等待子任务完成
    P->>S: check_async_task
    S-->>P: running
    C-->>S: 完成执行
    P->>S: check_async_task
    S-->>P: success + result
```

取消实验中，主 Agent 的跟踪状态为 `cancelled`，服务端的 Run 状态为 `interrupted`。二者描述不同层次的状态，因此并不矛盾。

实验验证了异步任务的调度、更新与取消机制，但 researcher 只是回显收到的指令，不能据此证明真实科研能力或复杂任务的并发性能。

## 5. 个人思考

### 长程任务与交互解耦

传统 Agent 执行长程任务时，用户产生新的疑问，通常需要中断任务或开启新会话。

异步子 Agent 提供了另一种架构：

```mermaid
flowchart LR
    U[用户] <--> P[交互与协调 Agent]
    P --> A[后台实验]
    P --> B[后台调研]
    P --> C[后台代码开发]
```

主 Agent 维持交互与协调能力，子 Agent 专注于后台任务。

生产环境还需要进一步考虑：

- 并发限制与任务依赖。
- 共享资源冲突。
- 取消后的外部副作用。
- 幂等性、超时与故障恢复。
- 步骤级进度及中间产物管理。

这些复杂场景尚未在本次实验中验证。

## 6. 总结

第五章解决任务委派与上下文隔离，第六章进一步实现任务执行与用户交互解耦。

核心设计原则：

- 异步不等于并行。
- 任务身份与执行实例应当分离。
- 关键任务元数据不应仅保存在消息历史中。
- 完成与取消状态应由实际运行状态验证。

## 参考资料

- [第六章官方教程](https://github.com/datawhalechina/deepagents-in-action/blob/main/content/ch06-async-subagents.md)
- [第六章实验 Notebook](https://github.com/datawhalechina/deepagents-in-action/blob/main/notebooks/ch06/01-async-subagent-lifecycle.ipynb)
- [Deep Agents Async Subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents)
