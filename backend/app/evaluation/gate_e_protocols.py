from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Mapping

from app.agent.multi_agent import MULTI_AGENT_PATTERNS

REPO_ROOT = Path(__file__).resolve().parents[3]
PROTOCOL_DIR = Path(__file__).resolve().parent / "datasets"
REGISTRY_PATH = PROTOCOL_DIR / "gate-e-protocol-registry.json"
STRICT_BATCH_CAP_USD = Decimal("0.109909")
PER_RUN_CAP_USD = Decimal("0.015000")
GATE_E_PHASE_CAP_USD = Decimal("0.120000")
MAX_CUMULATIVE_CAP_USD = Decimal("1.000000")
MAX_OUTPUT_TOKENS = 500
MAX_MODEL_CALLS = 60


class GateEProtocolError(ValueError):
    """A registered Gate E protocol failed its offline safety checks."""


@dataclass(frozen=True)
class RegisteredGateEProtocol:
    protocol_id: str
    protocol: dict[str, Any]
    dataset: dict[str, Any]
    protocol_sha256: str
    dataset_sha256: str


def _normalized_sha256(raw: bytes) -> str:
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _safe_protocol_path(raw_path: str) -> Path:
    path = (PROTOCOL_DIR / raw_path).resolve()
    if PROTOCOL_DIR.resolve() not in path.parents or path.suffix != ".json":
        raise GateEProtocolError("Registered protocol path escapes the Gate E dataset directory.")
    return path


def load_registered_protocol(protocol_id: str) -> RegisteredGateEProtocol:
    """Load only a protocol whose committed registry pins both protocol and data digests."""
    try:
        registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GateEProtocolError("Gate E protocol registry is unreadable.") from exc
    entry = registry.get("protocols", {}).get(protocol_id)
    if not isinstance(entry, Mapping):
        raise GateEProtocolError("Protocol is not registered for Gate E execution.")

    protocol_path = _safe_protocol_path(str(entry.get("path", "")))
    try:
        raw = protocol_path.read_bytes()
        protocol = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise GateEProtocolError("Registered Gate E protocol is unreadable.") from exc
    protocol_digest = _normalized_sha256(raw)
    if protocol_digest != entry.get("protocol_sha256"):
        raise GateEProtocolError("Registered Gate E protocol digest does not match the registry.")
    if protocol.get("protocol_id") != protocol_id:
        raise GateEProtocolError("Protocol ID differs from its registered ID.")
    if int(protocol.get("protocol_version", -1)) != int(entry.get("protocol_version", -2)):
        raise GateEProtocolError("Protocol version differs from its registry entry.")
    if protocol.get("status") != "REGISTERED_NOT_EXECUTED":
        raise GateEProtocolError("Protocol is not in its one-time registered execution state.")

    dataset = protocol.get("dataset")
    if not isinstance(dataset, dict):
        raise GateEProtocolError("Protocol has no embedded immutable dataset.")
    dataset_digest = _canonical_sha256(dataset)
    if dataset_digest != entry.get("dataset_sha256") or dataset_digest != protocol.get(
        "dataset_sha256"
    ):
        raise GateEProtocolError("Gate E dataset digest does not match the registered protocol.")

    prior_protocol_scenario_ids: set[str] = set()
    for prior_id, prior_entry in registry.get("protocols", {}).items():
        if prior_id == protocol_id or int(prior_entry.get("protocol_version", 0)) >= int(
            protocol["protocol_version"]
        ):
            continue
        prior_path = _safe_protocol_path(str(prior_entry.get("path", "")))
        try:
            prior_raw = prior_path.read_bytes()
            prior_protocol = json.loads(prior_raw)
        except (OSError, json.JSONDecodeError) as exc:
            raise GateEProtocolError("A prior registered Gate E protocol is unreadable.") from exc
        if _normalized_sha256(prior_raw) != prior_entry.get("protocol_sha256"):
            raise GateEProtocolError(
                "A prior Gate E protocol no longer matches its registered digest."
            )
        prior_dataset = prior_protocol.get("dataset", {})
        if _canonical_sha256(prior_dataset) != prior_entry.get("dataset_sha256"):
            raise GateEProtocolError(
                "A prior Gate E dataset no longer matches its registered digest."
            )
        for key in ("multiagent_scenarios", "memory_scenarios"):
            prior_protocol_scenario_ids.update(
                str(row.get("id")) for row in prior_dataset.get(key, []) if isinstance(row, Mapping)
            )
    if not prior_protocol_scenario_ids.issubset(set(protocol.get("history_exclusions", []))):
        raise GateEProtocolError(
            "Protocol does not explicitly exclude every earlier registered Gate E scenario."
        )
    dependencies = protocol.get("depends_on", [])
    if not isinstance(dependencies, list) or any(
        dependency not in registry.get("protocols", {}) for dependency in dependencies
    ):
        raise GateEProtocolError(
            "Gate E protocol dependency is absent from the committed registry."
        )
    if any(
        int(registry["protocols"][dependency].get("protocol_version", 0))
        >= int(protocol["protocol_version"])
        for dependency in dependencies
    ):
        raise GateEProtocolError(
            "Gate E protocol dependencies must refer to an earlier registered version."
        )
    if int(protocol["protocol_version"]) >= 7 and not isinstance(
        protocol.get("development_qualification"), Mapping
    ):
        raise GateEProtocolError(
            "Gate E validation protocols must preregister their development qualification evidence."
        )

    _validate_protocol(protocol, registry)
    return RegisteredGateEProtocol(protocol_id, protocol, dataset, protocol_digest, dataset_digest)


