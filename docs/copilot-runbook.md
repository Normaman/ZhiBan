# 本地开发手册

本手册只保留本地启动、配置入口和基础验证。产品部署见[README](../README.md)，代码目录见[代码导览](code-guide.md)。

## 启动服务

准备 Java 21、Maven、Node.js 22、Python 3.10+、PostgreSQL 和 Redis。进入项目根目录后运行：

~~~
python scripts/dev.py start
python scripts/dev.py status
python scripts/dev.py restart
python scripts/dev.py stop
~~~

start 启动本地依赖与应用；restart 用于应用重启；stop 不删除数据库。没有 Java 源码修改时可用 restart --no-build。运行日志、进程信息和本地数据位于 .runtime/，不要在服务运行时删除。

默认服务地址：工作台 http://localhost:5173，Spring Boot http://localhost:8080，Agent http://localhost:8001。实际端口以启动器输出为准。

## 配置入口

开发环境配置由 scripts/dev.py 管理；Docker 部署配置在私有 infra/.env。不要提交密钥文件。

| 配置 | 用途 |
| --- | --- |
| DATABASE_URL / DATABASE_USER / DATABASE_PASSWORD | Spring 业务 PostgreSQL |
| REDIS_HOST / REDIS_PORT / REDIS_PASSWORD | 会话与任务分发 |
| INTERNAL_TOKEN | Java 与 Python 服务认证 |
| MODEL_ENCRYPTION_KEY | 加密存储模型 API Key |
| LIVE_SEND_ENABLED | 真实平台发送授权，默认关闭 |
| WORKER_CONCURRENCY | Java 后台任务并发上限 |

商家在工作台「模型配置」填写自己的模型服务；拼多多凭据由 Spring 授权流程管理。Python Agent 不保存拼多多凭据。

## 本地验证

~~~
make check
make test
cd apps/web
npm ci
npm run build
~~~

Agent 离线评测使用合成数据，步骤见[评测说明](agent-evaluation.md)。RAG 专项见[混合检索说明](hybrid-rag.md)。这些检查不等于真实拼多多收发验收。

## 真实平台边界

先用隔离测试店铺验证授权、连接、入站、草稿和回执。Agent 只生成草稿；发送由 Spring 执行，仍要求人工审批，且部署者必须显式开启范围受限的真实发送授权。未知发送结果不能自动重发。

拼多多接入方式与验收清单见[连接器说明](pdd-connector-migration.md)。不要将数据库、Redis 或内部服务端口暴露到公网；远程部署需 HTTPS 和备份。
