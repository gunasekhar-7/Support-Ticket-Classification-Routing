from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth.dependencies import get_current_user
from app.auth.jwt import User
from app.core.logging import get_logger
from app.core.metrics import (
    CLASSIFICATION_V2_CONFIDENCE,
    CLASSIFICATION_V2_LATENCY,
    CLASSIFICATION_V2_REQUESTS,
)
from app.core.rate_limiter import get_limiter
from app.routes.classification_base import (
    ClassificationContext,
    classify_single,
    get_request_id,
)
from app.routes.classification_base import (
    classify_batch as classify_batch_base,
)
from app.schemas.ticket import (
    BatchTicketRequestV2,
    ErrorDetail,
    ErrorResponse,
    TicketRequest,
)
from app.services import get_inference_service, get_routing_service
from app.services.inference import InferenceService
from app.services.routing import RoutingService

logger = get_logger(__name__)

router = APIRouter()


class TicketRequestV2(TicketRequest):
    """Extended ticket request with additional fields for v2."""

    language: str | None = Field(default=None, max_length=10, description="ISO 639-1 language code")
    source: str | None = Field(default=None, max_length=50, description="Ticket source channel")
    urgency: str | None = Field(
        default=None, pattern="^(low|medium|high|critical)$", description="User-specified urgency"
    )


class ClassificationDetail(BaseModel):
    """Detailed classification response for v2."""

    category: str
    confidence: float = Field(ge=0.0, le=1.0)
    subcategory: str | None = None
    priority: str
    suggested_team: str
    tags: list[str] = []
    all_scores: dict[str, float] = Field(
        default_factory=dict, description="Confidence scores for all categories"
    )


class TicketResponseV2(BaseModel):
    """Extended ticket response for v2."""

    ticket_id: str
    classification: ClassificationDetail
    processing_time_ms: float
    model_version: str
    routing: dict[str, Any] = Field(default_factory=dict, description="Routing details")
    request_id: str
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat() + "Z")


class BatchTicketResponseV2(BaseModel):
    """Extended batch response for v2."""

    results: list[TicketResponseV2]
    total_processing_time_ms: float
    model_version: str


