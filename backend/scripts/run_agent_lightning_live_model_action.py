from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select  # noqa: E402

from app.agent.provider import propose_live_candidates_with_evidence  # noqa: E402
from app.config.settings import Settings  # noqa: E402
from app.domain.schemas import TripRequest  # noqa: E402
from app.persistence.db import SessionLocal  # noqa: E402
from app.persistence.models import AgentEvent, AgentRun, ModelCallAttempt, Trip, TripRevision  # noqa: E402


def _model_action(run_id: UUID, payload: dict[str, Any]) -> dict[str, Any]:
    configured = Settings()
    if configured.model_mode != "LIVE_MODEL" or configured.model_provider != "DEEPSEEK_API":
        raise RuntimeError("Registered live DeepSeek settings are not active.")
    if configured.budget_batch_id != "voyagemind-v2.0-agentlightning-live-rollout-v1":
        raise RuntimeError("Registered Agent Lightning live batch ID does not match.")
    request = TripRequest.model_validate(payload["request"])
    proposal, evidence = propose_live_candidates_with_evidence(
        configured,
        request,
        list(payload["observations"]),
        str(run_id),
        available_city_ids=list(payload["available_city_ids"]),
        call_kind="draft_candidate",
    )
    attempt_id = UUID(str(evidence["attempt_id"]))
    with SessionLocal() as session:
        attempt = session.scalar(select(ModelCallAttempt).where(ModelCallAttempt.id == attempt_id))
        run = session.scalar(select(AgentRun).where(AgentRun.id == run_id))
        if attempt is None or run is None:
            raise RuntimeError("Settled DeepSeek attempt or AgentRun is missing.")
        if attempt.status != "ESTIMATED" or attempt.estimated_cost_usd is None:
            raise RuntimeError("DeepSeek attempt did not settle with known usage.")
        if run.reserved_cost_usd != 0 or run.unknown_cost_usd != 0:
            raise RuntimeError("AgentRun still has reserved or unknown model usage.")
        safe_result = {
            "status": "SETTLED",
            "attempt_id": str(attempt.id),
            "provider_request_id": attempt.provider_request_id,
            "provider_response_id": attempt.provider_response_id,
            "input_tokens": attempt.input_tokens,
            "output_tokens": attempt.output_tokens,
            "estimated_cost_usd": str(attempt.estimated_cost_usd),
            "pricing_version": attempt.pricing_version,
            "response_evidence_sha256": attempt.response_evidence_sha256,
            "candidate_cities": list(proposal.candidate_cities),
            "candidate_count": len(proposal.candidate_cities),
        }
        session.add(
            AgentEvent(
                run_id=run.id,
                event_type="agent_lightning.live_model_action_settled",
                node="agent_lightning_live_probe",
                message="One DeepSeek candidate-generation action settled through the VoyageMind usage ledger.",
                data_json={
                    key: value
                    for key, value in safe_result.items()
                    if key not in {"candidate_cities"}
                },
            )
        )
        session.commit()
    return safe_result


