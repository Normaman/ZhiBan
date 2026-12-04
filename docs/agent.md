# Agent 编排

Python Agent 负责理解咨询、调用只读业务工具、检索知识并生成待审批草稿。Spring Boot 提供可信上下文和业务数据，负责权限、持久化、审批及最终发送。

## 流程

```mermaid
flowchart TD
    A[Spring 任务与上下文] --> B[安全门]
    B --> C[意图理解]
    C -->|风险或不支持| H[转人工]
    C --> D[模型选择只读工具]
    D --> E[ToolExecutor 校验并执行]
    E -->|工具结果| D
    D --> F[生成草稿]
    F --> G[校验格式、引用与事实]
    G -->|可恢复的问题| D
    G -->|通过| I[回传 Spring 待审批]
    G -->|无法确认| H
```

## 从哪里读

| 代码 | 作用 |
| --- | --- |
| copilot/api.py、runtime.py | 接收内部请求、向 Spring 领取任务、回传结果 |
| copilot/graph.py | 外层安全分支、意图理解与检索流程 |
| copilot/agent/runner.py | 内层模型—工具循环和恢复路由 |
| agent/context.py、prompts.py、contracts.py | 模型上下文、提示词与输入输出结构 |
| agent/tool_registry.py、tool_executor.py | 工具 Schema、参数校验、权限及调用记录 |
| agent/queries/、clients/core.py | 查询实现及到 Spring 内部接口的客户端 |
| agent/validation.py | 草稿引用、事实范围和风险检查 |
| knowledge/hybrid.py | BM25、向量召回、RRF 融合与重排 |

建议按表格顺序阅读。完整服务分层见[代码导览](code-guide.md)，RAG 部署见[混合检索说明](hybrid-rag.md)，离线评测见[评测说明](agent-evaluation.md)。

## 关键边界

- Spring/PostgreSQL 是会话、店铺、审批及平台数据的权威来源；Python 不保存拼多多凭据或发送消息。
- 工具只提供受限查询；店铺和买家范围来自 Spring 上下文，不由模型指定。
- 回复草稿必须引用本轮真实工具证据，并通过结构和内容检查；仍由人工审核后发送。
- 图状态只用于单次执行。会话历史由 Spring 保存并按任务提供；LangGraph 未配置持久化 checkpointer。
- 工具失败或依据不足时，可在轮次与时间预算内调整查询；仍无法核实时转人工。

评测使用合成数据，不连接真实店铺；自动通过不等于生产准确率。
