# 代码导览

项目分为三部分：React 工作台、Spring Boot 业务服务、Python Agent。拼多多连接和业务数据由 Spring 管理；Python 只负责 Agent 流程。

## 从一条咨询开始

~~~mermaid
flowchart LR
    A[拼多多消息] --> B[Spring 接收、去重、入库]
    B --> C[创建持久任务]
    C --> D[Python Agent 取上下文并生成草稿]
    D --> E[Spring 保存草稿]
    E --> F[人工审批]
    F --> G[Spring 发送并记录回执]
    E --> H[React 展示状态、依据和操作]
~~~

## 阅读顺序

### Spring Boot

主目录：services/core-service/src/main/java/com/pddcopilot/core/

按 api → service → repository → mapper → PostgreSQL 阅读。Controller 接收请求，Service 编排事务，Repository 处理数据访问约定，MyBatis Mapper/XML 执行 SQL。

- api/：HTTP 接口与 DTO。
- service/：会话、知识、审批、店铺和成员业务。
- platform/pdd/：登录、凭据、WebSocket、商品/订单读取和发送。
- job/：持久后台任务。
- repository/、mapper/：数据访问与 SQL。

数据源配置在 src/main/resources/application.yml；表结构由 Flyway 管理。

### Python Agent

主目录：services/agent-service/copilot/

先读 api.py、runtime.py，再读 graph.py 和 agent/runner.py。工具定义在 agent/tool_registry.py，执行与权限限制在 agent/tool_executor.py，具体查询在 agent/queries/，草稿校验在 agent/validation.py。clients/core.py 访问 Spring，clients/llm.py 调用模型。

### React

主目录：apps/web/src/。App.tsx 管理导航，pages/ 是功能页面，components/ 是界面组件，hooks/ 管理工作台状态和请求。

## 本地启动与验证

Docker 启动见[README](../README.md)；本地开发见[运行手册](copilot-runbook.md)。自动化测试使用隔离数据，不连接拼多多，也不发送消息。
