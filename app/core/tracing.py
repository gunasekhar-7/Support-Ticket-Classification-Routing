from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.b3 import B3MultiFormat
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.semconv.resource import ResourceAttributes

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_tracer_provider: TracerProvider | None = None


def init_tracing() -> TracerProvider | None:
    """Initialize OpenTelemetry tracing."""
    global _tracer_provider

    settings = get_settings()

    # Skip tracing in testing environment
    if settings.is_testing:
        logger.info("tracing_disabled", reason="testing_environment")
        return None

    # Check if OTLP endpoint is configured
    otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or os.getenv(
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"
    )
    if not otlp_endpoint:
        logger.info("tracing_disabled", reason="no_otlp_endpoint_configured")
        return None

    try:
        resource = Resource.create(
            {
                ResourceAttributes.SERVICE_NAME: settings.app_name,
                ResourceAttributes.SERVICE_VERSION: "0.1.0",
                ResourceAttributes.DEPLOYMENT_ENVIRONMENT: settings.environment,
            }
        )

        provider = TracerProvider(resource=resource)

        # Configure OTLP exporter
        exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(exporter))

        trace.set_tracer_provider(provider)
        _tracer_provider = provider

        # Set B3 propagator for compatibility with various tracing systems
        set_global_textmap(B3MultiFormat())

        # Auto-instrument libraries
        FastAPIInstrumentor.instrument()
        SQLAlchemyInstrumentor.instrument(enable_commenter=True, commenter_options={})
        RedisInstrumentor().instrument()  # type: ignore[call-arg]
        HTTPXClientInstrumentor.instrument()

        logger.info("tracing_initialized", otlp_endpoint=otlp_endpoint)
        return provider

    except Exception as e:
        logger.exception("tracing_initialization_failed", error=str(e))
        return None


def shutdown_tracing() -> None:
    """Shutdown OpenTelemetry tracing."""
    global _tracer_provider
    if _tracer_provider:
        _tracer_provider.shutdown()
        _tracer_provider = None
        logger.info("tracing_shutdown")


def get_tracer(name: str) -> trace.Tracer:
    """Get a tracer instance."""
    return trace.get_tracer(name)


@contextmanager
def start_span(
    name: str, attributes: dict[str, Any] | None = None
) -> Generator[trace.Span, None, None]:
    """Context manager to start a span with attributes."""
    tracer = get_tracer(__name__)
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, value in attributes.items():
                span.set_attribute(key, value)
        yield span
