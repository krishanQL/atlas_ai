"""
ATLAS Enterprise AI — Ingestion background worker
Coordinates background ingestion jobs with trace context propagation.
"""

from __future__ import annotations

from fastapi import BackgroundTasks

from app.observability import get_logger, new_trace
from app.services.document_processor import ingest_document

logger = get_logger(__name__)


async def run_ingestion_job(document_id: str, user_id: str) -> None:
    """Execute a document ingestion job inside a dedicated trace context."""
    trace_id = new_trace()
    logger.info(
        "ingestion_job_started",
        trace_id=trace_id,
        document_id=document_id,
        user_id=user_id,
    )
    await ingest_document(document_id=document_id, user_id=user_id)


def enqueue_ingestion(
    background_tasks: BackgroundTasks,
    document_id: str,
    user_id: str,
) -> None:
    """Queue an ingestion job onto FastAPI BackgroundTasks."""
    background_tasks.add_task(run_ingestion_job, document_id, user_id)
    logger.debug("ingestion_job_enqueued", document_id=document_id, user_id=user_id)
