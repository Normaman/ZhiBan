# 拼多多连接器

## 当前职责

Spring Boot 是拼多多连接的唯一 owner，负责授权和身份核验、凭据保护、WebSocket 收消息、商品与订单查询、已审批消息发送及回执。Python 只运行 Agent，通过 Spring 内部接口读取所需业务数据。

| 能力 | 主要代码 |
| --- | --- |
| WebSocket、重连和消息入站 | PddConnectionManager、PddEventSpool |
| 商品和订单请求解析 | PddCommerceService、PddProductParser、PddOrderParser |
| 登录凭据和浏览器会话 | PddCredentialStore、PddBrowserSessionService |
| Agent 查询接口 | AgentBusinessClient、/internal/v1/agent-tools/* |
| 审批后发送 | PddSendService、ReplySendService |

代码位于 services/core-service/src/main/java/com/pddcopilot/core/platform/pdd/。Python Agent 位于 services/agent-service/copilot/，不读取平台凭据、不连接平台、不发送消息。

## 运行边界

- 当前接入沿用仓库已观察到的商家网页和 WebSocket 通信方式，不代表拼多多开放平台 API。
- 只使用代码确认可读的字段；缺少物流、售后或订单字段时保留未知，不推断平台能力。
- Agent 仅调用有店铺范围校验的 Spring 内部查询接口。
- 平台发送只能由 Spring 对已审批命令执行；结果不明时记录待核实，不自动重发。
- 每个店铺只允许一个连接 owner。凭据、业务数据和 Agent 运行状态分开保存。

## 变更验收

修改连接器后至少核对：授权身份与店铺一致；连接状态能反映断线；重复事件不产生重复消息/任务；商品和订单字段对应平台响应；未批准内容不能发送；未知回执不会自动重试。

真实店铺验收应使用隔离测试账号。协议字段或接口变更先在只读链路核实，再更新解析器和文档。现有接口盘点见[pdd-existing-interface-map.md](pdd-existing-interface-map.md)。
