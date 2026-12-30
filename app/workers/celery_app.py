"""
Celery application for background jobs (Master Blueprint §69):
emails, broadcasts, embeddings, file processing/OCR, image processing,
cache refresh, analytics aggregation, long AI workflows.

Only email-sending is wired to a real task in this delivery (used
implicitly via the synchronous BrevoEmailProvider call today — moving
it onto this queue is a Phase 8 hardening step). Other task types are
scaffolded as the relevant modules are built out.
"""
from __future__ import annotations

import ssl

from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "tourwayva",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)

# Managed Redis over TLS (Upstash and similar: a rediss:// address).
if settings.REDIS_URL.startswith("rediss://"):
    celery_app.conf.update(broker_use_ssl={"ssl_cert_reqs": ssl.CERT_REQUIRED},
                           redis_backend_use_ssl={"ssl_cert_reqs": ssl.CERT_REQUIRED})

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Reliability: a task is acknowledged only AFTER it finishes (so a crashed worker's job is redelivered, not lost), one job is
    # prefetched at a time (long AI jobs do not queue behind each other on one worker), nothing runs forever, and stored results expire.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=1000,
    task_time_limit=1200,
    result_expires=3600,
    imports=("app.workers.moments_tasks", "app.workers.i18n_tasks", "app.workers.broadcast_tasks", "app.workers.planning_tasks", "app.workers.email_tasks",
             "app.workers.attachment_tasks", "app.workers.rag_tasks",
             "app.workers.maintenance_tasks"),
)

# Additional task modules are added to `imports` above as they're
# built, e.g.:
# imports=("app.workers.broadcast_tasks", "app.workers.email_tasks", "app.workers.embedding_tasks")
