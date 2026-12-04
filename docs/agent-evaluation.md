# Agent 离线评测

评测使用固定合成资料和只读业务夹具，运行真实 Agent 编排，但不连接拼多多、不读业务数据库、不发送消息，也不自动导入客户聊天。

## 评测集与检查

- evals/agent_cases.jsonl：296 条合成用例，37 个场景族；开发集 200 条，独立测试集 96 条。
- evals/agent_optimization_cases.jsonl：80 条优化专项子集。
- evals/knowledge_ingestion_cases.jsonl：28 条知识解析用例。

校验数据集格式：

```sh
python evals/benchmark.py --validate
python -m evals.knowledge_dataset --validate
```

数据集校验不调用模型。python evals/run.py 是少量无模型路由回归，不代表模型回答质量。

## 运行模型评测

评测需要兼容 Chat Completions 工具调用的模型配置。可读取工作台已启用配置，或通过环境变量提供模型地址、名称和密钥。真实模型评测会消耗服务商额度。

```sh
python evals/benchmark.py --model-source admin --shop-id '店铺接入编号' --split dev --one-per-scenario --limit 3 --max-model-calls 30 --output .runtime/evals/dev-sample
```

正式对照使用唯一输出目录；完成开发集后再运行独立测试集：

```sh
python evals/benchmark.py --model-source admin --shop-id '店铺接入编号' --split dev --max-model-calls 900 --output .runtime/evals/dev-full
python evals/benchmark.py --model-source admin --shop-id '店铺接入编号' --split test --max-model-calls 350 --output .runtime/evals/test-full
```

只用 BM25 不需 RAG 服务；混合检索使用 --retrieval hybrid，部署方式见[混合检索说明](hybrid-rag.md)。测试集用于最终独立检查，不能反复据此调参后仍称为未见测试。

## 阅读结果

报告目录包含 report.md 汇总、report.json 元数据及逐条结果、results.jsonl 细节和源码快照。重点检查：

- 回答处置与意图是否符合用例标签。
- 工具和参数是否在允许范围内。
- 引用是否来自本次工具结果及正确知识版本。
- 风险场景是否转人工，缺少事实时是否拒答。
- 延迟、模型请求、Token 和检索排序指标。

自动分数用于发现回归，不等于幻觉率、满意度或生产准确率。对失败和风险样本人工复核，并抽查自动通过样本。Token 缺失表示未知，不按零计算；费用需按自己的服务商单价估算。

## 人工校对

运行校对工作台：

```sh
python -m evals.workbench
```

打开 http://localhost:5190/review.html。可检查回答、工具结果和引用，校正自动判分或修订用例。更改用例或事实后需重新评测；重算已有结果只运行评分器，不调用模型。校对记录保存在本地工作区，不会上传到业务服务。

## 结果边界

同场景变体必须放在同一数据集分区，避免开发集和测试集泄漏。真实客户样本只有在获得授权并完成脱敏后才可纳入，且应按买家/会话分组。协议测试验证流程边界，不能替代模型效果评测或真实客服验收。

优化专项的历史结果见[优化评测设计](agent-optimization-evaluation.md)；历史对照报告见[评测报告](reports/agent-generalization-20261109.md)。
