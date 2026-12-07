import json
import math
from decimal import Decimal
from types import SimpleNamespace

import langchain_aws
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.agent import provider
from app.agent.budget import (
    _sanitize_response_value,
    conservative_input_token_estimate,
    estimated_cost_for_tokens,
)
from app.agent.provider import (
    _extract_provider_request_id,
    _extract_token_usage,
    _nova_json_schema,
    _strip_hidden_reasoning,
    _strip_provider_response_headers,
    invoke_live_agent,
    live_model,
    propose_live_candidates,
    propose_live_candidates_with_evidence,
)
from app.config.settings import Settings
from app.domain.schemas import TripRequest
from app.tools.registry import AVAILABLE_TOOLS


@pytest.fixture(autouse=True)
def _disable_response_evidence_database_write_for_unit_tests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        provider,
        "record_model_response_evidence",
        lambda _attempt_id, evidence, **_kwargs: (_sanitize_response_value(evidence), "f" * 64),
    )


def _live_test_settings() -> Settings:
    return Settings(
        model_provider="OPENAI_COMPATIBLE",
        model_name="offline-contract-test-model",
        api_base="https://api.example.test/v1",
        api_key="unit-test-only",
        max_cost_usd=Decimal("0.20"),
        max_batch_cost_usd=Decimal("1.00"),
        budget_batch_id="voyagemind-test-provider-contract",
        model_input_usd_per_million_tokens=Decimal("0.10"),
        model_output_usd_per_million_tokens=Decimal("0.50"),
        model_pricing_version="offline-contract-test-v1",
    )


def test_cost_estimates_are_rounded_up_and_include_reservation_margin() -> None:
    input_price = Decimal("0.15")
    output_price = Decimal("0.60")

    actual = estimated_cost_for_tokens(1_000, 500, input_price, output_price, reservation=False)
    reserved = estimated_cost_for_tokens(1_000, 500, input_price, output_price, reservation=True)

    assert actual == Decimal("0.000450")
    assert reserved == Decimal("0.000563")


def test_input_estimate_counts_utf8_payload_and_protocol_headroom() -> None:
    payload = {"text": "Auckland → Wānaka"}
    encoded_bytes = len('{"text": "Auckland → Wānaka"}'.encode("utf-8"))

    estimate = conservative_input_token_estimate(payload)

    assert estimate == math.ceil(encoded_bytes * 1.25) + 512


@pytest.mark.parametrize("value", [Decimal("-0.01"), Decimal("NaN"), Decimal("Infinity")])
def test_cost_caps_must_be_finite_and_non_negative(value: Decimal) -> None:
    with pytest.raises(ValidationError):
        Settings(max_cost_usd=value)


def test_model_prices_must_be_configured_as_a_versioned_pair() -> None:
    with pytest.raises(ValidationError):
        Settings(
            model_input_usd_per_million_tokens=Decimal("0.15"),
            model_output_usd_per_million_tokens=None,
            model_pricing_version=None,
        )

    with pytest.raises(ValidationError):
        Settings(
            model_input_usd_per_million_tokens=Decimal("0.15"),
            model_output_usd_per_million_tokens=Decimal("0.60"),
            model_pricing_version=None,
        )


def test_live_cost_caps_remain_zero_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOYAGEMIND_MAX_COST_USD", "0")
    monkeypatch.setenv("VOYAGEMIND_MAX_BATCH_COST_USD", "0")
    config = Settings()

    assert config.max_cost_usd == Decimal("0")
    assert config.max_batch_cost_usd == Decimal("0")


def test_live_model_is_blocked_by_zero_budget_and_has_no_hidden_retries() -> None:
    disabled = Settings(
        model_provider="OPENAI_COMPATIBLE",
        api_base="https://api.example.test/v1",
        api_key="x",
        max_cost_usd=Decimal("0"),
        max_batch_cost_usd=Decimal("0"),
    )
    with pytest.raises(RuntimeError, match="per-run model cost cap is USD 0"):
        live_model(disabled)

    configured = Settings(
        model_provider="OPENAI_COMPATIBLE",
        model_name="offline-test-model",
        api_base="https://api.example.test/v1",
        api_key="x",
        max_cost_usd=Decimal("1"),
        max_batch_cost_usd=Decimal("2"),
        model_input_usd_per_million_tokens=Decimal("0.15"),
        model_output_usd_per_million_tokens=Decimal("0.60"),
        model_pricing_version="offline-rate-card-v1",
    )

    assert live_model(configured).max_retries == 0
    assert live_model(configured).include_response_headers is True


