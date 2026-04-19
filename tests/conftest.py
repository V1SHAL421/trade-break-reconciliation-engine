"""Shared pytest fixtures."""

import pytest
from pathlib import Path

from reconciliation.audit.logger import AuditLogger, InMemoryAuditSink
from reconciliation.ingestion.csv_ingestor import CsvIngestor
from reconciliation.matching.engine import MatchingEngine
from reconciliation.matching.rules import EQUITY_CONFIG
from reconciliation.models.trade import TradeSource
from reconciliation.break_detection.detector import BreakDetector
from reconciliation.workflow.state_store import InMemoryStateStore
from reconciliation.hitl.service import HITLService, InMemoryHITLStore

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def audit_sink() -> InMemoryAuditSink:
    return InMemoryAuditSink()


@pytest.fixture
def audit_logger(audit_sink: InMemoryAuditSink) -> AuditLogger:
    return AuditLogger(audit_sink)


@pytest.fixture
def state_store() -> InMemoryStateStore:
    return InMemoryStateStore()


@pytest.fixture
def hitl_store() -> InMemoryHITLStore:
    return InMemoryHITLStore()


@pytest.fixture
def hitl_service(hitl_store: InMemoryHITLStore, audit_logger: AuditLogger) -> HITLService:
    return HITLService(hitl_store, audit_logger)


@pytest.fixture
def detector() -> BreakDetector:
    return BreakDetector()


@pytest.fixture
def matching_engine() -> MatchingEngine:
    return MatchingEngine(EQUITY_CONFIG)


@pytest.fixture
def internal_csv() -> bytes:
    return (FIXTURES_DIR / "internal_trades.csv").read_bytes()


@pytest.fixture
def broker_csv() -> bytes:
    return (FIXTURES_DIR / "broker_trades.csv").read_bytes()


@pytest.fixture
def internal_trades(internal_csv: bytes):
    ingestor = CsvIngestor()
    report = ingestor.ingest(TradeSource.INTERNAL, internal_csv, workflow_run_id="test-run")
    return report.trades


@pytest.fixture
def broker_trades(broker_csv: bytes):
    ingestor = CsvIngestor()
    report = ingestor.ingest(TradeSource.BROKER, broker_csv, workflow_run_id="test-run")
    return report.trades
