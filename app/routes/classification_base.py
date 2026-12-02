from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import User
from app.core.logging import get_logger
from app.db import get_session
from app.db.models import AuditAction, AuditLog, Classification
from app.schemas.ticket import TicketClassification
from app.services.inference import InferenceService
from app.services.routing import RoutingResult, RoutingService

logger = get_logger(__name__)


@dataclass
class ClassificationContext:
    """Context for a single classification operation."""
    ticket_id: str
    subject: str
    body: str
    customer_id: str | None
    customer_email: str | None
    metadata: dict[str, Any]
    request_id: str
    current_user: User | None
    inference: InferenceService
    routing: RoutingService
    request: Request


@dataclass
class ClassificationResult:
    """Result of a classification operation."""
    classification: TicketClassification
    routing_result: RoutingResult
    processing_time_ms: float


async def get_request_id(request: Request) -> str:
    return request.headers.get("X-Request-ID", str(uuid.uuid4()))


async def _audit_log(
    session: AsyncSession,
    action: AuditAction,
    entity_type: str,
    entity_id: str,
    user_id: str | None,
    request_id: str | None,
    request: Request | None = None,
    old_values: dict | None = None,
    new_values: dict | None = None,
    extra_data: dict | None = None,
    classification_id: str | None = None,
    success: bool = True,
    error_message: str | None = None,
) -> None:
    """Create an audit log entry."""
    try:
        audit = AuditLog(
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            classification_id=classification_id,
            user_id=user_id,
            request_id=request_id,
            ip_address=request.client.host if request and request.client else None,
            user_agent=request.headers.get("user-agent") if request else None,
            old_values=json.dumps(old_values) if old_values else None,
            new_values=json.dumps(new_values) if new_values else None,
            extra_data=json.dumps(extra_data) if extra_data else None,
            success=success,
            error_message=error_message,
        )
        session.add(audit)
        await session.flush()
    except Exception as e:
        logger.exception("audit_log_failed", error=str(e))


async def _get_valid_user_id(session: AsyncSession, current_user: User | None) -> str | None:
    """Get valid user ID from current user, checking if user exists in DB."""
    if current_user is None:
        return None
    from app.db.models import User as DBUser
    user_exists = await session.get(DBUser, current_user.id)
    return current_user.id if user_exists else None


async def classify_single(
    ctx: ClassificationContext,
    request_metrics: tuple[Any, Any, Any] | None = None,
) -> ClassificationResult:
    """
    Perform single ticket classification with routing.

    Args:
        ctx: Classification context with all required dependencies
        request_metrics: Optional tuple of (requests_counter, latency_histogram,
            confidence_histogram)
    """
    start_time = time.perf_counter()

    logger.info(
        "classification_request_received",
        request_id=ctx.request_id,
        subject=ctx.subject[:100],
        has_customer_id=ctx.customer_id is not None,
    )

    classification = await ctx.inference.classify(
        subject=ctx.subject,
        body=ctx.body,
    )

    routing_result = await ctx.routing.route(
        classification=classification,
        customer_id=ctx.customer_id,
        metadata=ctx.metadata,
    )

    # Build immutable result - don't mutate classification object
    result_classification = TicketClassification(
        category=classification.category,
        confidence=classification.confidence,
        subcategory=classification.subcategory,
        priority=routing_result.priority,
        suggested_team=routing_result.team,
        tags=routing_result.tags,
    )

    processing_time = (time.perf_counter() - start_time) * 1000

    # Record metrics if provided
    if request_metrics:
        requests_counter, latency_histogram, confidence_histogram = request_metrics
        requests_counter.labels(endpoint="classify", status="success").inc()
        latency_histogram.labels(endpoint="classify").observe(processing_time / 1000)
        confidence_histogram.labels(category=classification.category.value).observe(classification.confidence)

    # Persist to DB and audit log
    async with get_session() as session:
        valid_user_id = await _get_valid_user_id(session, ctx.current_user)

        db_classification = Classification(
            id=ctx.ticket_id,
            subject=ctx.subject,
            body=ctx.body,
            customer_id=ctx.customer_id,
            customer_email=ctx.customer_email,
            category=result_classification.category,
            confidence=result_classification.confidence,
            subcategory=result_classification.subcategory,
            priority=result_classification.priority,
            suggested_team=result_classification.suggested_team,
            tags=json.dumps(result_classification.tags) if result_classification.tags else None,
            model_version=ctx.inference.model_version,
            processing_time_ms=processing_time,
            request_id=ctx.request_id,
            user_id=valid_user_id,
        )
        session.add(db_classification)
        await session.flush()

        await _audit_log(
            session=session,
            action=AuditAction.CLASSIFICATION_CREATED,
            entity_type="classification",
            entity_id=ctx.ticket_id,
            classification_id=ctx.ticket_id,
            user_id=valid_user_id,
            request_id=ctx.request_id,
            request=ctx.request,
            new_values={
                "subject": ctx.subject,
                "category": result_classification.category.value,
                "confidence": result_classification.confidence,
                "priority": result_classification.priority.value,
                "team": result_classification.suggested_team,
            },
            extra_data={
                "customer_id": ctx.customer_id,
                "processing_time_ms": processing_time,
                "model_version": ctx.inference.model_version,
                **ctx.metadata,
            },
            success=True,
        )
        await session.commit()

    logger.info(
        "classification_completed",
        request_id=ctx.request_id,
        category=result_classification.category.value,
        confidence=result_classification.confidence,
        team=result_classification.suggested_team,
        processing_time_ms=processing_time,
    )

    return ClassificationResult(
        classification=result_classification,
        routing_result=routing_result,
        processing_time_ms=processing_time,
    )


