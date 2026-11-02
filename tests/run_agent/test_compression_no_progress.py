"""Model-free no-progress compression, persistence and loop-stop regressions."""

from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from openai.types.chat import ChatCompletion

from agent.context_compressor import ContextCompressor, SUMMARY_PREFIX
from hermes_state import SessionDB
from run_agent import AIAgent


@pytest.fixture
def compressor():
    with patch("agent.context_compressor.get_model_context_length", return_value=500_000):
        return ContextCompressor(model="test/model", threshold_percent=0.85, quiet_mode=True)


def _history() -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "stable cached prefix"},
        {"role": "user", "content": SUMMARY_PREFIX + "\naccepted summary"},
        {"role": "assistant", "content": "Prior reply"},
    ]
    for i in range(8):
        messages.extend([{"role": "user", "content": f"question {i}"},
                         {"role": "assistant", "content": f"answer {i}"}])
    return messages


def _nonshrinking_summary(comp):
    comp._previous_summary = "accepted summary"
    comp._find_tail_cut_by_tokens = MagicMock(
        side_effect=lambda messages, head_end, token_budget=None: head_end + 1,
    )

    def generate(*args, **kwargs):
        comp._previous_summary = "uncommitted candidate"
        return "larger candidate " * 2000

    comp._generate_summary = MagicMock(side_effect=generate)


def test_rejected_candidate_preserves_history_summary_and_count(compressor):
    messages = _history()
    messages[-1]["codex_reasoning_items"] = [{"type": "reasoning", "encrypted_content": "opaque replay"}]
    original = deepcopy(messages)
    _nonshrinking_summary(compressor)
    result = compressor.compress(messages, current_tokens=450_000)
    assert result is messages
    assert messages == original
    assert compressor._previous_summary == "accepted summary"
    assert compressor.compression_count == 0
    assert compressor._last_compress_no_progress is True
    assert compressor._last_compress_aborted is False


def test_rejected_fallback_does_not_report_messages_dropped(compressor):
    messages = _history()
    compressor._find_tail_cut_by_tokens = MagicMock(
        side_effect=lambda messages, head_end, token_budget=None: head_end + 1,
    )
    compressor._generate_summary = MagicMock(return_value=None)
    compressor._build_static_fallback_summary = MagicMock(return_value="fallback " * 10000)
    result = compressor.compress(messages, current_tokens=450_000)
    assert result is messages
    assert compressor._last_summary_dropped_count == 0
    assert compressor._last_summary_fallback_used is False


def test_all_protected_returns_original_without_summary(compressor):
    messages = _history()
    original = deepcopy(messages)
    compressor._find_tail_cut_by_tokens = MagicMock(side_effect=lambda messages, head_end, token_budget=None: head_end)
    compressor._generate_summary = MagicMock()
    result = compressor.compress(messages, current_tokens=450_000)
    assert result is messages
    assert messages == original
    assert compressor._last_compress_no_progress is True
    compressor._generate_summary.assert_not_called()
    assert compressor.compression_count == 0


def test_reset_clears_blocked_compression_state(compressor):
    compressor._last_compress_no_progress = True
    compressor.on_session_reset()
    assert compressor._last_compress_no_progress is False


def test_rejection_blocks_automatic_preflight_until_manual_retry(compressor):
    _nonshrinking_summary(compressor)
    compressor.compress(_history(), current_tokens=450_000)
    assert compressor._ineffective_compression_count == 1
    assert not compressor.should_compress(450_000)


def test_manual_retry_can_accept_a_useful_candidate(compressor):
    _nonshrinking_summary(compressor)
    compressor.compress(_history(), current_tokens=450_000)
    compressor._generate_summary = MagicMock(return_value="Small useful summary")
    compressor._find_tail_cut_by_tokens = MagicMock(side_effect=lambda messages, head_end, token_budget=None: len(messages) - 2)
    messages = _history()
    for msg in messages[3:-2]:
        msg["content"] *= 1000
    result = compressor.compress(messages, current_tokens=450_000, force=True)
    assert compressor._last_compress_no_progress is False
    assert result != messages
    assert compressor.compression_count == 1


