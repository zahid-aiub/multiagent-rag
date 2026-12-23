"""LangGraph checkpointer factory (SQLite or in-memory)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from app.config import Settings
from app.observability.logging import get_logger

log = get_logger(__name__)


@asynccontextmanager
async def create_checkpointer(settings: Settings) -> AsyncIterator[BaseCheckpointSaver]:
    if settings.memory_backend == "memory":
        log.info("checkpointer_ready", backend="memory")
        yield MemorySaver()
        return

    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    db_path = settings.checkpoint_db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(db_path)) as saver:
        await saver.setup()
        log.info("checkpointer_ready", backend="sqlite", path=str(db_path))
        yield saver
