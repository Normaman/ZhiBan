# 安装与日常使用

本文面向安装和使用知伴的商家，介绍首次部署、账号配置和日常操作。

## 部署前准备

- 一台运行 Windows、macOS 或 Linux 的电脑或服务器。
- 已安装并启动 Docker Desktop（Windows/macOS）或 Docker Engine 与 Docker Compose 插件（Linux）。
- 首次安装时可以访问 Docker 镜像与依赖仓库。

## 安装并启动

在项目根目录打开终端。Windows 使用 PowerShell；macOS/Linux 使用终端。

**Windows PowerShell**

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\docker-init.ps1
docker compose --env-file infra/.env -f infra/compose.yml up --build -d
```

**macOS / Linux**

```sh
sh scripts/docker-init.sh
docker compose --env-file infra/.env -f infra/compose.yml up --build -d
```

初始化会在 `infra/.env` 生成管理员登录信息、注册邀请码及服务密钥。打开该文件查看 `REVIEWER_USER`、`REVIEWER_PASSWORD` 和 `REGISTRATION_INVITE`，请妥善保管，不要发送给其他用户或上传到公开仓库。默认工作台地址是 <http://localhost:5173>。

其他商家使用注册邀请码创建自己的工作空间。每个工作空间的数据相互隔离。

## 首次配置

管理员登录后按顺序完成设置：

1. 打开「店铺与成员」，连接拼多多并核对店铺身份。
2. 打开「模型配置」，填写模型服务商提供的 API 地址、模型名称和 API Key，测试后启用。
3. 在「知识库」同步商品，并添加店铺政策、常见问答和客服回答规范。
4. 收到买家咨询后查看 Agent 草稿与引用依据，编辑并审批后再发送。

Agent 生成的是回复草稿，默认需要人工确认。真实发送默认关闭，需要部署者显式授权。拼多多接入依赖商家网页登录态和平台网页通信方式，平台调整可能影响连接；启用真实店铺前应使用测试会话核对接收与发送。

## 日常启动、停止与更新

Docker 服务启动后，可在浏览器打开工作台。电脑重启或手动停止服务后，在项目根目录执行：

```sh
docker compose --env-file infra/.env -f infra/compose.yml up -d --no-build
```

Windows PowerShell 可执行相同的 `docker compose` 命令。停止服务：

```sh
docker compose --env-file infra/.env -f infra/compose.yml down
```

`down` 会保留业务数据库、店铺凭据和 Redis 数据。**不要使用 `down -v`**，除非确实要永久删除这套部署的数据。

更新项目源码后，在项目根目录执行：

```sh
docker compose --env-file infra/.env -f infra/compose.yml up --build -d
```

首次安装和版本更新会构建应用镜像，耗时取决于网络与电脑性能。日常启动已构建的版本使用上面的 `--no-build` 命令即可。

## 数据与安全

- 定期备份 PostgreSQL 数据、Docker 持久卷和 `infra/.env`。`.env` 包含管理员密码、注册邀请码及加密密钥，应单独加密保管。
- 不要公开 PostgreSQL、Redis、Core 或 Agent 服务端口。默认只允许部署电脑本机访问工作台。
- 局域网或公网使用前，应配置 HTTPS、访问控制和防火墙。公网入口配置见[HTTPS 访问](#公网-https-访问)。
- 拼多多登录凭据及其专用密钥保存在 Core 的 Docker 持久卷中；模型 API Key 使用 `.env` 中的 `MODEL_ENCRYPTION_KEY` 加密。备份与恢复时需同时保管业务数据卷和 `.env`，缺少任一部分都可能导致资料或密钥无法恢复。
- 外部模型服务会接收生成回复所需的买家消息上下文及检索到的资料。使用前请确认模型服务商的数据处理与留存政策。

## 公网 HTTPS 访问

公网部署需要 Linux 服务器、指向服务器的域名，并开放 TCP 80 和 443。编辑 `infra/.env`，设置域名与安全 Cookie：

```dotenv
DOMAIN=support.example.com
SESSION_COOKIE_SECURE=true
```

将域名替换为自己的域名，然后启动 HTTPS 入口：

```sh
docker compose --env-file infra/.env -f infra/compose.yml --profile public up --build -d
```

之后通过 `https://support.example.com` 访问。不要将数据库、Redis、Core、Agent 或登录桌面端口直接暴露到公网。公网开放前还需按自身业务要求完成备份、成员权限和数据留存管理。

## 更多说明

- [配置模型](model-configuration.md)
- [知识库资料管理](knowledge-import.md)
- [店铺与成员管理](multishop.md)
- [账号安全](account-security.md)
