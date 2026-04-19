# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install (editable, with dev deps)
pip install -e ".[dev]"

# Run tests (all)
pytest

# Run tests (single file)
pytest tests/unit/test_matching_engine.py -v

# Run tests (integration only — no Anthropic key needed)
pytest tests/integration/ -v

# Run a single test by name
pytest tests/unit/test_matching_engine.py::test_exact_match -v

# Lint
ruff check src/ tests/

# Type check
mypy src/

# Run the end-to-end demo (no API key required)
python scripts/run_reconciliation.py

# Run the demo with LLM reasoning
ANTHROPIC_API_KEY=sk-ant-... python scripts/run_reconciliation.py --llm

# Start the API server
uvicorn reconciliation.api.app:app --reload
# OR
python -m uvicorn reconciliation.api.app:app --reload --port 8000
```

## Architecture

The system is a 5-step pipeline orchestrated by `WorkflowEngine`. Each step mutates a shared `WorkflowContext` object.

```
CSV files
    ↓
[IngestStep]       — CsvIngestor + FieldMapper + TradeNormalizer → CanonicalTrade list
    ↓
[MatchStep]        — MatchingEngine (deterministic weighted scoring) → MatchResult list
    ↓
[DetectBreaksStep] — BreakDetector → TradeBreak list
    ↓
[ReasonStep]       — ReasoningAgent (Anthropic API, structured JSON only) → ReasoningResponse list
    ↓
[RouteStep]        — ConfidenceRouter → AUTO_RESOLVED | HITLReview
```

### Critical design invariants

- **No LLM in the matching path.** `matching/` is 100% deterministic. The LLM is called only in `ReasonStep`, and only to explain breaks — never to make match/no-match decisions.
- **Audit is synchronous and non-optional.** `AuditLogger.log()` runs in the calling coroutine. A sink failure propagates — it is never swallowed. Every significant action emits an `AuditEvent`.
- **Workflow idempotency** is enforced by `idempotency_key` (SHA-256 hash of source names + file content hashes). `InMemoryStateStore` and the DB both enforce uniqueness.
- **LLM output is always schema-validated.** `ReasoningAgent` parses the raw text response against `AgentDecisionSchema` (Pydantic). If validation fails, a `ReasoningAgentError` is raised and the break is routed to HITL — the workflow never proceeds on an unvalidated LLM response.
- **Confidence routing thresholds** are read from env vars (`CONFIDENCE_AUTO_RESOLVE`, `CONFIDENCE_HUMAN_REQUIRED`). Default: auto-resolve ≥ 0.90, HITL < 0.75.

### Module map

| Path | Responsibility |
|---|---|
| `src/reconciliation/models/` | All Pydantic data models. No business logic. |
| `src/reconciliation/ingestion/` | CSV parsing, field name mapping, type normalization |
| `src/reconciliation/matching/` | Deterministic trade scoring engine |
| `src/reconciliation/break_detection/` | Converts match results to typed `TradeBreak` records |
| `src/reconciliation/reasoning/` | Anthropic API client, prompt building, output validation, confidence routing |
| `src/reconciliation/workflow/` | `WorkflowEngine` (retry, state persistence) + 5 steps |
| `src/reconciliation/hitl/` | `HITLService` — stores reviews, accepts reviewer decisions |
| `src/reconciliation/audit/` | `AuditLogger`, pluggable `AuditSink`s, FastAPI middleware |
| `src/reconciliation/api/` | FastAPI app, routers (`/workflows`, `/reviews`, `/audit`) |
| `src/reconciliation/db/migrations/` | PostgreSQL schema (app currently uses in-memory stores) |

### Adding a new trade source

1. Add a `TradeSource` enum value in `models/trade.py`
2. Add a field mapping dict in `ingestion/field_mapper.py` under `_MAPPINGS`
3. Add fixture CSV in `tests/fixtures/` and a test in `tests/unit/test_field_mapper.py`

### Matching tolerance tuning

Tolerances are defined in `matching/rules.py` as frozen dataclasses (`EQUITY_CONFIG`, `FX_CONFIG`, `BOND_CONFIG`). Inject the appropriate config into `MatchStep(MatchingEngine(config))`. Rule weights must sum to exactly 1.0 or `MatchingConfig.__post_init__` raises.

### Prompt versioning

The system prompt is a module-level string constant in `reasoning/prompt_builder.py`. The model version is recorded on every `AuditEvent` and `ReasoningResponse`. When changing the prompt or model, bump the string and update the `model_version` audit field so historical results remain traceable.

### Running without a database

All stores default to in-memory implementations (`InMemoryStateStore`, `InMemoryHITLStore`, `InMemoryAuditSink`). The PostgreSQL schema is in `db/migrations/001_initial.sql`. Production deployment requires implementing the `WorkflowStateStore` and `HITLStore` ABCs against SQLAlchemy async.
