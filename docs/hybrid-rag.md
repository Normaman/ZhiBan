# 混合检索与 RAG

## 检索流程

启用 RAG 后，知识条目按店铺和版本隔离，经过 BM25 与向量召回、RRF 合并、本地 CrossEncoder 重排，最多取五条作为草稿依据。检索分数只表示相关性排序，不能证明事实正确；Agent 仍需校验引用和回答。

- Embedding：BAAI/bge-small-zh-v1.5；重排：BAAI/bge-reranker-base。
- 向量保存在独立 pgvector 数据库；Spring 保存的不可变知识版本仍是事实来源。
- 首次检索时建立版本索引，后续复用。商品目录不走向量检索，商品价格和库存仍查平台。
- RAG 未启用时使用 BM25；检索服务异常时明确显示 bm25_degraded。
- 模型未配置时，Agent 在工具和知识检索前停止，不生成草稿。

## Docker 启用

先完成普通 Docker 初始化，再执行：

```sh
sh scripts/docker-rag-init.sh
bash scripts/docker-rag.sh build
bash scripts/docker-rag.sh up
bash scripts/docker-rag.sh status
```

在私有 infra/.env 中确认 RAG_ENABLED=1。后续更新继续使用 scripts/docker-update.sh；手动 Compose 命令需同时载入 infra/compose.yml 和 infra/compose.rag.yml。模型缓存与索引库使用独立持久卷，不要为修复 RAG 删除业务数据库卷。

首次部署需下载模型和依赖，耗时及磁盘占用取决于网络和缓存。默认使用 CPU。模型下载不需要外部模型 API Key；生成回复所需的消息和检索内容仍会发送给配置的模型服务商。

## 本地开发与检索评测

本地环境安装 RAG 依赖并准备模型：

```sh
python -m pip install -e 'services/agent-service[rag]'
python scripts/setup_rag.py --download-models
```

配置 RAG_ENABLED=1 和 RAG_DB_* 后启动 Agent。BM25 与混合检索对照使用合成资料，不调用生成模型：

```sh
python evals/retrieval_compare.py --docker --split test --output .runtime/evals/retrieval/report.json
```

该检索评测只衡量召回、排序和延迟，不代表客服回答质量。运行详情和 Agent 评测见[离线评测说明](agent-evaluation.md)。