def _validate_protocol(protocol: Mapping[str, Any], registry: Mapping[str, Any]) -> None:
    required = {
        "study_id",
        "batch_id",
        "dataset_version",
        "batch_cap_usd",
        "per_run_cap_usd",
        "phase_cap_usd",
        "maximum_cumulative_authorized_estimate_usd",
        "maximum_model_calls",
        "output_token_limit",
        "model_protocol",
        "dataset",
        "history_exclusions",
        "depends_on",
        "arms",
        "memory_runtime",
        "measurement",
        "execution_output",
    }
    missing = required - set(protocol)
    if missing:
        raise GateEProtocolError(f"Protocol omitted required fields: {', '.join(sorted(missing))}.")
    if protocol.get("provider") != "DEEPSEEK_API" or protocol.get("model") != "deepseek-flash":
        raise GateEProtocolError("Gate E protocols permit only the registered DeepSeek API model.")
    if protocol.get("endpoint") != "https://api.deepseek.com":
        raise GateEProtocolError("Gate E protocol must use the official DeepSeek API endpoint.")

    try:
        batch_cap = Decimal(str(protocol["batch_cap_usd"]))
        run_cap = Decimal(str(protocol["per_run_cap_usd"]))
        phase_cap = Decimal(str(protocol["phase_cap_usd"]))
        cumulative_cap = Decimal(str(protocol["maximum_cumulative_authorized_estimate_usd"]))
        max_calls = int(protocol["maximum_model_calls"])
        output_tokens = int(protocol["output_token_limit"])
    except (ArithmeticError, TypeError, ValueError) as exc:
        raise GateEProtocolError("Gate E protocol budget and call limits must be numeric.") from exc
    if not batch_cap.is_finite() or batch_cap <= 0 or batch_cap > STRICT_BATCH_CAP_USD:
        raise GateEProtocolError(
            "Gate E batch cap exceeds the existing strict batch authorization."
        )
    if run_cap != PER_RUN_CAP_USD:
        raise GateEProtocolError("Per-run cap differs from the existing Gate E authorization.")
    if phase_cap != GATE_E_PHASE_CAP_USD:
        raise GateEProtocolError("Gate E phase cap cannot be raised by a new protocol.")
    if cumulative_cap != MAX_CUMULATIVE_CAP_USD:
        raise GateEProtocolError("Cumulative provider authorization cannot be reset or raised.")
    if not 1 <= max_calls <= MAX_MODEL_CALLS or not 1 <= output_tokens <= MAX_OUTPUT_TOKENS:
        raise GateEProtocolError("Gate E protocol exceeds the existing call or output limit.")

    model_protocol = protocol["model_protocol"]
    if not isinstance(model_protocol, Mapping):
        raise GateEProtocolError("Gate E model protocol must be an object.")
    if model_protocol.get("batch_id") != protocol["batch_id"]:
        raise GateEProtocolError("Study and budget Batch IDs do not match the protocol.")
    if Decimal(str(model_protocol.get("batch_cap_usd"))) != batch_cap:
        raise GateEProtocolError("Model and registered batch caps do not match.")
    if Decimal(str(model_protocol.get("per_run_cap_usd"))) != run_cap:
        raise GateEProtocolError("Model and registered per-run caps do not match.")
    if model_protocol.get("provider_retries") != 0:
        raise GateEProtocolError("Live research protocols may not retry provider requests.")
    if (
        model_protocol.get("provider") != "DEEPSEEK_API"
        or model_protocol.get("model") != "deepseek-flash"
    ):
        raise GateEProtocolError(
            "Model protocol provider or model differs from the registered provider."
        )
    if model_protocol.get("endpoint") != "https://api.deepseek.com":
        raise GateEProtocolError("Model protocol endpoint must be the official DeepSeek API.")
    if Decimal(str(model_protocol.get("input_usd_per_million_tokens"))) != Decimal("0.30"):
        raise GateEProtocolError("Input price differs from the conservative registered price card.")
    if Decimal(str(model_protocol.get("output_usd_per_million_tokens"))) != Decimal("1.20"):
        raise GateEProtocolError(
            "Output price differs from the conservative registered price card."
        )
    if Decimal(str(model_protocol.get("gate_e_phase_cap_usd"))) != phase_cap:
        raise GateEProtocolError("Model protocol cannot raise the Gate E phase cap.")
    if (
        Decimal(str(model_protocol.get("maximum_cumulative_authorized_estimate_usd")))
        != cumulative_cap
    ):
        raise GateEProtocolError(
            "Model protocol cannot reset or raise the cumulative campaign cap."
        )

    memory_runtime = protocol["memory_runtime"]
    if not isinstance(memory_runtime, Mapping):
        raise GateEProtocolError("Memory runtime provenance must be an object.")
    fixture = memory_runtime.get("context_fixture")
    model = memory_runtime.get("embedding_model")
    if not isinstance(fixture, Mapping) or not isinstance(model, Mapping):
        raise GateEProtocolError("Memory fixture and embedding provenance must be registered.")
    if fixture.get("path") != "backend/app/memory/datasets/memory-context-v1.json":
        raise GateEProtocolError(
            "Memory context fixture path differs from the existing local fixture."
        )
    if fixture.get("sha256") != "36c8057957d7cc8094278ebfbfc8c4df93faf99d5b223014531542bcfe567a66":
        raise GateEProtocolError(
            "Memory context fixture digest differs from the already verified local fixture."
        )
    if (
        model.get("id") != "sentence-transformers/all-MiniLM-L6-v2"
        or model.get("dimensions") != 384
    ):
        raise GateEProtocolError(
            "Memory embedding model identity or dimensions differ from the pinned local model."
        )
    if model.get("revision") != "d13954661f83248295ba75c1ed411eef3b7b936e":
        raise GateEProtocolError(
            "Memory embedding model revision differs from the pinned local model."
        )
    if (
        model.get("onnx_sha256")
        != "bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5"
    ):
        raise GateEProtocolError(
            "Memory embedding model hash differs from the verified local model."
        )
    if model.get("local_files_only") is not True:
        raise GateEProtocolError(
            "Gate E memory embeddings must use the existing local model files only."
        )
    if not isinstance(protocol["measurement"], list) or not protocol["measurement"]:
        raise GateEProtocolError("Protocol measurement list must be preregistered.")
    if int(protocol["protocol_version"]) >= 7:
        qualification = protocol["development_qualification"]
        if not isinstance(qualification, Mapping):
            raise GateEProtocolError("Development qualification must be an object.")
        for key in ("artifact_path", "source_result_path"):
            value = str(qualification.get(key, ""))
            if not value.startswith("research/results/") or ".." in Path(value).parts:
                raise GateEProtocolError(
                    "Development qualification evidence must remain under research/results."
                )
        tests = qualification.get("required_test_ids")
        implementation_paths = qualification.get("implementation_paths")
        if (
            not isinstance(tests, list)
            or not tests
            or len(tests) != len(set(tests))
            or not isinstance(implementation_paths, list)
            or not implementation_paths
            or any(not str(path).startswith("backend/") for path in implementation_paths)
        ):
            raise GateEProtocolError(
                "Development qualification must pin distinct test IDs and backend source paths."
            )

    dataset = protocol["dataset"]
    scenarios = (
        list(dataset.get("multiagent_scenarios", [])) + list(dataset.get("memory_scenarios", []))
        if isinstance(dataset, Mapping)
        else None
    )
    if not isinstance(scenarios, list) or not scenarios:
        raise GateEProtocolError("Gate E dataset must contain at least one new scenario.")
    scenario_ids = [str(row.get("id", "")) for row in scenarios if isinstance(row, Mapping)]
    if len(scenario_ids) != len(scenarios) or any(not item for item in scenario_ids):
        raise GateEProtocolError("Every Gate E scenario needs an ID.")
    if len(scenario_ids) != len(set(scenario_ids)):
        raise GateEProtocolError("Gate E dataset contains duplicate scenario IDs.")
    exposed = set(registry.get("historically_exposed_scenario_ids", []))
    reused = exposed.intersection(scenario_ids)
    if reused:
        raise GateEProtocolError("Gate E dataset reuses a previously exposed scenario ID.")
    declared_exclusions = set(protocol.get("history_exclusions", []))
    if not exposed.issubset(declared_exclusions):
        raise GateEProtocolError(
            "Protocol does not explicitly exclude all registered historical scenarios."
        )

    arms = protocol["arms"]
    if not isinstance(arms, Mapping):
        raise GateEProtocolError("Protocol arms must be an object.")
    allowed_patterns = {"DIRECT_LLM_BASELINE", *MULTI_AGENT_PATTERNS}
    patterns = arms.get("multiagent_patterns", [])
    memory_strategies = arms.get("memory_strategies", [])
    context_strategies = arms.get("context_strategies", [])
    if (
        not isinstance(patterns, list)
        or not set(patterns).issubset(allowed_patterns)
        or not patterns
    ):
        raise GateEProtocolError("Protocol contains unregistered multi-agent strategies.")
    if not isinstance(memory_strategies, list) or not set(memory_strategies).issubset(
        {"NO_MEMORY", "STRUCTURED_MEMORY", "LEXICAL_MEMORY", "EMBEDDING_MEMORY", "HYBRID_MEMORY"}
    ):
        raise GateEProtocolError("Protocol contains an unregistered memory strategy.")
    if not isinstance(context_strategies, list) or not set(context_strategies).issubset(
        {"FULL_HISTORY", "SLIDING_WINDOW", "RELEVANT_MEMORY_RETRIEVAL", "STRUCTURED_COMPRESSION"}
    ):
        raise GateEProtocolError("Protocol contains an unregistered context strategy.")
    output = str(protocol["execution_output"])
    if not output.startswith("research/results/") or ".." in Path(output).parts:
        raise GateEProtocolError(
            "Execution output must remain in the versioned research results tree."
        )