def test_bedrock_adapter_uses_converse_and_function_calling_without_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeBedrockConverse:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

        def with_structured_output(self, schema: object, **kwargs: object) -> str:
            captured["structured_schema"] = schema
            captured["structured_kwargs"] = kwargs
            return "configured-without-provider-call"

    monkeypatch.setattr(langchain_aws, "ChatBedrockConverse", FakeBedrockConverse)
    configured = Settings(
        model_mode="LIVE_MODEL",
        model_provider="AWS_BEDROCK",
        model_name="global.amazon.nova-2-lite-v1:0",
        aws_region="ap-southeast-2",
        max_cost_usd=Decimal("0.20"),
        max_batch_cost_usd=Decimal("3.97"),
        model_input_usd_per_million_tokens=Decimal("0.32"),
        model_output_usd_per_million_tokens=Decimal("2.63"),
        model_pricing_version="offline-test-rate-card-v1",
    )

    model = live_model(configured)
    model.with_structured_output(TripRequest, method="function_calling", include_raw=True)

    assert captured["model"] == "global.amazon.nova-2-lite-v1:0"
    assert captured["region_name"] == "ap-southeast-2"
    assert captured["max_retries"] == 0
    assert captured["max_tokens"] == configured.max_output_tokens
    assert captured["structured_kwargs"] == {"method": "function_calling", "include_raw": True}


def test_blank_api_key_is_not_treated_as_configured() -> None:
    assert Settings(api_key="").api_key is None


def test_database_password_file_is_resolved_into_url(tmp_path) -> None:
    password_file = tmp_path / "db-password"
    password_file.write_text("x\n", encoding="utf-8")
    config = Settings(
        database_url="postgresql+psycopg://voyagemind@localhost:5432/voyagemind",
        database_password_file=str(password_file),
    )

    assert make_url(config.database_connection_url).password == "x"


@pytest.mark.parametrize("metadata", [None, [], "not-a-mapping"])
def test_malformed_response_metadata_does_not_break_usage_extraction(metadata: object) -> None:
    assert _extract_token_usage(SimpleNamespace(response_metadata=metadata)) is None


def test_provider_request_id_extraction_keeps_only_the_correlation_id() -> None:
    response = SimpleNamespace(
        response_metadata={
            "headers": {
                "X-Request-ID": "req-safe-correlation-id",
                "authorization": "must-not-be-recorded",
            }
        }
    )

    assert _extract_provider_request_id(response) == "req-safe-correlation-id"
    assert (
        _extract_provider_request_id(
            SimpleNamespace(response_metadata={"headers": {"x-other-id": "not-a-request-id"}})
        )
        is None
    )
    assert (
        _extract_provider_request_id(
            SimpleNamespace(
                response_metadata={
                    "ResponseMetadata": {
                        "RequestId": "req-bedrock-safe-id",
                        "HTTPHeaders": {"authorization": "must-not-be-recorded"},
                    }
                }
            )
        )
        == "req-bedrock-safe-id"
    )


def test_provider_request_id_is_extracted_from_provider_errors() -> None:
    assert _extract_provider_request_id(SimpleNamespace(request_id="req-error-correlation-id")) == (
        "req-error-correlation-id"
    )
    assert (
        _extract_provider_request_id(
            SimpleNamespace(
                response={
                    "ResponseMetadata": {
                        "RequestId": "req-botocore-error-id",
                        "HTTPHeaders": {"authorization": "never-record-this"},
                    }
                }
            )
        )
        == "req-botocore-error-id"
    )


def test_provider_response_id_capture_keeps_only_the_completion_identifier() -> None:
    capture = provider._ProviderResponseIdCapture()
    capture.on_llm_end(
        LLMResult(
            generations=[[ChatGeneration(message=AIMessage(content="ok"))]],
            llm_output={"id": "chatcmpl-safe-response-id", "authorization": "never-record-this"},
        )
    )

    assert capture.response_id == "chatcmpl-safe-response-id"


