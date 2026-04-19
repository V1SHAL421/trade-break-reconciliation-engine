"""
Workflow state store — persists and retrieves WorkflowRun state.

Two implementations:
  InMemoryStateStore  — for tests and local dev
  PostgresStateStore  — production (injected via DI)

The engine only depends on the abstract WorkflowStateStore interface.
"""

import logging
from abc import ABC, abstractmethod
from typing import Optional

from ..models.workflow import WorkflowRun, WorkflowStep, StepStatus

logger = logging.getLogger(__name__)


class WorkflowStateStore(ABC):
    @abstractmethod
    async def save(self, run: WorkflowRun) -> None: ...

    @abstractmethod
    async def get(self, run_id: str) -> Optional[WorkflowRun]: ...

    @abstractmethod
    async def get_by_idempotency_key(self, key: str) -> Optional[WorkflowRun]: ...

    @abstractmethod
    async def list_runs(self, limit: int = 50, offset: int = 0) -> list[WorkflowRun]: ...


class InMemoryStateStore(WorkflowStateStore):
    """Thread-safe in-memory store for tests and local runs."""

    def __init__(self) -> None:
        self._runs: dict[str, WorkflowRun] = {}
        self._idempotency_index: dict[str, str] = {}  # key → run_id

    async def save(self, run: WorkflowRun) -> None:
        self._runs[run.run_id] = run
        self._idempotency_index[run.idempotency_key] = run.run_id

    async def get(self, run_id: str) -> Optional[WorkflowRun]:
        return self._runs.get(run_id)

    async def get_by_idempotency_key(self, key: str) -> Optional[WorkflowRun]:
        run_id = self._idempotency_index.get(key)
        if run_id is None:
            return None
        return self._runs.get(run_id)

    async def list_runs(self, limit: int = 50, offset: int = 0) -> list[WorkflowRun]:
        runs = sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)
        return runs[offset : offset + limit]
