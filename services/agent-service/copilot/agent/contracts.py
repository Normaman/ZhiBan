"""严格定义模型输出和单次运行中的 LangGraph 状态。

初学者可以把这里看成两类“数据表格”：Pydantic 模型约束模型必须返回什么，
TypedDict 则描述图节点之间传递什么。它们都只负责数据形状，不负责查询业务数据。
"""

from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class DraftAnswer(BaseModel):
    """模型最后交给业务层的草稿格式；extra=forbid 会拒绝多余字段。"""
    model_config = ConfigDict(extra="forbid", strict=True)
    outcome: str = Field(pattern="^(draft|clarify|needs_human|insufficient_evidence)$")
    content: str = Field(min_length=1, max_length=4000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    product_card_ids: list[str] = Field(default_factory=list, max_length=3)


class Verification(BaseModel):
    """回复审核模型的结果。issues 是受限枚举，避免自由文本难以稳定处理。"""
    model_config = ConfigDict(extra="forbid", strict=True)
    supported: bool
    issues: list[
        Literal[
            "price_scope",
            "price_value",
            "stock_value",
            "spec_identity",
            "minimum_comparison",
            "unsupported_promise",
            "missing_answer",
            "citation_missing",
            "response_guideline",
            "reply_verbosity",
            "other",
        ]
    ] = Field(default_factory=list, max_length=12)


class SocialVerification(Verification):
    """纯寒暄场景的额外审核项：确认没有混入业务事实或操作承诺。"""
    issues: list[
        Literal[
            "response_guideline",
            "reply_verbosity",
            "business_claims",
            "unsupported_promise",
            "missing_answer",
            "other",
        ]
    ] = Field(default_factory=list, max_length=6)
    question_is_social: bool
    contains_business_claims: bool
    contains_action_commitment: bool


class AgentState(TypedDict, total=False):
    """ModelAgent 子图的共享状态。

    每个节点只返回自己更新的键；LangGraph 将更新合并到状态中。
    messages 是模型对话，calls 是待执行工具，rounds 限制模型循环次数，
    answer 是最终草稿及证据结果。total=False 表示中间阶段允许字段尚未出现。
    """
    messages: list[dict]
    calls: list
    rounds: int
    citation_retries: int
    replan_requested: bool
    recovery_issues: list[str]
    answer: dict