def test_nova_schema_removes_unsupported_pydantic_metadata() -> None:
    schema = _nova_json_schema(
        {
            "title": "SearchArgs",
            "description": "not allowed at the root",
            "type": "object",
            "properties": {
                "limit": {
                    "title": "Limit",
                    "default": 5,
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                }
            },
            "required": ["limit"],
            "additionalProperties": False,
        }
    )

    assert schema == {
        "type": "object",
        "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 10}},
        "required": ["limit"],
    }


def test_nova_schema_rejects_unexpanded_references_before_provider_call() -> None:
    with pytest.raises(ValueError, match="inline referenced definitions"):
        _nova_json_schema(
            {
                "type": "object",
                "properties": {"item": {"$ref": "#/$defs/Item"}},
                "$defs": {"Item": {"type": "string"}},
            }
        )


def test_hidden_reasoning_is_removed_from_model_messages() -> None:
    original = AIMessage(
        content=[{"type": "text", "text": "<thinking>private deliberation</thinking>Safe answer."}],
        additional_kwargs={"reasoningContent": {"text": "private reasoning"}, "visible": "kept"},
    )

    sanitized = _strip_hidden_reasoning(original)

    assert sanitized.content == [{"type": "text", "text": "Safe answer."}]
    assert sanitized.additional_kwargs == {"visible": "kept"}
    assert "private" in str(original.content)


def test_provider_response_headers_are_removed_before_checkpointing() -> None:
    response = SimpleNamespace(
        response_metadata={
            "headers": {"x-request-id": "req-safe-correlation-id", "x-provider-debug": "private"},
            "ResponseMetadata": {
                "RequestId": "req-bedrock-correlation-id",
                "HTTPHeaders": {"authorization": "must-not-be-persisted"},
            },
            "finish_reason": "stop",
        }
    )

    _strip_provider_response_headers(response)

    assert response.response_metadata == {"finish_reason": "stop"}


def test_live_tool_response_contract_binds_tools_settles_usage_and_strips_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "search_places",
                "args": {"city": "Rotorua"},
                "id": "call-unit-test-1",
                "type": "tool_call",
            },
            {
                "name": "get_route_options",
                "args": {
                    "origin": "Auckland",
                    "destination": "Rotorua",
                    "transportation": "driving",
                },
                "id": "call-unit-test-2",
                "type": "tool_call",
            },
        ],
        usage_metadata={"input_tokens": 80, "output_tokens": 20, "total_tokens": 100},
        response_metadata={
            "headers": {
                "X-Request-ID": "req-unit-test-tool-call",
                "authorization": "unit-test-header-only",
            },
            "finish_reason": "tool_calls",
        },
    )

    class BoundFakeModel:
        bound_tools = None

        def bind_tools(self, tools):
            self.bound_tools = tools
            return self

        def invoke(self, messages):
            assert messages
            return response

    fake_model = BoundFakeModel()
    settlements: list[tuple[str, tuple[int, int] | None, str | None]] = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: fake_model)
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: "attempt-unit-test")
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda attempt_id, usage, *, provider_request_id=None, response_evidence_sha256=None: (
            settlements.append((attempt_id, usage, provider_request_id))
        ),
    )

    result = invoke_live_agent(
        [HumanMessage(content="Find the destination reference.")],
        _live_test_settings(),
        "run-unit-test",
    )

    assert [tool.name for tool in fake_model.bound_tools] == [tool.name for tool in AVAILABLE_TOOLS]
    assert [call["name"] for call in result.tool_calls] == ["search_places", "get_route_options"]
    assert settlements == [("attempt-unit-test", (80, 20), "req-unit-test-tool-call")]
    assert result.response_metadata == {
        "finish_reason": "tool_calls",
        "model_attempt_id": "attempt-unit-test",
        "provider_request_id": "req-unit-test-tool-call",
    }


