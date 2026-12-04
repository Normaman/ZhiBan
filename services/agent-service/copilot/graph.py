"""客服草稿外层 LangGraph：校验任务边界，再交给模型 Agent。"""

import asyncio
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .agent.batch import generate_batch
from .agent.runner import ModelAgent
from .agent.understanding import analyze, normalized, prohibited_reply, risk_flags
from .knowledge.guidelines import response_guidelines


class State(TypedDict, total=False):
    """外层图共享状态。节点返回部分字段，LangGraph 将更新合并回此状态。"""
    context: dict
    risk_codes: list[str]
    evidence: list[dict]
    outcome: str
    resolution: str
    content: str
    engine: str
    model: str
    tool_trace: list[dict]
    model_calls: int
    history_truncated: bool
    verification: dict
    understanding: dict
    order_context: dict
    product_cards: list[dict]


class DraftGraph:
    """一次客服问题从规则检查、模型决策到草稿结果的流程图。"""

    def __init__(self, settings, connector):
        """保存依赖并编译外层图；后续每条消息调用同一编译图。"""
        self.settings = settings
        self.connector = connector
        self.agent = ModelAgent(settings, connector)
        # 注册图节点。每个节点是一个函数，接收当前状态并返回需要更新的字段。
        graph = StateGraph(State)
        graph.add_node("policy_gate", self.gate)
        graph.add_node("understand", self.understand)
        graph.add_node("compose", self.compose)
        graph.add_node("model_agent", self.run_model)
        # 主干：安全检查 → 模型理解 → 内层模型/工具循环；无模型时安全停止。
        # model_agent 内部另有工具循环，外层图不展开其节点细节。
        graph.add_edge(START, "policy_gate")
        # 安全门发现问题或模型未配置时直接结束，不执行工具查询。
        graph.add_conditional_edges(
            "policy_gate",
            lambda s: "compose" if s.get("outcome") else "understand",
        )
        # 意图理解发现风险就收尾转人工；安全时才进入模型工具 Agent。
        graph.add_conditional_edges(
            "understand", lambda s: "compose" if s.get("outcome") else "model_agent"
        )
        graph.add_edge("compose", END)
        graph.add_edge("model_agent", END)
        self.graph = graph.compile()

    def gate(self, state):
        """模型调用前的规则检查：批量大小、消息类型、风险、歧义和规范长度。"""
        context = state["context"]
        msg = context["message"]
        history = (
            ""
            if "pending_questions" in context
            else "\n".join(
                m["content"]
                for m in context.get("history", [])
                if m["direction"] == "inbound" and m.get("message_type") != "order_info"
            )
        )
        text = msg["content"]
        pending = context.get("pending_questions", [])
        if len(pending) > 8 or sum(len(q["content"]) for q in pending) > 12000:
            return {
                "outcome": "needs_human",
                "risk_codes": ["QUESTION_BATCH_TOO_LARGE"],
                "evidence": [],
            }
        if any(
            q.get("message_type")
            not in {"text", "emotion", "goods_inquiry", "goods_spec", "order_info"}
            for q in pending
        ):
            return {
                "outcome": "needs_human",
                "risk_codes": ["UNSUPPORTED_MESSAGE_TYPE"],
                "evidence": [],
            }
        if msg["message_type"] not in {
            "text",
            "emotion",
            "goods_inquiry",
            "goods_spec",
            "order_info",
        }:
            return {
                "outcome": "needs_human",
                "risk_codes": ["UNSUPPORTED_MESSAGE_TYPE"],
                "evidence": [],
            }
        if not self.settings.model_configured:
            return {
                "outcome": "needs_human",
                "risk_codes": ["MODEL_NOT_CONFIGURED"],
                "evidence": [],
            }
        buyer_text = "" if msg["message_type"] == "order_info" else text
        flags = risk_flags(buyer_text + "\n" + history)
        if any(normalized(term) in normalized(buyer_text) for term in self.settings.handoff_terms):
            flags.append("configured_handoff")
        if flags and (not self.settings.nlu_enabled or "configured_handoff" in flags):
            return {
                "outcome": "needs_human",
                "risk_codes": ["MANDATORY_HANDOFF"],
                "evidence": [],
                "understanding": {"source": "safety_rules", "risk_flags": flags},
            }
        guidelines = response_guidelines(context)
        if len(guidelines) > 30 or sum(len(g["evidence_text"]) for g in guidelines) > 16000:
            return {
                "outcome": "needs_human",
                "risk_codes": ["RESPONSE_GUIDELINES_TOO_LONG"],
                "evidence": [],
            }
        if context.get("product_context", {}).get("ambiguous") and not self.settings.nlu_enabled:
            return {
                "outcome": "needs_human",
                "risk_codes": ["PRODUCT_CONTEXT_AMBIGUOUS"],
                "evidence": [],
            }
        return {"risk_codes": []}

    async def understand(self, state):
        """调用意图分析模型；失败或识别到风险诉求时安全地转人工。"""
        if not self.settings.nlu_enabled:
            return {}
        try:
            understanding = await analyze(state["context"], self.agent.client)
        except Exception:
            return {
                "outcome": "needs_human",
                "risk_codes": ["INTENT_ANALYSIS_FAILED"],
                "evidence": [],
                "understanding": {"source": "model", "failed": True},
            }
        context = {**state["context"], "understanding": understanding}
        if understanding.get("product_scope") == "catalog" and understanding.get(
            "product_keywords"
        ):
            context["product_context"] = {}
            context["platform_product_facts"] = {}
        if understanding["risk_flags"] or "after_sales_action" in understanding["intents"]:
            return {
                "context": context,
                "understanding": understanding,
                "outcome": "needs_human",
                "risk_codes": ["MANDATORY_HANDOFF"],
                "evidence": [],
            }
        order = context.get("order_context", {})
        if context["message"]["message_type"] == "order_info":
            return {
                "context": context,
                "understanding": understanding,
                "outcome": "insufficient_evidence",
                "risk_codes": ["INTENT_UNCLEAR"],
                "evidence": [],
                "order_context": order,
            }
        return {"context": context, "understanding": understanding, "order_context": order}

    async def run_model(self, state):
        """调用内层 ModelAgent 图，并把最终草稿引用转换为外层 evidence。"""
        result = await self.agent.generate(state["context"])
        return {**result, "evidence": result["citations"]}

    async def compose(self, state):
        """整理规则拦截、配置缺失或需人工处理的结果。"""
        outcome = state.get("outcome", "insufficient_evidence")
        risks = state.get("risk_codes", [])
        clarification = (
            "还不能确定数量问题指的是当前库存还是每份包含数量，请人工确认。"
            if state.get("understanding", {}).get("quantity_meaning") == "unclear"
            else "暂时没能确定这条消息的具体诉求，请人工核实。"
        )
        if outcome != "draft":
            if "MODEL_NOT_CONFIGURED" in risks:
                content = "模型尚未配置，无法生成回复草稿。请管理员完成模型配置后重试。"
            elif "ORDER_DETAILS_INCOMPLETE" in risks:
                content = "订单归属已核对，但平台本次未返回所需的发货、物流或售后状态，请人工核实。"
            elif state.get("order_context") and "INTENT_UNCLEAR" in risks:
                content = "已核对订单归属，请说明要咨询的订单问题。"
            elif "ORDER_FACTS_REQUIRED" in risks:
                content = "需要核对该买家的订单事实，请关联订单后查询；不能按通用规则猜测订单进度。"
            elif "INTENT_UNCLEAR" in risks:
                content = clarification
            elif outcome == "needs_human":
                content = "该咨询需要人工核实处理。"
            else:
                content = "当前依据不足，请补充商品信息或转人工核实。"
            return {
                "content": content,
                "engine": "llm_agent"
                if state.get("understanding", {}).get("source") == "model"
                else "policy",
                "model": self.settings.llm_model
                if state.get("understanding", {}).get("source") == "model"
                else None,
            }
        return {"content": "本次处理未生成可用回复，请重新运行或转人工。", "engine": "policy"}

    async def _generate_single(self, context):
        """处理单条咨询；将超时、安全拒绝等情况归一化为统一结果结构。"""
        pending = context.get("pending_questions", [])
        if pending:
            context = {
                **context,
                "message": {
                    **context["message"],
                    "content": pending[0]["content"]
                    if len(pending) == 1
                    else "\n".join(f"{i + 1}. {q['content']}" for i, q in enumerate(pending)),
                },
            }
        try:
            # ainvoke 是 LangGraph 异步执行入口；外层 wait_for 限制整个问题的耗时。
            state = await asyncio.wait_for(
                self.graph.ainvoke({"context": context}), timeout=self.settings.agent_timeout
            )
        except asyncio.TimeoutError:
            state = {
                "outcome": "needs_human",
                "content": "本次处理超时，请重试或人工核实。",
                "engine": "policy",
                "risk_codes": ["MODEL_TIMEOUT"],
            }
        if state["outcome"] == "draft" and prohibited_reply(state["content"]):
            state = {
                **state,
                "outcome": "needs_human",
                "content": "草稿含不允许的引流、评价激励或越权承诺，请人工核实。",
                "evidence": [],
                "risk_codes": prohibited_reply(state["content"]),
            }
        return {
            "run_id": context["id"],
            "message_id": context["message_id"],
            "conversation_revision": context["conversation_revision"],
            "knowledge_version": context.get("knowledge_version"),
            "outcome": state["outcome"],
            "resolution": state.get("resolution", "answer"),
            "content": state["content"],
            "citations": state.get("evidence", []),
            "risk_codes": state.get("risk_codes", []),
            "engine": state["engine"],
            "model": state.get("model"),
            "tool_trace": state.get("tool_trace", []),
            "model_calls": state.get("model_calls", 0)
            + int(state.get("understanding", {}).get("source") == "model"),
            "understanding": state.get("understanding", {}),
            "order_context": state.get("context", {}).get(
                "order_context", state.get("order_context", {})
            ),
            "verification": state.get("verification", {}),
            "history_truncated": state.get("history_truncated", False),
            "product_cards": state.get("product_cards", []) if state["outcome"] == "draft" else [],
        }

    async def generate(self, context):
        """批量咨询入口：由 batch 模块拆分调度问题，再调用单条处理函数。"""
        return await generate_batch(context, self.settings, self._generate_single)
