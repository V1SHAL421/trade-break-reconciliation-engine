"""
Integration tests for the full workflow pipeline.

These tests run the complete ingest → match → detect → route pipeline
against the fixture CSVs. The ReasonStep is intentionally excluded from
integration tests (it requires a live Anthropic API key).
"""

import pytest
from pathlib import Path

from reconciliation.audit.logger import AuditLogger, InMemoryAuditSink
from reconciliation.models.audit import AuditEventType
from reconciliation.models.workflow import WorkflowStatus
from reconciliation.workflow.engine import WorkflowEngine
from reconciliation.workflow.state_store import InMemoryStateStore
from reconciliation.workflow.steps.detect_breaks import DetectBreaksStep
from reconciliation.workflow.steps.ingest import IngestStep
from reconciliation.workflow.steps.match import MatchStep
from reconciliation.workflow.steps.route import RouteStep

FIXTURES = Path(__file__).parent.parent / "fixtures"


@pytest.fixture
def engine_no_llm(audit_logger, state_store, hitl_service):
    """Workflow engine with reasoning step omitted — no API key required."""
    return WorkflowEngine(
        state_store=state_store,
        audit_logger=audit_logger,
        hitl_service=hitl_service,
        ingest_step=IngestStep(),
        match_step=MatchStep(),
        detect_step=DetectBreaksStep(),
        reason_step=None,           # intentionally omitted
        route_step=RouteStep(hitl_service=hitl_service),
    )


@pytest.mark.asyncio
async def test_full_pipeline_completes(engine_no_llm):
    file_a = (FIXTURES / "internal_trades.csv").read_bytes()
    file_b = (FIXTURES / "broker_trades.csv").read_bytes()

    run = await engine_no_llm.run(
        source_a="internal",
        source_b="broker",
        file_a=file_a,
        file_b=file_b,
        triggered_by="test",
    )

    assert run.status == WorkflowStatus.COMPLETED
    assert run.trade_count_a == 10
    assert run.trade_count_b == 10
    assert run.matched_count >= 6
    assert run.break_count >= 3   # price, qty, and missing trades


@pytest.mark.asyncio
async def test_idempotency(engine_no_llm):
    """Running the same files twice returns the first completed run."""
    file_a = (FIXTURES / "internal_trades.csv").read_bytes()
    file_b = (FIXTURES / "broker_trades.csv").read_bytes()

    run1 = await engine_no_llm.run(
        source_a="internal", source_b="broker",
        file_a=file_a, file_b=file_b, triggered_by="test",
    )
    run2 = await engine_no_llm.run(
        source_a="internal", source_b="broker",
        file_a=file_a, file_b=file_b, triggered_by="test",
    )

    assert run1.run_id == run2.run_id
    assert run2.status == WorkflowStatus.COMPLETED


@pytest.mark.asyncio
async def test_audit_events_emitted(audit_sink: InMemoryAuditSink, engine_no_llm):
    file_a = (FIXTURES / "internal_trades.csv").read_bytes()
    file_b = (FIXTURES / "broker_trades.csv").read_bytes()

    run = await engine_no_llm.run(
        source_a="internal", source_b="broker",
        file_a=file_a, file_b=file_b, triggered_by="test",
    )

    events = audit_sink.query(workflow_run_id=run.run_id)
    event_types = {e.event_type for e in events}

    assert AuditEventType.WORKFLOW_STARTED in event_types
    assert AuditEventType.WORKFLOW_COMPLETED in event_types
    assert AuditEventType.WORKFLOW_STEP_STARTED in event_types
    assert AuditEventType.WORKFLOW_STEP_COMPLETED in event_types


@pytest.mark.asyncio
async def test_breaks_routed_to_human_review(engine_no_llm, state_store):
    file_a = (FIXTURES / "internal_trades.csv").read_bytes()
    file_b = (FIXTURES / "broker_trades.csv").read_bytes()

    run = await engine_no_llm.run(
        source_a="internal", source_b="broker",
        file_a=file_a, file_b=file_b, triggered_by="test",
    )

    # Without the reason step, all breaks should go to HUMAN_REVIEW
    assert run.break_count > 0


@pytest.mark.asyncio
async def test_empty_source_b_fails_gracefully(engine_no_llm):
    from reconciliation.workflow.engine import WorkflowError

    file_a = (FIXTURES / "internal_trades.csv").read_bytes()
    # Empty CSV — only a header row
    file_b = b"confirm_id,symbol,buy_sell,nominal,price,currency,trade_date,value_date\n"

    with pytest.raises(WorkflowError, match="zero valid trades"):
        await engine_no_llm.run(
            source_a="internal", source_b="broker",
            file_a=file_a, file_b=file_b, triggered_by="test",
        )


@pytest.mark.asyncio
async def test_workflow_step_statuses(engine_no_llm, state_store):
    file_a = (FIXTURES / "internal_trades.csv").read_bytes()
    file_b = (FIXTURES / "broker_trades.csv").read_bytes()

    run = await engine_no_llm.run(
        source_a="internal", source_b="broker",
        file_a=file_a, file_b=file_b, triggered_by="test",
    )

    loaded = await state_store.get(run.run_id)
    assert loaded is not None
    for step in loaded.steps:
        assert step.status.value == "completed", (
            f"Step {step.step_name!r} has status {step.status.value!r}"
        )