def test_live_tool_call_sanitizes_output_before_returning_to_graph_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = AIMessage(
        content='{"session_token":"secret-output-value"}',
        tool_calls=[
            {
                "name": "search_places",
                "args": {"city": "Rotorua", "access_token": "secret-tool-value"},
                "id": "call-sanitize-output",
                "type": "tool_call",
            }
        ],
        usage_metadata={"input_tokens": 80, "output_tokens": 20, "total_tokens": 100},
    )

    class FakeModel:
        def bind_tools(self, _tools):
            return self

        def invoke(self, messages):
            assert messages
            return response

    settlements: list[dict] = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: FakeModel())
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: "attempt-sanitize-output")
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda _attempt_id, _usage, **kwargs: settlements.append(kwargs),
    )

    result = invoke_live_agent(
        [HumanMessage(content="Search for the Rotorua reference.")],
        _live_test_settings(),
        "run-sanitize-output",
    )

    assert "secret-output-value" not in result.content
    assert result.content == '{"session_token":"[REDACTED]"}'
    assert result.tool_calls[0]["args"]["access_token"] == "[REDACTED]"
    assert settlements[0]["response_evidence_sha256"] == "f" * 64


def test_bedrock_tool_call_uses_nova_compatible_schemas_and_drops_reasoning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = AIMessage(
        content="<thinking>private deliberation</thinking>",
        tool_calls=[
            {
                "name": "search_places",
                "args": {"city": "Rotorua"},
                "id": "call-bedrock-tool-schema",
                "type": "tool_call",
            }
        ],
        usage_metadata={"input_tokens": 80, "output_tokens": 20, "total_tokens": 100},
        response_metadata={"ResponseMetadata": {"RequestId": "req-bedrock-tool-schema"}},
        additional_kwargs={"reasoningContent": {"text": "private"}},
    )

    class FakeBedrockModel:
        bound_tools = None

        def bind_tools(self, tools):
            self.bound_tools = tools
            return self

        def invoke(self, messages):
            assert messages
            return response

    fake_model = FakeBedrockModel()
    settlements: list[tuple[str, tuple[int, int] | None, str | None]] = []
    bedrock_settings = Settings(
        model_mode="LIVE_MODEL",
        model_provider="AWS_BEDROCK",
        model_name="global.amazon.nova-2-lite-v1:0",
        aws_region="ap-southeast-2",
        max_cost_usd=Decimal("0.20"),
        max_batch_cost_usd=Decimal("3.97"),
        model_input_usd_per_million_tokens=Decimal("0.32"),
        model_output_usd_per_million_tokens=Decimal("2.63"),
        model_pricing_version="offline-test-bedrock-rate-card",
    )
    monkeypatch.setattr(provider, "live_model", lambda _settings: fake_model)
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: "attempt-bedrock-schema")
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda attempt_id, usage, *, provider_request_id=None, response_evidence_sha256=None: (
            settlements.append((attempt_id, usage, provider_request_id))
        ),
    )

    result = invoke_live_agent(
        [HumanMessage(content="Find the reference for Rotorua.")],
        bedrock_settings,
        "run-bedrock-schema",
    )

    assert fake_model.bound_tools is not None
    assert len(fake_model.bound_tools) == len(AVAILABLE_TOOLS)
    first_spec = fake_model.bound_tools[0]["function"]
    assert first_spec["name"] == AVAILABLE_TOOLS[0].name
    assert set(first_spec["parameters"]) == {"type", "properties", "required"}
    assert all(
        "title" not in str(tool["function"]["parameters"]) for tool in fake_model.bound_tools
    )
    assert result.content == ""
    assert result.additional_kwargs == {}
    assert result.response_metadata == {
        "model_attempt_id": "attempt-bedrock-schema",
        "provider_request_id": "req-bedrock-tool-schema",
    }
    assert settlements == [("attempt-bedrock-schema", (80, 20), "req-bedrock-tool-schema")]


def test_tool_free_live_finalization_does_not_bind_or_reserve_tool_schemas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = AIMessage(
        content="The tool budget is exhausted; the deterministic planner will assess the request."
    )

    class FakeModel:
        def bind_tools(self, _tools):
            raise AssertionError("tool-free finalization must not attach tool schemas")

        def invoke(self, messages):
            assert messages
            return response

    reserved: list[dict] = []
    settlements: list[tuple[str, tuple[int, int] | None]] = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: FakeModel())
    monkeypatch.setattr(
        provider,
        "reserve_model_call",
        lambda **kwargs: reserved.append(kwargs) or "attempt-tool-free-finalization",
    )
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda attempt_id, usage, **_kwargs: settlements.append((attempt_id, usage)),
    )

    result = invoke_live_agent(
        [HumanMessage(content="Use prior observations and finish safely.")],
        _live_test_settings(),
        "run-tool-free-finalization",
        allow_tools=False,
    )

    assert result.content == response.content
    assert reserved[0]["call_kind"] == "select_tools"
    assert settlements == [("attempt-tool-free-finalization", None)]


