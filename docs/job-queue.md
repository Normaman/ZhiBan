# 后台任务队列

PostgreSQL 保存任务状态，是唯一权威记录；Redis Streams 负责唤醒和分发 Worker。

## 执行流程

1. 业务数据、任务和 Outbox 事件在同一 PostgreSQL 事务提交。
2. 发布器把 Outbox 事件写入 Redis Stream。
3. Worker 领取事件后，在数据库取得任务租约，再调用外部服务。
4. 结果提交到 PostgreSQL 后确认并删除 Stream 消息。
5. 定时对账器从 PostgreSQL 找回未完成任务并补发事件。

该设计保证至少一次投递，不承诺外部调用 exactly-once。数据库锁、租约、幂等键和发送日志负责抑制重复处理；平台结果未知的发送不会自动重试。

## 故障恢复与配置

Worker 崩溃后，超时的 pending 消息可被重新认领。任务最多尝试四次；失败状态保留在 PostgreSQL。默认 Core 并发为 4，可用 WORKER_CONCURRENCY 调整。

Compose 默认启用 Redis。扩容 Core 时使用相同 Stream 和消费者组，不要为每个实例新建消费者组，否则每组都会收到任务副本。

## 观测

Core 的 /actuator/prometheus 需独立指标令牌。重点查看 PostgreSQL 待处理/失败任务、Outbox 发布、Redis Stream 长度和 pending 数。队列与 Redis 丢失后的恢复细节见 Core 的 JobService、JobOutboxRepository 和 JobMapper。