def evaluate_gate_e_preflight(
    protocol: Mapping[str, Any],
    *,
    cumulative_estimate_usd: Decimal,
    cumulative_reserved_usd: Decimal,
    cumulative_unknown_usd: Decimal,
    phase_held_usd: Decimal,
    available_balance_usd_equivalent: Decimal,
    batch_already_exists: bool,
    output_already_exists: bool,
) -> dict[str, Any]:
    """Apply existing cumulative, phase, batch, duplicate, and balance gates without mutation."""
    batch_cap = Decimal(str(protocol["batch_cap_usd"]))
    phase_cap = Decimal(str(protocol["phase_cap_usd"]))
    cumulative_cap = Decimal(str(protocol["maximum_cumulative_authorized_estimate_usd"]))
    blockers: list[str] = []
    if cumulative_reserved_usd != 0 or cumulative_unknown_usd != 0:
        blockers.append("CUMULATIVE_RESERVED_OR_UNKNOWN_COST")
    if cumulative_estimate_usd + batch_cap > cumulative_cap:
        blockers.append("CUMULATIVE_AUTHORIZATION_EXCEEDED")
    if phase_held_usd < 0 or phase_held_usd + batch_cap > phase_cap:
        blockers.append("GATE_E_PHASE_REMAINING_CAP_EXCEEDED")
    if available_balance_usd_equivalent < batch_cap * 2:
        blockers.append("TWO_TIMES_BATCH_BALANCE_CUSHION_NOT_MET")
    if batch_already_exists:
        blockers.append("FORMAL_BATCH_ALREADY_EXISTS")
    if output_already_exists:
        blockers.append("VERSIONED_OUTPUT_ALREADY_EXISTS")
    return {
        "passed": not blockers,
        "blockers": blockers,
        "batch_cap_usd": str(batch_cap),
        "cumulative_maximum_if_full_batch_usd": str(cumulative_estimate_usd + batch_cap),
        "phase_held_before_batch_usd": str(phase_held_usd),
        "phase_remaining_before_batch_usd": str(max(Decimal("0"), phase_cap - phase_held_usd)),
        "required_balance_cushion_usd": str(batch_cap * 2),
        "balance_cushion_satisfied": available_balance_usd_equivalent >= batch_cap * 2,
    }
