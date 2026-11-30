<div align="center">
  <img src="./docs/images/banner.webp" alt="知伴 - AI 客服工作台" width="100%" />
  <h1>知伴 · ZhiBan</h1>
  <h3>面向电商商家的 AI 客服副驾驶</h3>
  <p><em>让每一次回复，都有依据。</em></p>
  <p>
    <img src="https://img.shields.io/badge/React-20232A?style=flat-square&logo=react&logoColor=61DAFB" alt="React" />
    <img src="https://img.shields.io/badge/Spring_Boot-6DB33F?style=flat-square&logo=springboot&logoColor=white" alt="Spring Boot" />
    <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square&logo=langchain&logoColor=white" alt="LangGraph" />
    <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL" />
    <img src="https://img.shields.io/badge/Redis-DC382D?style=flat-square&logo=redis&logoColor=white" alt="Redis" />
    <img src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  </p>
</div>

---

## 项目介绍

为拼多多商家打造的 AI 客服工作台。集中处理买家咨询，结合商品资料、订单信息与店铺知识生成回复草稿，由客服审核后发送。

**买家咨询 → Agent 查询与检索 → 回复草稿与依据 → 人工编辑、审批 → 平台发送回执**

## 产品功能

- **会话工作台**：查看买家消息、商品与订单卡片，支持人工接管和恢复 Agent。
- **客服 Agent**：围绕商品规格、价格、库存、发货及售后规则组织回答，支持工具查询、多轮上下文和草稿重试。
- **店铺知识库**：维护商品知识、店铺政策、常见问答和客服回答规范；可选启用关键词与向量混合检索。
- **人工审批**：查看引用、编辑草稿再发送；记录发送结果，结果不确定时保留待核实状态。
- **多店铺管理**：按工作空间隔离店铺数据，支持店铺切换、成员权限和邀请码注册。
- **运行追踪与评测**：查看模型及工具执行记录，使用评测集和人工复核改进回复质量。

## 技术架构

| 组件 | 职责 |
| --- | --- |
| React | 会话、知识库、审批与店铺管理工作台 |
| Spring Boot / MyBatis | 拼多多连接、商品与订单查询、权限、审批、消息发送与业务持久化 |
| FastAPI + LangGraph | Agent 编排、业务查询工具调用、知识检索与草稿生成 |
| PostgreSQL | 业务数据、知识版本、任务状态与审计记录 |
| Redis Streams | 后台任务分发与消费者组协作 |

## 开始使用

安装并启动 Docker，然后按[安装与日常使用](docs/deployment.md)完成初始化。首次部署需要在项目根目录执行：

**macOS / Linux**

```sh
sh scripts/docker-init.sh
docker compose --env-file infra/.env -f infra/compose.yml up --build -d
```

**Windows PowerShell**

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\docker-init.ps1
docker compose --env-file infra/.env -f infra/compose.yml up --build -d
```

启动后打开 <http://localhost:5173>。初始管理员账号、密码和注册邀请码保存在 `infra/.env`，请勿公开该文件。

首次使用：连接并核对拼多多店铺，配置模型，导入商品和店铺知识。Agent 生成草稿后由客服查看依据、编辑并审批。真实发送默认关闭。

## 项目文档

| 分类 | 文档 | 说明 |
| --- | --- | --- |
| 使用与部署 | [安装与日常使用](docs/deployment.md) | 安装、首次配置、启动、更新与安全 |
| 模型 | [配置模型](docs/model-configuration.md) | 填写、测试和启用模型服务 |
| 知识库 | [知识库资料管理](docs/knowledge-import.md) | 支持格式、资料维护与发布 |
| 店铺 | [店铺与成员管理](docs/multishop.md) | 店铺切换、成员邀请和数据隔离 |
| 账号安全 | [账号安全](docs/account-security.md) | 登录、会话及安全设置 |

### 维护者技术参考

以下资料面向部署维护和开发，不是商家的日常操作步骤：

- [Agent 编排技术说明](docs/agent.md)
- [混合检索与 RAG 部署](docs/hybrid-rag.md)
- [拼多多连接器技术说明](docs/pdd-connector-migration.md)
- [任务队列与恢复机制](docs/job-queue.md)
- [数据生命周期运维](docs/operations-data-lifecycle.md)
- [离线评测与人工复核](docs/agent-evaluation.md)
- [代码导览与开发运行手册](docs/code-guide.md) · [本地运行手册](docs/copilot-runbook.md)

## 接入与许可说明

拼多多接入依赖商家网页登录态和网页通信方式，平台变更可能影响功能。部署后应先验证店铺连接与消息链路，再按需启用发送。

仓库尚未补齐项目 `LICENSE`，上游来源和许可核对情况见 [NOTICE](NOTICE)。
