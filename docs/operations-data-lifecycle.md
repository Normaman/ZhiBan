# 数据生命周期

Core 每天按策略清理到期数据。当前没有前端管理页；运维接口只允许可信内部程序调用，必须提供 X-Internal-Token。

## 运维接口

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | /internal/v1/ops/data-lifecycle | 查看策略、数据库占用和执行记录 |
| GET | /internal/v1/ops/data-lifecycle/{category}/preview | 预览清理数量 |
| PUT | /internal/v1/ops/data-lifecycle/policy | 启用策略或设置保留天数 |
| POST | /internal/v1/ops/data-lifecycle/{category}/run | 立即执行 |

手动清理前先预览。过期会话正文清理默认关闭，且不可恢复；启用前确认业务和法规留存要求。

## 默认策略

- 登录安全记录：保留 180 天。
- 商品同步历史：保留 90 天，不清理当前商品资料或运行任务。
- 已发布 Outbox 记录、已处理平台事件原文：保留 30 天，保留任务/事件幂等标识。
- 会话正文：默认不清理；执行时会跳过未答问题、运行中任务和未核实发送。

审批、发送、知识版本、当前商品快照及去重关系目前不会被定时策略删除。数据库仍可能持续增长，应配置磁盘告警、备份和恢复演练。

应用清理只释放 PostgreSQL 内部可复用空间，不一定降低 Docker 卷大小。不要把 VACUUM FULL 当作常规清理方式；需要压缩卷时应安排维护窗口并先备份。