def test_live_tool_provider_failure_is_marked_unknown_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ProviderFailure(Exception):
        request_id = "req-unit-test-failed-call"

    class BoundFakeModel:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _messages):
            raise ProviderFailure("offline injected failure")

    unknown_calls: list[tuple[str, str, str | None]] = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: BoundFakeModel())
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: "attempt-unit-test")
    monkeypatch.setattr(
        provider,
        "mark_model_call_unknown",
        lambda attempt_id, failure_type, *, provider_request_id=None: unknown_calls.append(
            (attempt_id, failure_type, provider_request_id)
        ),
    )

    with pytest.raises(RuntimeError, match="cost reservation remains held as unknown"):
        invoke_live_agent(
            [HumanMessage(content="Select a reference tool.")],
            _live_test_settings(),
            "run-unit-test",
        )

    assert unknown_calls == [("attempt-unit-test", "ProviderFailure", "req-unit-test-failed-call")]


def test_provider_failure_records_only_sanitized_service_code_not_error_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ProviderFailure(Exception):
        response = {
            "Error": {
                "Code": "ValidationException",
                "Message": "secret request body and customer text",
            },
            "ResponseMetadata": {"RequestId": "req-safe-code-only"},
        }

    class BoundFakeModel:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _messages):
            raise ProviderFailure("secret request body and customer text")

    unknown_calls: list[tuple[str, str, str | None]] = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: BoundFakeModel())
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: "attempt-safe-code-only")
    monkeypatch.setattr(
        provider,
        "mark_model_call_unknown",
        lambda attempt_id, failure_type, *, provider_request_id=None: unknown_calls.append(
            (attempt_id, failure_type, provider_request_id)
        ),
    )

    with pytest.raises(RuntimeError, match="cost reservation remains held as unknown") as caught:
        invoke_live_agent(
            [HumanMessage(content="Select a reference tool.")],
            _live_test_settings(),
            "run-safe-code-only",
        )

    assert "secret request body" not in str(caught.value)
    assert unknown_calls == [
        ("attempt-safe-code-only", "ValidationException", "req-safe-code-only")
    ]


def test_deepseek_tool_call_records_provider_response_id_without_persisting_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = AIMessage(
        content="I will inspect the Rotorua reference.",
        tool_calls=[
            {
                "name": "search_places",
                "args": {"city": "Rotorua"},
                "id": "call-deepseek-reference",
                "type": "tool_call",
            }
        ],
        usage_metadata={"input_tokens": 80, "output_tokens": 20, "total_tokens": 100},
        response_metadata={"headers": {"authorization": "never-record-this"}},
    )

    class DeepSeekFakeModel:
        def bind_tools(self, _tools):
            return self

        def invoke(self, messages, *, config):
            assert messages
            callback = config["callbacks"][0]
            callback.on_llm_end(
                LLMResult(
                    generations=[[ChatGeneration(message=response)]],
                    llm_output={"id": "chatcmpl-deepseek-response"},
                )
            )
            return response

    deepseek_settings = Settings(
        model_mode="LIVE_MODEL",
        model_provider="DEEPSEEK_API",
        model_name="deepseek-flash",
        api_base="https://api.deepseek.com",
        deepseek_api_key="unit-test-only",
        max_cost_usd=Decimal("0.05"),
        max_batch_cost_usd=Decimal("0.25"),
        budget_batch_id="voyagemind-v2.0-deepseek-gate-a",
        model_input_usd_per_million_tokens=Decimal("0.30"),
        model_output_usd_per_million_tokens=Decimal("1.20"),
        model_pricing_version="offline-deepseek-rate-card-v1",
    )
    settlements: list[tuple[str, tuple[int, int] | None, str | None, str | None]] = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: DeepSeekFakeModel())
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: "attempt-deepseek-id")
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda attempt_id, usage, *, provider_request_id=None, provider_response_id=None, response_evidence_sha256=None: (
            settlements.append((attempt_id, usage, provider_request_id, provider_response_id))
        ),
    )

    result = invoke_live_agent(
        [HumanMessage(content="Find a place in Rotorua.")],
        deepseek_settings,
        "run-deepseek-id",
    )

    assert result.response_metadata["provider_response_id"] == "chatcmpl-deepseek-response"
    assert "headers" not in result.response_metadata
    assert settlements == [("attempt-deepseek-id", (80, 20), None, "chatcmpl-deepseek-response")]


