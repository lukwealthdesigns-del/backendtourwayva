"""OpenTelemetry tracing, switched on by OTEL_EXPORTER_OTLP_ENDPOINT (Grafana Tempo/Cloud, Honeycomb, Datadog, Jaeger...).

With no endpoint, or without the packages (requirements-optional.txt), this does nothing. When on, it traces every request, every SQL
statement, every outbound HTTP call and every Redis command, so a slow request can be opened and read span by span.
"""
from __future__ import annotations

from fastapi import FastAPI

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def setup_telemetry(app: FastAPI) -> None:
    if not settings.OTEL_EXPORTER_OTLP_ENDPOINT:
        return
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.instrumentation.redis import RedisInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
    except ImportError as exc:
        logger.warning("telemetry_packages_missing", error=str(exc), hint="pip install -r requirements-optional.txt")
        return

    from app.db.session import engine

    provider = TracerProvider(
        resource=Resource.create({"service.name": settings.OTEL_SERVICE_NAME, "deployment.environment": settings.ENVIRONMENT}),
        sampler=ParentBased(TraceIdRatioBased(settings.OTEL_SAMPLE_RATIO)),
    )
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT.rstrip("/") + "/v1/traces")))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready")
    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)
    HTTPXClientInstrumentor().instrument()
    RedisInstrumentor().instrument()
    logger.info("telemetry_enabled", endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT, sample=settings.OTEL_SAMPLE_RATIO)