def test_second_weak_candidate_is_not_committed(compressor):
    messages = _history()
    for msg in messages[3:]:
        msg["content"] = "x" * 10000
    compressor._find_tail_cut_by_tokens = MagicMock(
        side_effect=lambda messages, head_end, token_budget=None: head_end + 1,
    )
    compressor._generate_summary = MagicMock(return_value="Small summary")
    first = compressor.compress(messages, current_tokens=450_000)
    assert first != messages
    assert 0 < compressor._last_compression_savings_pct < 10
    second = compressor.compress(messages, current_tokens=450_000)
    assert second is messages
    assert compressor.compression_count == 1
    assert compressor._last_compress_no_progress is True


@pytest.fixture
def agent_factory(tmp_path):
    with (
        patch("run_agent.get_tool_definitions", return_value=[]),
        patch("run_agent.check_toolset_requirements", return_value={}),
        patch("run_agent.OpenAI") as client_factory,
        patch("agent.context_compressor.get_model_context_length", return_value=500_000),
    ):
        def make(name="source"):
            db = SessionDB(db_path=tmp_path / f"{name}.db")
            db.create_session(session_id=name, source="test")
            agent: Any = AIAgent(
                api_key="test-key", base_url="https://openrouter.ai/api/v1", provider="openrouter",
                model="test/model", quiet_mode=True, session_db=db, session_id=name,
                skip_context_files=True, skip_memory=True,
            )
            agent._compression_feasibility_checked = True
            agent._cached_system_prompt = "stable cached prefix"
            agent._use_prompt_caching = False
            agent.tool_delay = 0
            agent.max_iterations = 3
            return agent, db, client_factory.return_value
        yield make


def test_wrapper_rejection_does_not_rotate_or_invalidate(agent_factory):
    agent, db, _ = agent_factory()
    messages = _history()
    original = deepcopy(messages)
    _nonshrinking_summary(agent.context_compressor)
    before_count = db._conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    with patch.object(agent, "_invalidate_system_prompt") as invalidate:
        result, prompt = agent._compress_context(messages, "sys", approx_tokens=450_000)
    assert agent.session_id == "source"
    assert result is messages
    assert result == original
    assert prompt == "stable cached prefix"
    invalidate.assert_not_called()
    assert db.get_session("source")["end_reason"] is None
    assert db._conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == before_count
    assert db.get_compression_lock_holder("source") is None


def test_accepted_wrapper_roundtrip_preserves_latest_request(agent_factory):
    agent, db, _ = agent_factory()
    messages = _history()
    for msg in messages[3:-2]:
        msg["content"] *= 1000
    messages[-2]["content"] = "latest request must survive"
    agent.context_compressor._generate_summary = MagicMock(return_value="Small useful summary")
    agent.context_compressor.tail_token_budget = 500
    result, _ = agent._compress_context(messages, "sys", approx_tokens=450_000)
    assert agent.session_id != "source"
    agent._flush_messages_to_session_db(result, None)
    assert db.resolve_resume_session_id("source") == agent.session_id
    resumed = db.get_messages_as_conversation(agent.session_id)
    assert any(m["content"] == "latest request must survive" for m in resumed)
    assert db.get_compression_lock_holder("source") is None


def _response(content="done", *, tool=False, tokens=10):
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool:
        message["tool_calls"] = [{"id": "call_test", "type": "function", "function": {
            "name": "terminal", "arguments": '{"command":"pwd"}',
        }}]
    return ChatCompletion.model_validate({
        "id": "test-response", "object": "chat.completion", "created": 0, "model": "test/model",
        "choices": [{"index": 0, "finish_reason": "tool_calls" if tool else "stop", "message": message}],
        "usage": {"prompt_tokens": tokens, "completion_tokens": 2, "total_tokens": tokens + 2},
    })


def test_blocked_turn_finalizes_without_api_or_extra_summary(agent_factory):
    agent, db, client = agent_factory()
    agent.context_compressor._last_compress_no_progress = True
    client.chat.completions.create.return_value = _response()
    with patch.object(agent, "_handle_max_iterations") as extra_summary:
        result = agent.run_conversation("continue")
    assert result["failed"] is True
    assert result["completed"] is False
    assert result["turn_exit_reason"] == "compression_no_progress"
    assert "compress" in result["final_response"].lower()
    assert result["api_calls"] == 0
    client.chat.completions.create.assert_not_called()
    extra_summary.assert_not_called()
    assert agent.session_id == "source"
    assert any(m["content"] == "continue" for m in db.get_messages_as_conversation("source"))