def test_live_candidate_contract_parses_structured_output_and_settles_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = AIMessage(
        content='{"candidate_cities":["rotorua"],"assumptions":[]}',
        usage_metadata={"input_tokens": 140, "output_tokens": 24, "total_tokens": 164},
        response_metadata={"headers": {"x-request-id": "req-unit-test-structured"}},
    )

    class StructuredFakeModel:
        def invoke(self, messages):
            assert messages
            return {
                "raw": raw,
                "parsed": {"candidate_cities": ["rotorua"], "assumptions": ["reference only"]},
                "parsing_error": None,
            }

    class FakeModel:
        def with_structured_output(self, schema, *, method, include_raw):
            assert schema.__name__ == "CandidateProposal"
            assert method == "function_calling"
            assert include_raw is True
            return StructuredFakeModel()

    settlements: list[tuple[str, tuple[int, int] | None, str | None]] = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: FakeModel())
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: "attempt-structured")
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda attempt_id, usage, *, provider_request_id=None, response_evidence_sha256=None: (
            settlements.append((attempt_id, usage, provider_request_id))
        ),
    )

    proposal = propose_live_candidates(
        _live_test_settings(),
        TripRequest(
            goal="Plan a day in Rotorua.", destination="Rotorua", budget_total_minor=100_000
        ),
        [],
        "run-unit-test",
    )

    assert proposal.candidate_cities == ["rotorua"]
    assert proposal.assumptions == ["reference only"]
    assert settlements == [("attempt-structured", (140, 24), "req-unit-test-structured")]


def test_candidate_research_adapter_preserves_visible_raw_output_and_city_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = AIMessage(
        content='{"candidate_cities":["rotorua"],"assumptions":[]}',
        usage_metadata={"input_tokens": 140, "output_tokens": 24, "total_tokens": 164},
        response_metadata={"headers": {"x-request-id": "req-candidate-evidence"}},
    )

    class StructuredFakeModel:
        def invoke(self, messages):
            prompt = json.loads(messages[1].content)
            assert prompt["available_reference_city_ids"] == ["rotorua", "taupo"]
            assert prompt["planning_context"]["information_condition"] == "CLOSED_WORLD"
            return {
                "raw": raw,
                "parsed": {"candidate_cities": ["rotorua"], "assumptions": []},
                "parsing_error": None,
            }

    class FakeModel:
        def with_structured_output(self, _schema, *, method, include_raw):
            assert method == "function_calling"
            assert include_raw is True
            return StructuredFakeModel()

    monkeypatch.setattr(provider, "live_model", lambda _settings: FakeModel())
    monkeypatch.setattr(
        provider, "reserve_model_call", lambda **_kwargs: "attempt-candidate-evidence"
    )
    monkeypatch.setattr(provider, "settle_model_call", lambda *_args, **_kwargs: None)

    proposal, evidence = propose_live_candidates_with_evidence(
        _live_test_settings(),
        TripRequest(goal="Select a city in the registered finite candidate set."),
        [],
        "run-candidate-evidence",
        planning_context={"information_condition": "CLOSED_WORLD"},
        available_city_ids=["rotorua", "taupo"],
    )

    assert proposal.candidate_cities == ["rotorua"]
    assert evidence["provider_request_id"] == "req-candidate-evidence"
    assert evidence["input_tokens"] == 140
    assert evidence["output_tokens"] == 24
    assert evidence["raw_output"]["visible_content"] == raw.content


