"""Regression checks for clarification, evidence gaps, handoff, and retries."""

import json
from unittest.mock import AsyncMock

import httpx
import pytest
from copilot.clients.llm import LLMClient, LLMResponse
from copilot.graph import DraftGraph
from test_fakes import FakeBusinessClient

from test_model_agent import client_with, context, settings


async def test_ambiguous_question_becomes_clarification_draft_and_keeps_resolution(tmp_path):
    config = settings(tmp_path)
    graph = DraftGraph(config, FakeBusinessClient(config))
    graph.agent.client = client_with(
        LLMResponse(
            json.dumps(
                {
                    "outcome": "clarify",
                    "content": "您想问哪一款商品？",
                    "evidence_ids": [],
                    "product_card_ids": [],
                },
                ensure_ascii=False,
            ),
            [],
        )
    )

    payload = context("这个多少钱？")
    payload["pending_questions"] = [
        {"message_id": "message-1", "message_type": "text", "content": "这个多少钱？"}
    ]
    result = await graph.generate(payload)

    assert result["outcome"] == "draft"
    assert result["resolution"] == "clarify"
    assert result["question_results"][0]["resolution"] == "clarify"
    assert result["citations"] == []


@pytest.mark.parametrize(
    "outcome,expected",
    [("insufficient_evidence", "insufficient_evidence"), ("needs_human", "needs_human")],
)
async def test_no_draft_keeps_evidence_gap_separate_from_handoff(tmp_path, outcome, expected):
    config = settings(tmp_path)
    graph = DraftGraph(config, None)
    graph._generate_single = AsyncMock(
        return_value={
            "outcome": outcome,
            "content": "处理结果",
            "risk_codes": [],
            "citations": [],
            "tool_trace": [],
        }
    )
    payload = context("请帮我查一下")
    payload["pending_questions"] = [
        {"message_id": "q1", "message_type": "text", "content": "请帮我查一下"},
        {"message_id": "q2", "message_type": "text", "content": "具体是什么情况？"},
    ]

    result = await graph.generate(payload)

    assert result["outcome"] == expected
    assert result["resolution"] == (
        "insufficient_evidence" if outcome == "insufficient_evidence" else "handoff"
    )


async def test_model_client_retries_transient_rate_limit_only_once(tmp_path, monkeypatch):
    config = settings(tmp_path)
    attempts = 0

    def respond(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, request=request)
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]},
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        "copilot.clients.llm.httpx.AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )

    result = await LLMClient(config).chat([{"role": "user", "content": "hello"}])

    assert result.content == "ok"
    assert attempts == 2


async def test_model_client_does_not_retry_authentication_error(tmp_path, monkeypatch):
    config = settings(tmp_path)
    attempts = 0

    def respond(request):
        nonlocal attempts
        attempts += 1
        return httpx.Response(401, request=request)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        "copilot.clients.llm.httpx.AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs),
    )

    with pytest.raises(httpx.HTTPStatusError):
        await LLMClient(config).chat([{"role": "user", "content": "hello"}])

    assert attempts == 1
