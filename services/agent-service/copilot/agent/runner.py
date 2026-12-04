"""用 LangGraph 执行有轮次上限的“模型 → 工具 → 模型”流程。

Unlike the desktop loop, a run can only propose a draft or handoff. The loop
has no access to the platform sender or business database. Run history comes
from Spring's persisted conversation, rather than a second transcript store.
"""

import asyncio
import json

import httpx
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from ..clients.llm import LLMClient
from ..knowledge.guidelines import response_guidelines
from .context import conversation_messages, non_factual_scope
from .contracts import AgentState
from .intent import asks_inventory
from .prompts import SYSTEM_PROMPT
from .tool_executor import ToolExecutor
from .understanding import analyze
from .validation import build_validator


class ModelAgent:
    """单次客服问题的模型工具编排器；最终只返回草稿和依据。"""

    def __init__(self, settings, connector, client=None):
        """保存配置、Spring connector，并允许注入模型客户端。"""
        self.settings = settings
        self.connector = connector
        self.client = client or LLMClient(settings)

    async def generate(self, context):
        """准备上下文、工具和图，然后运行一次 Agent 流程。

        context 由 Spring 业务服务提供；本方法不负责审批或给买家发送消息。
        """
        # 每轮新建 ToolExecutor，因此查询缓存、证据和 trace 均只属于本次运行。
        tools = ToolExecutor(context, self.connector, self.settings.tool_concurrency)
        social_only = context.get("understanding", {}).get("intents") == ["social"]
        inventory_question = (
            "inventory" in context.get("understanding", {}).get("intents", [])
            if context.get("understanding")
            else asks_inventory(context["message"]["content"])
        )
        # 将历史、当前消息和系统提示词整理成模型 API 所需的 messages 数组。
        messages, history_truncated = conversation_messages(context)
        guidelines = response_guidelines(context)
        if len(guidelines) > 30 or sum(len(e["evidence_text"]) for e in guidelines) > 16000:
            return {
                "outcome": "needs_human",
                "content": "客服回答规范过多，请精简后重新生成或由人工处理。",
                "citations": [],
                "risk_codes": ["RESPONSE_GUIDELINES_TOO_LONG"],
                "engine": "llm_agent",
                "model": self.settings.llm_model,
                "model_calls": 0,
                "tool_trace": [],
                "history_truncated": history_truncated,
            }
        if guidelines:
            messages.insert(
                1,
                {
                    "role": "user",
                    "content": json.dumps({"response_guidelines": guidelines}, ensure_ascii=False),
                },
            )
        model_calls = 0
        verification = {
            "checks": [],
            "repair_attempted": False,
            "scope": "non_factual" if social_only else "business_facts",
            "recoveries": [],
        }

        def recover(state, issues):
            """校验失败时决定是否允许回到模型补查；恢复次数和轮数都有限制。"""
            # Semantic replanning requires the structured understanding stage.
            # With NLU disabled, only citation recovery remains available.
            if not self.settings.nlu_enabled and issues != ["citation_missing"]:
                return None
            if (
                tools.blocked_error
                or len(verification["recoveries"]) >= 2
                or state.get("rounds", 0) >= self.settings.llm_max_rounds
            ):
                return None
            verification["recoveries"].append({"issues": issues})
            return {
                "messages": [
                    *state["messages"],
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "validation_feedback": issues,
                                "instruction": "重新核对当前问题、对象及已有证据。补查缺失事实或修正查询；不要重复无进展的请求。仍无法确认时请求澄清或交给人工，不编造事实。",
                            },
                            ensure_ascii=False,
                        ),
                    },
                ],
                "recovery_issues": issues,
                "replan_requested": True,
            }

        async def replan(state):
            """把校验反馈交给意图分析，再更新对话消息并回到模型节点。"""
            nonlocal model_calls, social_only, inventory_question
            if self.settings.nlu_enabled:
                model_calls += 1
                revised = await analyze(
                    {
                        **context,
                        "analysis_feedback": {
                            "issues": state.get("recovery_issues", []),
                            "queries": [
                                {"name": t["name"], "status": t["status"]} for t in tools.trace[-8:]
                            ],
                            "evidence": [
                                {**e, "evidence_text": e.get("evidence_text", "")[:1600]}
                                for e in list(tools.evidence.values())[-10:]
                            ],
                        },
                    },
                    self.client,
                )
                context["understanding"] = revised
                if revised["risk_flags"] or "after_sales_action" in revised["intents"]:
                    tools.needs_human = True
                social_only = revised["intents"] == ["social"]
                inventory_question = "inventory" in revised["intents"]
                verification["scope"] = "non_factual" if social_only else "business_facts"
                verification["recoveries"][-1]["understanding"] = revised
            updated_messages = [*state["messages"]]
            updated_messages[0] = {
                "role": "system",
                "content": SYSTEM_PROMPT + non_factual_scope(context),
            }
            return {
                "messages": [
                    *updated_messages,
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "revised_understanding": context.get("understanding", {}),
                                "instruction": "上次草稿未通过检查；根据更新后的理解与真实查询结果继续处理。",
                            },
                            ensure_ascii=False,
                        ),
                    },
                ],
                "replan_requested": False,
            }

        async def model(state):
            """图节点：向模型询问下一步；返回可能含工具调用的 assistant 消息。"""
            nonlocal model_calls
            if tools.needs_human or tools.blocked_error:
                return {"calls": []}
            model_calls += 1
            response = (
                await self.client.chat(state["messages"], use_tools=False)
                if social_only
                else await self.client.chat(
                    state["messages"], tools.schemas()
                )
            )
            if social_only and response.tool_calls:
                raise ValueError("SOCIAL_TOOL_NOT_ALLOWED")
            return {
                "messages": [*state["messages"], response.message()],
                "calls": response.tool_calls,
                "rounds": state["rounds"] + 1,
            }

        async def execute(state):
            """图节点：执行模型请求的工具，并把结果作为 tool 消息追加到状态。"""
            results = await tools.execute_parallel(state["calls"])
            return {"messages": [*state["messages"], *results], "calls": []}

        def record_call():
            """记录额外的格式修复/审核模型调用，供运行状态统计。"""
            nonlocal model_calls
            model_calls += 1

        finalize_answer = build_validator(
            context=context,
            tools=tools,
            client=self.client,
            settings=self.settings,
            guidelines=guidelines,
            verification=verification,
            recover=recover,
            record_call=record_call,
            scope=lambda: (social_only, inventory_question),
        )

        async def finalize(state):
            """图节点：交给 validator 检查草稿、证据和引用。"""
            result = await finalize_answer(state)
            if result.get("replan_requested"):
                return result
            return {**result, "replan_requested": False}

        def route(state):
            """条件路由：有工具调用且未达到上限则执行工具，其余情况进入校验。"""
            if (
                tools.needs_human
                or not state.get("calls")
                or state["rounds"] >= self.settings.llm_max_rounds
            ):
                return "validate_draft"
            return "execute_tools"

        # 下面定义 LangGraph 的节点和有向边；条件边实现模型与工具之间的循环。
        graph = StateGraph(AgentState)
        graph.add_node("call_model", model)
        graph.add_node("execute_tools", execute)
        graph.add_node("validate_draft", finalize)
        graph.add_node("replan", replan)
        graph.add_edge(START, "call_model")
        graph.add_conditional_edges("call_model", route)
        graph.add_conditional_edges(
            "execute_tools", lambda _: "validate_draft" if tools.needs_human else "call_model"
        )
        graph.add_conditional_edges(
            "validate_draft",
            lambda state: "replan" if state.get("replan_requested") else END,
        )
        graph.add_edge("replan", "call_model")
        try:
            # recursion_limit 防止图节点异常循环；wait_for 限制整次运行时长。
            result = await asyncio.wait_for(
                graph.compile().ainvoke(
                    {"messages": messages, "rounds": 0},
                    {"recursion_limit": self.settings.llm_max_rounds * 4 + 8},
                ),
                timeout=self.settings.agent_timeout,
            )
            answer = result["answer"]
            if answer["outcome"] == "draft" and answer.get("resolution") != "clarify":
                answer["citations"] = [*answer["citations"], *guidelines]
        except Exception as error:
            # Only allowlisted codes survive. Provider errors can contain secrets.
            code = (
                str(error)
                if type(error) is ValueError
                and str(error)
                in {
                    "INVALID_MODEL_CITATIONS",
                    "DRAFT_NOT_SUPPORTED",
                    "AGENT_STEP_LIMIT",
                    "VERIFICATION_FAILED",
                    "INVALID_PRODUCT_CARDS",
                    "SOCIAL_TOOL_NOT_ALLOWED",
                    "SOCIAL_INTENT_CONFLICT",
                    "INVALID_CLARIFICATION",
                }
                else "MODEL_TIMEOUT"
                if isinstance(error, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException))
                else "MODEL_AUTH_REJECTED"
                if isinstance(error, httpx.HTTPStatusError)
                and error.response.status_code in {401, 403}
                else "MODEL_RATE_LIMITED"
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 429
                else "MODEL_SERVICE_UNAVAILABLE"
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code >= 500
                else "MODEL_RESPONSE_INVALID"
                if isinstance(error, ValidationError)
                else "MODEL_REQUEST_FAILED"
            )
            answer = {
                "outcome": "needs_human",
                "content": {
                    "DRAFT_NOT_SUPPORTED": "草稿与查询依据不一致，自动修正后仍未通过。请重新生成或人工核实。",
                    "INVALID_MODEL_CITATIONS": "草稿引用未通过校验，请重新生成或人工核实。",
                    "INVALID_PRODUCT_CARDS": "草稿中的商品卡片未通过核验，请重新生成或人工核实。",
                    "SOCIAL_TOOL_NOT_ALLOWED": "当前回应超出非业务交流范围，请重新生成或人工核实。",
                    "SOCIAL_INTENT_CONFLICT": "本条消息包含业务诉求，不能仅作礼貌回应。请重新生成或人工核实。",
                    "INVALID_CLARIFICATION": "澄清问题格式不正确，请重新生成或人工核实。",
                    "AGENT_STEP_LIMIT": "本次查询达到处理上限，请缩小问题范围或重新生成。",
                    "VERIFICATION_FAILED": "依据检查未完成，请重新生成或人工核实。",
                    "MODEL_TIMEOUT": "模型处理超时，请重新生成或人工接管。",
                    "MODEL_RESPONSE_INVALID": "模型返回的数据格式不正确，请重新生成或人工核实。",
                    "MODEL_AUTH_REJECTED": "模型服务认证失败，请管理员检查 API Key。",
                    "MODEL_RATE_LIMITED": "模型服务请求过于频繁，请稍后重新生成。",
                    "MODEL_SERVICE_UNAVAILABLE": "模型服务暂时不可用，请稍后重试或人工接管。",
                }.get(code, "模型请求未完成，请重新生成；多次失败时检查模型配置或转人工。"),
                "citations": [],
                "risk_codes": [code],
            }
        return {
            **answer,
            "resolution": answer.get("resolution", "answer"),
            "engine": "llm_agent",
            "model": self.settings.llm_model,
            "tool_trace": tools.trace,
            "verification": verification,
            "model_calls": model_calls,
            "history_truncated": history_truncated,
            "missing_requirements": sorted(tools.missing) if answer["outcome"] != "draft" else [],
            "understanding": context.get("understanding", {}),
            "order_context": context.get("order_context", {}),
        }