@pytest.mark.parametrize("max_iterations", [1, 3])
def test_post_tool_rejection_stops_before_another_model_call(agent_factory, max_iterations):
    agent, _, client = agent_factory()
    agent.max_iterations = max_iterations
    agent.tools = [{"type": "function", "function": {"name": "terminal", "description": "test", "parameters": {"type": "object"}}}]
    agent.valid_tool_names = {"terminal"}
    client.chat.completions.create.side_effect = [_response("checking", tool=True, tokens=450_000), _response()]

    def reject(messages, system_message, **kwargs):
        agent.context_compressor._last_compress_no_progress = True
        return messages, agent._cached_system_prompt

    with (
        patch.object(agent, "_compress_context", side_effect=reject),
        patch("run_agent.handle_function_call", return_value='{"output":"ok"}'),
        patch.object(agent, "_handle_max_iterations", return_value="unexpected extra summary") as extra_summary,
    ):
        result = agent.run_conversation("work")
    assert result["failed"] is True
    assert result["turn_exit_reason"] == "compression_no_progress"
    assert result["api_calls"] == 1
    assert client.chat.completions.create.call_count == 1
    extra_summary.assert_not_called()
    assert any(m.get("tool_call_id") == "call_test" for m in result["messages"])


def test_blocked_app_server_turn_does_not_start_a_subprocess(agent_factory):
    agent, _, client = agent_factory()
    agent.api_mode = "codex_app_server"
    agent.context_compressor._last_compress_no_progress = True
    with patch.object(agent, "_run_codex_app_server_turn", return_value={"failed": False}) as launch:
        result = agent.run_conversation("continue")
    assert result["failed"] is True
    assert result["turn_exit_reason"] == "compression_no_progress"
    launch.assert_not_called()
    client.chat.completions.create.assert_not_called()


def test_context_overflow_rejection_does_not_retry_model(agent_factory):
    import httpx
    from openai import BadRequestError

    agent, _, client = agent_factory()
    error = BadRequestError(
        "maximum context length is 500000 tokens; messages resulted in 600000 tokens",
        response=httpx.Response(400, request=httpx.Request("POST", "https://example.test/chat/completions")),
        body={"error": {"message": "maximum context length exceeded"}},
    )
    client.chat.completions.create.side_effect = [error, _response()]

    def reject(messages, system_message, **kwargs):
        agent.context_compressor._last_compress_no_progress = True
        return messages, agent._cached_system_prompt

    with patch.object(agent, "_compress_context", side_effect=reject):
        result = agent.run_conversation("continue", conversation_history=_history())
    assert result["failed"] is True
    assert client.chat.completions.create.call_count == 1


def test_retry_loop_checks_no_progress_before_retrying_transport(agent_factory):
    import httpx
    from openai import APIConnectionError

    agent, _, client = agent_factory()
    agent._api_max_retries = 2

    def first_request(*args, **kwargs):
        agent.context_compressor._last_compress_no_progress = True
        raise APIConnectionError(request=httpx.Request("POST", "https://example.test/chat/completions"))

    client.chat.completions.create.side_effect = first_request
    with patch("agent.conversation_loop.jittered_backoff", return_value=0):
        result = agent.run_conversation("continue")
    assert result["failed"] is True
    assert result["turn_exit_reason"] == "compression_no_progress"
    assert client.chat.completions.create.call_count == 1


@pytest.mark.parametrize("blocked", [True, False])
def test_background_review_is_suppressed_only_for_blocked_compression(agent_factory, blocked):
    agent, _, client = agent_factory()
    agent.context_compressor._last_compress_no_progress = blocked
    agent._skill_nudge_interval = 1
    agent._iters_since_skill = 5
    agent.valid_tool_names = {"skill_manage"}
    client.chat.completions.create.return_value = _response()
    with patch.object(agent, "_spawn_background_review") as review:
        result = agent.run_conversation("continue")
    assert result["failed"] is blocked
    assert review.call_count == (0 if blocked else 1)
    if blocked:
        assert agent._iters_since_skill == 5


def test_other_agent_is_not_blocked(agent_factory):
    blocked, _, _ = agent_factory("blocked")
    blocked.context_compressor._last_compress_no_progress = True
    other, _, client = agent_factory("other")
    client.chat.completions.create.return_value = _response("other agent works")
    result = other.run_conversation("hello")
    assert result["failed"] is False
    assert result["completed"] is True
    assert result["final_response"] == "other agent works"
