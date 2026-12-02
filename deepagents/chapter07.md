# 第七章：Skills 与渐进式披露

## 1. Skills 的设计动机

Tools 为 Agent 提供原子操作，但复杂任务往往需要多个工具、领域知识、执行规范及参考资源共同完成。

Skills 将这些内容封装为可复用的能力包，使 Agent 能够根据任务需求加载专业知识和工作流程。

例如科研论文审查、实验结果分析、代码规范检查、GitHub Pages 部署等，都可以封装为独立 Skills。

Skills 遵循开放的 Agent Skills Specification，但跨框架使用时仍需要适配具体的工具和运行环境。

## 2. Skills 的基本结构

```text
skills/
└── release-check/
    ├── SKILL.md
    ├── references/
    │   └── checks.md
    ├── scripts/
    └── assets/
```

| 组成部分 | 职责 |
| --- | --- |
| SKILL.md | 元数据及核心执行指令 |
| references | 详细参考资料 |
| scripts | 可复用脚本 |
| assets | 模板、数据及其他资源 |

SKILL.md 由 YAML Frontmatter 和 Markdown 正文组成。

简化示例：

```markdown
---
name: release-check
description: 当用户需要发布前检查清单时，读取本地资料并列出检查项。
---

# Release Check

读取 references/checks.md，
根据参考资料列出发布前检查项。

如果参考资料不存在，明确报告文件缺失。
```

description 是模型选择 Skill 的重要依据，应明确描述技能的用途及触发场景。

## 3. Progressive Disclosure（渐进式披露）

渐进式披露是 Skills 的核心设计，其目的是避免一次性将全部专业知识和工作流程注入模型上下文。

| 层级 | 内容 | 加载方式 |
| --- | --- | --- |
| Level 1 | 名称、描述与路径 | SkillsMiddleware 注入 |
| Level 2 | SKILL.md 正文 | Agent 按需读取 |
| Level 3 | 参考文档、脚本和模板 | Agent 按需访问 |

```mermaid
flowchart TD
    A[技能目录与元数据] --> B{技能是否相关}
    B -->|否| C[直接处理任务]
    B -->|是| D[读取 SKILL.md]
    D --> E{是否需要辅助资源}
    E -->|是| F[读取相关资源]
    E -->|否| G[执行任务]
    F --> G
```

中间件在扫描阶段可能已经读取 SKILL.md 以解析元数据，但不会因此自动将全部正文注入模型上下文。

**读取文件与将文件内容注入模型是不同的操作。**

渐进式披露的收益包括：

- 减少初始上下文 Token 消耗。
- 降低无关指令干扰。
- 支持专业能力的按需扩展。
- 提高知识与工作流程的可维护性。

但技能目录本身仍然占用上下文空间，大量含义重叠的 description 也可能造成匹配错误。

## 4. Skills 的存储、继承与权限

### 4.1 Backend 选择

| Backend | 特点 |
| --- | --- |
| FilesystemBackend | 使用本地磁盘文件 |
| StateBackend | 保存在 Agent State 中 |
| StoreBackend | 支持相同命名空间下的跨线程共享 |
| CompositeBackend | 对不同路径采用不同存储策略 |

StoreBackend 能否跨进程持久化取决于实际 Store 的实现。

### 4.2 多来源与优先级

```python
skills = [
    "/skills/organization/",
    "/skills/team/",
    "/skills/project/",
]
```

多个来源出现同名 Skill 时，后面的来源覆盖前面的来源，即 Last Wins。

这种机制支持组织级、团队级与项目级的技能分层。

### 4.3 子 Agent 继承规则

| Agent 类型 | Skills 继承规则 |
| --- | --- |
| General-purpose Subagent | 默认继承主 Agent 的 Skills |
| 自定义 Subagent | 需要独立声明 Skills |

技能发现列表隔离不代表文件访问隔离。共享 Backend 时，子 Agent 仍可能通过文件工具读取其他技能目录。

真正的访问限制需要 Backend 权限规则或独立存储空间。

Skill 也不会自动注册其引用的工具，更不能代替工具执行权限。

## 5. Skills、Memory 与 Tools

| 机制 | 职责 | 加载方式 |
| --- | --- | --- |
| Memory（AGENTS.md） | 全局规范、背景与长期偏好 | 启动时加载 |
| Skills | 特定任务的专业知识及流程 | 按需加载 |
| Tools | 实际执行的编程操作 | 通过工具调用 |

以 GitHub Pages 部署为例：

- Memory：项目架构与开发约定。
- Skills：静态网站部署及 Artifact 竞态排查流程。
- Tools：文件读写、命令执行及 Git 操作。