def test_direct_plan_adapter_meters_and_preserves_only_visible_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = AIMessage(
        content=(
            '{"status":"FEASIBLE","days":[],"unknown_constraints_preserved":'
            '["REAL_ROUTE_GEOMETRY","LIVE_PRICE","LIVE_AVAILABILITY"],'
            '"summary":"Plan proposal."}<thinking>private reasoning</thinking>'
        ),
        usage_metadata={"input_tokens": 200, "output_tokens": 50, "total_tokens": 250},
        response_metadata={"headers": {"x-request-id": "req-direct-plan"}},
    )

    class StructuredFakeModel:
        def invoke(self, messages, *, config):
            assert messages
            callback = config["callbacks"][0]
            callback.on_llm_end(
                LLMResult(
                    generations=[[ChatGeneration(message=raw)]],
                    llm_output={"id": "resp-direct-plan"},
                )
            )
            return {
                "raw": raw,
                "parsed": {
                    "status": "FEASIBLE",
                    "days": [],
                    "unknown_constraints_preserved": [
                        "REAL_ROUTE_GEOMETRY",
                        "LIVE_PRICE",
                        "LIVE_AVAILABILITY",
                    ],
                    "summary": "Plan proposal.",
                },
                "parsing_error": None,
            }

    class FakeModel:
        def with_structured_output(self, schema, *, method, include_raw):
            assert schema.__name__ == "DirectPlanProposal"
            assert method == "json_mode"
            assert include_raw is True
            return StructuredFakeModel()

    deepseek_settings = Settings(
        model_mode="LIVE_MODEL",
        model_provider="DEEPSEEK_API",
        model_name="deepseek-flash",
        api_base="https://api.deepseek.com",
        deepseek_api_key="unit-test-only",
        max_cost_usd=Decimal("0.05"),
        max_batch_cost_usd=Decimal("0.25"),
        budget_batch_id="voyagemind-test-direct-plan",
        model_input_usd_per_million_tokens=Decimal("0.30"),
        model_output_usd_per_million_tokens=Decimal("1.20"),
        model_pricing_version="offline-deepseek-test",
    )
    settlements = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: FakeModel())
    monkeypatch.setattr(provider, "reserve_model_call", lambda **_kwargs: "attempt-direct-plan")
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda attempt_id, usage, **kwargs: settlements.append((attempt_id, usage, kwargs)),
    )

    proposal, evidence = provider.propose_live_plan(
        deepseek_settings,
        TripRequest(goal="Plan with explicit unknown evidence labels."),
        {"information_condition": "OPEN_WORLD"},
        "run-direct-plan",
    )

    assert proposal.status == "FEASIBLE"
    assert evidence["provider_request_id"] == "req-direct-plan"
    assert evidence["provider_response_id"] == "resp-direct-plan"
    assert "private reasoning" not in evidence["raw_output"]["visible_content"]
    assert settlements == [
        (
            "attempt-direct-plan",
            (200, 50),
            {
                "provider_request_id": "req-direct-plan",
                "provider_response_id": "resp-direct-plan",
                "response_evidence_sha256": "f" * 64,
            },
        )
    ]