async def classify_batch(
    request: Request,
    batch_items: list[tuple[str, str, str | None, str | None, dict[str, Any]]],
    inference: InferenceService,
    routing: RoutingService,
    request_id: str,
    current_user: User | None,
    request_metrics: tuple[Any, Any] | None = None,
) -> list[ClassificationResult]:
    """
    Perform batch classification with routing.

    Args:
        request: FastAPI request object
        batch_items: List of (subject, body, customer_id, customer_email, metadata)
        inference: Inference service
        routing: Routing service
        request_id: Request ID for tracing
        current_user: Authenticated user
        request_metrics: Optional tuple of (requests_counter, latency_histogram)
    """
    start_time = time.perf_counter()

    logger.info(
        "batch_classification_request_received",
        request_id=request_id,
        batch_size=len(batch_items),
    )

    items = [(subject, body) for subject, body, _, _, _ in batch_items]
    classifications = await inference.classify_batch(items)

    results = []
    async with get_session() as session:
        valid_user_id = await _get_valid_user_id(session, current_user)

        for (subject, body, customer_id, customer_email, metadata), classification in zip(
            batch_items, classifications, strict=True
        ):
            routing_result = await routing.route(
                classification=classification,
                customer_id=customer_id,
                metadata=metadata,
            )

            # Build immutable result
            result_classification = TicketClassification(
                category=classification.category,
                confidence=classification.confidence,
                subcategory=classification.subcategory,
                priority=routing_result.priority,
                suggested_team=routing_result.team,
                tags=routing_result.tags,
            )

            ticket_id = str(uuid.uuid4())

            results.append(
                ClassificationResult(
                    classification=result_classification,
                    routing_result=routing_result,
                    processing_time_ms=0.0,  # Individual times not tracked in batch
                )
            )

            # Store in DB
            db_classification = Classification(
                id=ticket_id,
                subject=subject,
                body=body,
                customer_id=customer_id,
                customer_email=customer_email,
                category=result_classification.category,
                confidence=result_classification.confidence,
                subcategory=result_classification.subcategory,
                priority=result_classification.priority,
                suggested_team=result_classification.suggested_team,
                tags=json.dumps(result_classification.tags) if result_classification.tags else None,
                model_version=inference.model_version,
                processing_time_ms=0.0,
                request_id=request_id,
                user_id=valid_user_id,
            )
            session.add(db_classification)
            await session.flush()

            # Audit log
            await _audit_log(
                session=session,
                action=AuditAction.CLASSIFICATION_CREATED,
                entity_type="classification",
                entity_id=ticket_id,
                classification_id=ticket_id,
                user_id=valid_user_id,
                request_id=request_id,
                request=request,
                new_values={
                    "subject": subject,
                    "category": result_classification.category.value,
                    "confidence": result_classification.confidence,
                    "priority": result_classification.priority.value,
                    "team": result_classification.suggested_team,
                },
                extra_data={
                    "customer_id": customer_id,
                    "model_version": inference.model_version,
                    **metadata,
                },
                success=True,
            )

        await session.commit()

    total_time = (time.perf_counter() - start_time) * 1000

    if request_metrics:
        requests_counter, latency_histogram = request_metrics
        requests_counter.labels(endpoint="classify_batch", status="success").inc()
        latency_histogram.labels(endpoint="classify_batch").observe(total_time / 1000)

    logger.info(
        "batch_classification_completed",
        request_id=request_id,
        batch_size=len(batch_items),
        total_processing_time_ms=total_time,
    )

    return results