@router.post(
    "/classify",
    response_model=TicketResponseV2,
    responses={
        400: {"model": ErrorResponse, "description": "Validation error"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient permissions"},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
    summary="Classify a single support ticket",
    description=(
        "Classify a support ticket into category, priority, and suggested team. "
        "Returns detailed routing information."
    ),
)
@get_limiter().limit("10000/minute")
async def classify_ticket(
    request: Request,
    ticket: TicketRequestV2,
    inference: InferenceService = Depends(get_inference_service),
    routing: RoutingService = Depends(get_routing_service),
    request_id: str = Depends(get_request_id),
    current_user: User = Depends(get_current_user),
) -> TicketResponseV2:
    ticket_id = str(uuid.uuid4())

    # Merge v2-specific fields into metadata
    metadata = {
        **(ticket.metadata or {}),
        "language": ticket.language,
        "source": ticket.source,
        "urgency": ticket.urgency,
    }

    ctx = ClassificationContext(
        ticket_id=ticket_id,
        subject=ticket.subject,
        body=ticket.body,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
        metadata=metadata,
        request_id=request_id,
        current_user=current_user,
        inference=inference,
        routing=routing,
        request=request,
    )

    try:
        result = await classify_single(
            ctx,
            request_metrics=(
                CLASSIFICATION_V2_REQUESTS,
                CLASSIFICATION_V2_LATENCY,
                CLASSIFICATION_V2_CONFIDENCE,
            ),
        )

        # Build v2 response with routing details
        detail = ClassificationDetail(
            category=result.classification.category.value,
            confidence=result.classification.confidence,
            subcategory=result.classification.subcategory,
            priority=result.classification.priority.value,
            suggested_team=result.classification.suggested_team,
            tags=result.classification.tags,
            all_scores={},  # Would be populated from model logits if available
        )

        return TicketResponseV2(
            ticket_id=ticket_id,
            classification=detail,
            processing_time_ms=result.processing_time_ms,
            model_version=inference.model_version,
            routing={
                "team": result.routing_result.team,
                "priority": result.routing_result.priority.value,
                "sla_hours": result.routing_result.sla_hours,
                "escalation_level": result.routing_result.escalation_level,
                "tags": result.routing_result.tags,
            },
            request_id=request_id,
        )

    except ValueError as e:
        CLASSIFICATION_V2_REQUESTS.labels(endpoint="classify", status="validation_error").inc()
        logger.warning("classification_validation_error", request_id=request_id, error=str(e))
        raise HTTPException(
            status_code=400,
            detail=ErrorResponse(
                error=ErrorDetail(code="VALIDATION_ERROR", message=str(e)),
                request_id=request_id,
            ).model_dump(),
        ) from e
    except Exception as e:
        CLASSIFICATION_V2_REQUESTS.labels(endpoint="classify", status="error").inc()
        logger.exception("classification_failed", request_id=request_id, error=str(e))
        raise HTTPException(
            status_code=500,
            detail=ErrorResponse(
                error=ErrorDetail(code="INTERNAL_ERROR", message="Classification failed"),
                request_id=request_id,
            ).model_dump(),
        ) from e


@router.post(
    "/classify/batch",
    response_model=BatchTicketResponseV2,
    responses={
        400: {"model": ErrorResponse, "description": "Validation error"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient permissions"},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
        500: {"model": ErrorResponse, "description": "Internal server error"},
    },
    summary="Classify multiple support tickets",
    description=(
        "Batch classify up to 100 tickets in a single request. "
        "Returns detailed results for each ticket."
    ),
)
@get_limiter().limit("5000/minute")
async def classify_batch(
    request: Request,
    batch: BatchTicketRequestV2,
    inference: InferenceService = Depends(get_inference_service),
    routing: RoutingService = Depends(get_routing_service),
    request_id: str = Depends(get_request_id),
    current_user: User = Depends(get_current_user),
) -> BatchTicketResponseV2:
    # Merge v2-specific fields into metadata for each ticket
    batch_items = [
        (
            t.subject,
            t.body,
            t.customer_id,
            t.customer_email,
            {
                **(t.metadata or {}),
                "language": t.language,
                "source": t.source,
                "urgency": t.urgency,
            },
        )
        for t in batch.tickets
    ]

    try:
        results = await classify_batch_base(
            request=request,
            batch_items=batch_items,
            inference=inference,
            routing=routing,
            request_id=request_id,
            current_user=current_user,
            request_metrics=(CLASSIFICATION_V2_REQUESTS, CLASSIFICATION_V2_LATENCY),
        )

        response_results = []
        for r in results:
            detail = ClassificationDetail(
                category=r.classification.category.value,
                confidence=r.classification.confidence,
                subcategory=r.classification.subcategory,
                priority=r.classification.priority.value,
                suggested_team=r.classification.suggested_team,
                tags=r.classification.tags,
                all_scores={},
            )
            response_results.append(
                TicketResponseV2(
                    ticket_id=str(uuid.uuid4()),
                    classification=detail,
                    processing_time_ms=r.processing_time_ms,
                    model_version=inference.model_version,
                    routing={
                        "team": r.routing_result.team,
                        "priority": r.routing_result.priority.value,
                        "sla_hours": r.routing_result.sla_hours,
                        "escalation_level": r.routing_result.escalation_level,
                        "tags": r.routing_result.tags,
                    },
                    request_id=request_id,
                )
            )

        return BatchTicketResponseV2(
            results=response_results,
            total_processing_time_ms=sum(r.processing_time_ms for r in results),
            model_version=inference.model_version,
        )

    except ValueError as e:
        CLASSIFICATION_V2_REQUESTS.labels(
            endpoint="classify_batch", status="validation_error"
        ).inc()
        logger.warning("batch_classification_validation_error", request_id=request_id, error=str(e))
        raise HTTPException(
            status_code=400,
            detail=ErrorResponse(
                error=ErrorDetail(code="VALIDATION_ERROR", message=str(e)),
                request_id=request_id,
            ).model_dump(),
        ) from e
    except Exception as e:
        CLASSIFICATION_V2_REQUESTS.labels(endpoint="classify_batch", status="error").inc()
        logger.exception("batch_classification_failed", request_id=request_id, error=str(e))
        raise HTTPException(
            status_code=500,
            detail=ErrorResponse(
                error=ErrorDetail(code="INTERNAL_ERROR", message="Batch classification failed"),
                request_id=request_id,
            ).model_dump(),
        ) from e