def test_direct_plan_adapter_preserves_sanitized_visible_output_on_schema_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = AIMessage(
        content='{"status":"FEASIBLE"}<thinking>private reasoning</thinking>',
        usage_metadata={"input_tokens": 200, "output_tokens": 50, "total_tokens": 250},
        response_metadata={"headers": {"x-request-id": "req-direct-plan-invalid"}},
    )

    class StructuredFakeModel:
        def invoke(self, _messages, *, config):
            callback = config["callbacks"][0]
            callback.on_llm_end(
                LLMResult(
                    generations=[[ChatGeneration(message=raw)]],
                    llm_output={"id": "resp-direct-plan-invalid"},
                )
            )
            return {"raw": raw, "parsed": None, "parsing_error": ValueError("invalid schema")}

    class FakeModel:
        def with_structured_output(self, _schema, *, method, include_raw):
            assert method == "json_mode"
            assert include_raw is True
            return StructuredFakeModel()

    deepseek_settings = Settings(
        model_mode="LIVE_MODEL",
        model_provider="DEEPSEEK_API",
        model_name="deepseek-flash",
        api_base="https://api.deepseek.com",
        deepseek_api_key="unit-test-only",
        max_cost_usd=Decimal("0.05"),
        max_batch_cost_usd=Decimal("0.25"),
        budget_batch_id="voyagemind-test-direct-plan-invalid",
        model_input_usd_per_million_tokens=Decimal("0.30"),
        model_output_usd_per_million_tokens=Decimal("1.20"),
        model_pricing_version="offline-deepseek-test",
    )
    settlements = []
    monkeypatch.setattr(provider, "live_model", lambda _settings: FakeModel())
    monkeypatch.setattr(
        provider, "reserve_model_call", lambda **_kwargs: "attempt-direct-plan-invalid"
    )
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda attempt_id, usage, **kwargs: settlements.append((attempt_id, usage, kwargs)),
    )

    with pytest.raises(provider.StructuredPlanOutputError) as error:
        provider.propose_live_plan(
            deepseek_settings,
            TripRequest(goal="Plan with explicit unknown evidence labels."),
            {"information_condition": "OPEN_WORLD"},
            "run-direct-plan-invalid",
        )

    assert error.value.error_type == "ValueError"
    assert error.value.evidence["provider_request_id"] == "req-direct-plan-invalid"
    assert error.value.evidence["provider_response_id"] == "resp-direct-plan-invalid"
    assert error.value.evidence["raw_output"]["visible_content"] == '{"status":"FEASIBLE"}'
    assert "private reasoning" not in str(error.value.evidence["raw_output"])
    assert settlements == [
        (
            "attempt-direct-plan-invalid",
            (200, 50),
            {
                "provider_request_id": "req-direct-plan-invalid",
                "provider_response_id": "resp-direct-plan-invalid",
                "response_evidence_sha256": "f" * 64,
            },
        )
    ]


def test_bedrock_candidate_proposal_uses_nova_schema_and_validates_tool_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "submit_candidate_proposal",
                "args": {"candidate_cities": ["rotorua"], "assumptions": ["reference only"]},
                "id": "call-bedrock-candidate",
                "type": "tool_call",
            }
        ],
        usage_metadata={"input_tokens": 140, "output_tokens": 24, "total_tokens": 164},
        response_metadata={"headers": {"x-request-id": "req-bedrock-candidate"}},
    )

    class FakeBedrockModel:
        bound_tools = None
        tool_choice = None

        def bind_tools(self, tools, *, tool_choice):
            self.bound_tools = tools
            self.tool_choice = tool_choice
            return self

        def invoke(self, messages):
            assert messages
            return response

    fake_model = FakeBedrockModel()
    settlements: list[tuple[str, tuple[int, int] | None, str | None]] = []
    bedrock_settings = Settings(
        model_mode="LIVE_MODEL",
        model_provider="AWS_BEDROCK",
        model_name="global.amazon.nova-2-lite-v1:0",
        aws_region="ap-southeast-2",
        max_cost_usd=Decimal("0.20"),
        max_batch_cost_usd=Decimal("3.97"),
        model_input_usd_per_million_tokens=Decimal("0.32"),
        model_output_usd_per_million_tokens=Decimal("2.63"),
        model_pricing_version="offline-test-bedrock-rate-card",
    )
    monkeypatch.setattr(provider, "live_model", lambda _settings: fake_model)
    monkeypatch.setattr(
        provider, "reserve_model_call", lambda **_kwargs: "attempt-bedrock-candidate"
    )
    monkeypatch.setattr(
        provider,
        "settle_model_call",
        lambda attempt_id, usage, *, provider_request_id=None, response_evidence_sha256=None: (
            settlements.append((attempt_id, usage, provider_request_id))
        ),
    )

    proposal = propose_live_candidates(
        bedrock_settings,
        TripRequest(
            goal="Plan a day in Rotorua.", destination="Rotorua", budget_total_minor=100_000
        ),
        [],
        "run-bedrock-candidate",
    )

    assert proposal.candidate_cities == ["rotorua"]
    assert proposal.assumptions == ["reference only"]
    assert fake_model.tool_choice == "any"
    assert fake_model.bound_tools[0]["function"]["name"] == "submit_candidate_proposal"
    assert set(fake_model.bound_tools[0]["function"]["parameters"]) <= {
        "type",
        "properties",
        "required",
    }
    assert settlements == [("attempt-bedrock-candidate", (140, 24), "req-bedrock-candidate")]