Skills 也可以看作一种渐进式披露的程序性记忆，用于保存可复用的领域经验。

## 6. 课程实验：Skills 渐进式披露与资源缺失

> 本节根据本人实际运行产生的实验日志整理。

实验构建 `release-check` 技能，分别运行参考资料存在和缺失两种场景，观察每次模型请求中实际包含的内容。

课程默认 Offline 模式使用脚本模型控制读取顺序，SkillsMiddleware、FilesystemBackend 和文件工具真实执行。

通过 `on_chat_model_start` 回调记录模型实际收到的消息，并结合工具调用记录验证披露顺序。

运行命令：

```bash
uv run --project notebooks --locked \
  python -m course_notebooks.run ch07-skills
```

### 实际实验输出

```text
资料存在：文件调用和披露顺序已核对
  第 1 次模型请求：仅技能目录
  第 2 次模型请求：目录 + 技能正文
  第 3 次模型请求：目录 + 技能正文 + 参考清单

首次请求中的技能目录片段：
- **release-check**: 当用户需要发布前检查清单时，
  读取本地资料并列出检查项。
  -> Read /skills/release-check/SKILL.md
     for full instructions

资料缺失：文件调用和披露顺序已核对
  第 1 次模型请求：仅技能目录
  第 2 次模型请求：目录 + 技能正文
  第 3 次模型请求：目录 + 技能正文
```

### 实验结果分析

| 模型请求 | 资料存在 | 资料缺失 |
| --- | --- | --- |
| 第一次 | 技能目录 | 技能目录 |
| 第二次 | 目录 + 正文 | 目录 + 正文 |
| 第三次 | 目录 + 正文 + 参考清单 | 目录 + 正文，无参考清单 |

```mermaid
sequenceDiagram
    participant M as Model
    participant H as Agent Harness
    participant F as Filesystem

    H->>M: 技能目录
    M->>H: read_file SKILL.md
    H->>F: 读取技能正文
    F-->>H: 技能正文
    H->>M: 目录 + 正文
    M->>H: read_file checks.md
    H->>F: 读取参考清单
    alt 资料存在
        F-->>H: 参考清单
        H->>M: 目录 + 正文 + 参考清单
    else 资料缺失
        F-->>H: 文件读取错误
        H->>M: 目录 + 正文 + 错误信息
    end
```

实验验证了：

- 初始模型请求只包含技能元数据。
- 技能正文在实际读取后进入模型上下文。
- 参考资料在成功读取后进入模型上下文。
- 资源缺失时不会获得相应正文。

官方 Notebook 还通过断言检查文件读取错误、缺失路径以及是否复用此前的参考内容。本次日志未单独展示完整错误消息。

**技能能够被发现，不代表其引用的全部资源已经可用。**

默认 Offline 实验验证的是框架的加载与工具执行机制，而不是真实模型选择 Skill 的准确性或实际任务完成质量。

## 7. 个人思考：Skills 与上下文工程

第三章、第五章和第七章分别从不同角度改善上下文质量。

| 机制 | 核心思想 |
| --- | --- |
| Summarization | 压缩历史信息 |
| Context Quarantine | 隔离不同任务的信息 |
| Progressive Disclosure | 按需加载专业信息 |

三种机制可以组合使用：

```mermaid
flowchart TD
    P[主 Agent] --> C[专业子 Agent]
    C --> S[按需加载 Skills]
    S --> R[读取必要资源]
    R --> A[执行任务]
    A --> M[压缩历史与返回结论]
    M --> P
```

对于科研 Agent，可以将论文调研、实验设计、代码审查和结果验证封装为不同 Skills，再由子 Agent 按需使用。

但 Skills 本质上提供的是行为指导，不能保证模型严格执行全部步骤。对于安全约束、权限控制和必要的验收条件，仍应采用确定性程序进行验证。

## 8. 总结

- Skills 是可复用的专业知识与工作流程。
- 渐进式披露控制信息进入模型上下文的时机。
- 技能可发现性、资源可用性与执行权限应分别管理。
- Skills 可以与子 Agent、虚拟文件系统和上下文压缩结合。
- Skills 不能完全替代确定性工作流及安全机制。

## 参考资料

- [第七章官方教程](https://github.com/datawhalechina/deepagents-in-action/blob/main/content/ch07-skills.md)
- [第七章实验 Notebook](https://github.com/datawhalechina/deepagents-in-action/blob/main/notebooks/ch07/01-skills-progressive-disclosure.ipynb)
- [Agent Skills Specification](https://agentskills.io/specification)