def _finalize(run_id: UUID, payload: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as session:
        with session.begin():
            run = session.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
            trip = session.scalar(select(Trip).where(Trip.id == run.trip_id)) if run else None
            revision = (
                session.scalar(
                    select(TripRevision).where(
                        TripRevision.trip_id == run.trip_id,
                        TripRevision.revision_number == run.trip_revision,
                    )
                )
                if run
                else None
            )
            attempts = list(
                session.scalars(
                    select(ModelCallAttempt).where(ModelCallAttempt.run_id == run_id)
                ).all()
            )
            if run is None or trip is None or revision is None:
                raise RuntimeError("Prepared VoyageMind trip/run persistence is incomplete.")
            known_settlement = (
                len(attempts) == 1
                and attempts[0].batch_id == run.budget_batch_id
                and attempts[0].provider == "DEEPSEEK_API"
                and attempts[0].model_name == run.model_name
                and attempts[0].status == "ESTIMATED"
                and run.reserved_cost_usd == 0
                and run.unknown_cost_usd == 0
            )
            events = payload.get("events")
            if not isinstance(events, list):
                events = []
            event_types = [
                item.get("event_type")
                for item in events
                if isinstance(item, dict) and isinstance(item.get("event_type"), str)
            ]
            required_events = {
                "tool_call",
                "tool_result",
                "observation",
                "reward",
                "voyagemind_live_model_usage",
                "voyagemind_state_transition",
            }
            native_trace_verified = (
                required_events.issubset(set(event_types))
                and event_types.count("voyagemind_live_model_usage") == 1
                and event_types.count("reward") == 1
                and event_types.count("voyagemind_final_result") == 1
            )
            completed = (
                payload.get("rollout_state") == "succeeded"
                and known_settlement
                and native_trace_verified
                and payload.get("independent_reward_verified") is True
                and isinstance(payload.get("final_result"), dict)
                and isinstance(payload["final_result"].get("itinerary"), dict)
                and isinstance(payload.get("validation"), list)
                and bool(payload["validation"])
            )
            run.status = "completed" if completed else "failed"
            run.failure_reason = (
                None if completed else "AGENT_LIGHTNING_LIVE_ROLLOUT_DID_NOT_COMPLETE_CLEANLY"
            )
            run.finished_at = __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            )
            run.tool_call_count = sum(1 for event_type in event_types if event_type == "tool_call")
            final_result = payload.get("final_result")
            validation = payload.get("validation")
            run.validation_json = validation if isinstance(validation, list) else []
            run.final_result_json = (
                {
                    **final_result,
                    "study_id": payload.get("study_id"),
                    "rollout_id": payload.get("rollout_id"),
                    "native_trace_verified": native_trace_verified,
                    "independent_reward_verified": payload.get("independent_reward_verified")
                    is True,
                    "events": events,
                }
                if isinstance(final_result, dict)
                else {
                    "study_id": payload.get("study_id"),
                    "rollout_id": payload.get("rollout_id"),
                    "native_trace_verified": native_trace_verified,
                    "independent_reward_verified": payload.get("independent_reward_verified")
                    is True,
                    "events": events,
                }
                if events
                else None
            )
            if (
                completed
                and isinstance(final_result, dict)
                and isinstance(final_result.get("itinerary"), dict)
            ):
                trip.itinerary_json = final_result["itinerary"]
                trip.status = "planned"
                revision.itinerary_json = final_result["itinerary"]
            for index, event in enumerate(events):
                if not isinstance(event, dict):
                    continue
                event_type = event.get("event_type")
                if not isinstance(event_type, str) or not event_type:
                    continue
                data = event.get("data")
                session.add(
                    AgentEvent(
                        run_id=run.id,
                        event_type=f"agent_lightning.{event_type}"[:80],
                        node="agent_lightning_live_probe",
                        message="Sanitized event captured by the native Agent Lightning rollout.",
                        data_json={
                            "event_index": index,
                            "data": data if isinstance(data, dict) else {},
                        },
                    )
                )
            session.add(
                AgentEvent(
                    run_id=run.id,
                    event_type="agent_lightning.live_rollout_finalized"
                    if completed
                    else "agent_lightning.live_rollout_failed",
                    node="agent_lightning_live_probe",
                    message=(
                        "Native Agent Lightning local rollout completed with settled model usage."
                        if completed
                        else "Agent Lightning live rollout stopped; provider cost state was preserved."
                    ),
                    data_json={
                        "rollout_state": payload.get("rollout_state"),
                        "attempt_count": len(attempts),
                        "known_settlement": known_settlement,
                        "native_trace_verified": native_trace_verified,
                        "independent_reward_verified": payload.get("independent_reward_verified")
                        is True,
                        "unknown_cost_usd": str(run.unknown_cost_usd),
                        "reserved_cost_usd": str(run.reserved_cost_usd),
                    },
                )
            )
            return {
                "run_id": str(run.id),
                "status": run.status,
                "estimated_cost_usd": str(run.estimated_cost_usd or 0),
                "reserved_cost_usd": str(run.reserved_cost_usd),
                "unknown_cost_usd": str(run.unknown_cost_usd),
                "attempt_count": len(attempts),
            }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Meter one AGL DeepSeek action or finalize its run."
    )
    parser.add_argument("--mode", choices=("model", "finalize"), required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    try:
        payload = json.load(sys.stdin)
        run_id = UUID(args.run_id)
        result = (
            _model_action(run_id, payload) if args.mode == "model" else _finalize(run_id, payload)
        )
        print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
    except Exception as exc:
        # Do not echo exception text, which could contain provider headers or response data.
        print(
            json.dumps({"status": "ERROR", "error_type": type(exc).__name__}, separators=(",", ":"))
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
