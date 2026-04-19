#!/usr/bin/env python3
"""
End-to-end demo: ingest → match → detect → reason → route

Usage (without LLM):
    python scripts/run_reconciliation.py

Usage (with LLM reasoning):
    ANTHROPIC_API_KEY=sk-ant-... python scripts/run_reconciliation.py --llm

The script prints a structured log of every stage so you can see the
full pipeline operating end-to-end.
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

# Allow running from repo root without installing the package
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from reconciliation.audit.logger import AuditLogger, CompositAuditSink, InMemoryAuditSink, LoggingAuditSink
from reconciliation.workflow.engine import WorkflowEngine
from reconciliation.workflow.state_store import InMemoryStateStore
from reconciliation.workflow.steps.detect_breaks import DetectBreaksStep
from reconciliation.workflow.steps.ingest import IngestStep
from reconciliation.workflow.steps.match import MatchStep
from reconciliation.workflow.steps.route import RouteStep

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("demo")

FIXTURES = Path(__file__).parent.parent / "tests" / "fixtures"


async def run(use_llm: bool) -> None:
    print("\n" + "=" * 70)
    print("  TRADE BREAK RECONCILIATION ENGINE — END-TO-END DEMO")
    print("=" * 70 + "\n")

    # ── Sinks ──────────────────────────────────────────────────────────────
    memory_sink = InMemoryAuditSink()
    audit_logger = AuditLogger(CompositAuditSink(memory_sink, LoggingAuditSink()))
    state_store = InMemoryStateStore()

    # ── Build engine ────────────────────────────────────────────────────────
    reason_step = None
    if use_llm:
        try:
            from reconciliation.reasoning.agent import ReasoningAgent
            from reconciliation.workflow.steps.reason import ReasonStep
            reason_step = ReasonStep(ReasoningAgent(audit_logger))
            print("[LLM] ReasoningAgent initialised (claude-opus-4-6)")
        except Exception as exc:
            print(f"[LLM] WARNING: Could not initialise ReasoningAgent: {exc}")
            print("[LLM] Continuing without LLM reasoning — all breaks → HUMAN_REVIEW\n")

    engine = WorkflowEngine(
        state_store=state_store,
        audit_logger=audit_logger,
        ingest_step=IngestStep(),
        match_step=MatchStep(),
        detect_step=DetectBreaksStep(),
        reason_step=reason_step,
        route_step=RouteStep(),
    )

    # ── Load fixtures ────────────────────────────────────────────────────────
    file_a = (FIXTURES / "internal_trades.csv").read_bytes()
    file_b = (FIXTURES / "broker_trades.csv").read_bytes()

    print(f"SOURCE A: internal ({len(file_a):,} bytes) — {FIXTURES / 'internal_trades.csv'}")
    print(f"SOURCE B: broker   ({len(file_b):,} bytes) — {FIXTURES / 'broker_trades.csv'}")
    print()

    # ── Execute ──────────────────────────────────────────────────────────────
    print("Running pipeline...")
    run_result = await engine.run(
        source_a="internal",
        source_b="broker",
        file_a=file_a,
        file_b=file_b,
        triggered_by="demo-script",
    )

    # ── Summary ──────────────────────────────────────────────────────────────
    print("\n" + "─" * 70)
    print("WORKFLOW SUMMARY")
    print("─" * 70)
    print(f"  Run ID:           {run_result.run_id}")
    print(f"  Status:           {run_result.status}")
    print(f"  Trades (A):       {run_result.trade_count_a}")
    print(f"  Trades (B):       {run_result.trade_count_b}")
    print(f"  Matched:          {run_result.matched_count}")
    print(f"  Breaks detected:  {run_result.break_count}")
    print(f"  Duration:         {(run_result.completed_at - run_result.created_at).total_seconds():.2f}s")
    print()

    # ── Step trace ──────────────────────────────────────────────────────────
    print("STEP TRACE")
    print("─" * 70)
    for step in run_result.steps:
        duration = ""
        if step.started_at and step.completed_at:
            ms = int((step.completed_at - step.started_at).total_seconds() * 1000)
            duration = f"  ({ms}ms)"
        print(f"  {step.step_name:<20} {step.status.value:<12} attempt={step.attempt_count}{duration}")
    print()

    # ── Audit events ─────────────────────────────────────────────────────────
    events = memory_sink.query(workflow_run_id=run_result.run_id)
    print(f"AUDIT EVENTS ({len(events)} total)")
    print("─" * 70)
    for evt in events:
        ts = evt.timestamp.strftime("%H:%M:%S.%f")[:-3]
        actor = f"  [{evt.actor}]" if evt.actor else ""
        model = f"  model={evt.model_version}" if evt.model_version else ""
        ms = f"  {evt.duration_ms}ms" if evt.duration_ms else ""
        print(f"  {ts}  {evt.event_type:<40}{actor}{model}{ms}")

    print()
    print("─" * 70)
    print("SAMPLE BREAK DETAILS (from in-memory context)")
    print("─" * 70)

    # We need to reach inside the engine's last workflow context.
    # For the demo, re-run the break detector directly against ingested data.
    from reconciliation.ingestion.csv_ingestor import CsvIngestor
    from reconciliation.matching.engine import MatchingEngine
    from reconciliation.matching.rules import EQUITY_CONFIG
    from reconciliation.break_detection.detector import BreakDetector
    from reconciliation.models.trade import TradeSource

    ingestor = CsvIngestor()
    rep_a = ingestor.ingest(TradeSource.INTERNAL, file_a, "demo")
    rep_b = ingestor.ingest(TradeSource.BROKER, file_b, "demo")
    matcher = MatchingEngine(EQUITY_CONFIG)
    match_results, unmatched_b = matcher.match(rep_a.trades, rep_b.trades, "demo")
    breaks = BreakDetector().detect(
        results=match_results,
        trades_a=rep_a.trades,
        trades_b=rep_b.trades,
        unmatched_b=unmatched_b,
        source_a="internal",
        source_b="broker",
        workflow_run_id="demo",
    )

    for brk in breaks:
        print(f"\n  Break:  {brk.break_id[:8]}...")
        print(f"  Type:   {brk.break_type.value}")
        print(f"  Sev:    {brk.severity.value}")
        if brk.field_name:
            print(f"  Field:  {brk.field_name}")
            print(f"  A:      {brk.value_a}")
            print(f"  B:      {brk.value_b}")
            if brk.delta_pct:
                print(f"  Delta:  {brk.delta_pct:.4f}%")
        if brk.internal_trade_id:
            print(f"  IntID:  {brk.internal_trade_id[:12]}...")
        if brk.external_trade_id:
            print(f"  ExtID:  {brk.external_trade_id[:12]}...")

    print("\n" + "=" * 70)
    print("Demo complete.")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    use_llm = "--llm" in sys.argv
    asyncio.run(run(use_llm))
