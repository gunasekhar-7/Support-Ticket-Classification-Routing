from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth.dependencies import get_current_user
from app.auth.jwt import User
from app.core.logging import get_logger
from app.core.metrics import (
    CLASSIFICATION_CONFIDENCE,
    CLASSIFICATION_LATENCY,
    CLASSIFICATION_REQUESTS,
)
from app.core.rate_limiter import get_limiter
from app.routes.classification_base import (
    ClassificationContext,
    classify_batch,
    classify_single,
    get_request_id,
)
from app.schemas.ticket import (
    BatchTicketRequest,
    BatchTicketResponse,
    ErrorDetail,
    ErrorResponse,
    TicketRequest,
    TicketResponse,
)
from app.services import get_inference_service, get_routing_service
from app.services.inference import InferenceService
from app.services.routing import RoutingService

logger = get_logger(__name__)

router = APIRouter()


@router.post(
    "/classify",
    response_model=TicketResponse,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
@get_limiter().limit("10000/minute")
async def classify_ticket(
    request: Request,
    ticket: TicketRequest,
    inference: InferenceService = Depends(get_inference_service),
    routing: RoutingService = Depends(get_routing_service),
    request_id: str = Depends(get_request_id),
    current_user: User = Depends(get_current_user),
) -> TicketResponse:
    ticket_id = str(uuid.uuid4())

    ctx = ClassificationContext(
        ticket_id=ticket_id,
        subject=ticket.subject,
        body=ticket.body,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
        metadata=ticket.metadata or {},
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
                CLASSIFICATION_REQUESTS,
                CLASSIFICATION_LATENCY,
                CLASSIFICATION_CONFIDENCE,
            ),
        )

        return TicketResponse(
            ticket_id=ticket_id,
            classification=result.classification,
            processing_time_ms=result.processing_time_ms,
            model_version=inference.model_version,
        )

    except ValueError as e:
        CLASSIFICATION_REQUESTS.labels(endpoint="classify", status="validation_error").inc()
        logger.warning("classification_validation_error", request_id=request_id, error=str(e))
        raise HTTPException(
            status_code=400,
            detail=ErrorResponse(
                error=ErrorDetail(code="VALIDATION_ERROR", message=str(e)),
                request_id=request_id,
            ).model_dump(),
        ) from e
    except Exception as e:
        CLASSIFICATION_REQUESTS.labels(endpoint="classify", status="error").inc()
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
    response_model=BatchTicketResponse,
    responses={
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
@get_limiter().limit("5000/minute")
async def classify_batch_endpoint(
    request: Request,
    batch: BatchTicketRequest,
    inference: InferenceService = Depends(get_inference_service),
    routing: RoutingService = Depends(get_routing_service),
    request_id: str = Depends(get_request_id),
    current_user: User = Depends(get_current_user),
) -> BatchTicketResponse:
    batch_items = [
        (t.subject, t.body, t.customer_id, t.customer_email, t.metadata or {})
        for t in batch.tickets
    ]

    try:
        results = await classify_batch(
            request=request,
            batch_items=batch_items,
            inference=inference,
            routing=routing,
            request_id=request_id,
            current_user=current_user,
            request_metrics=(CLASSIFICATION_REQUESTS, CLASSIFICATION_LATENCY),
        )

        return BatchTicketResponse(
            results=[
                TicketResponse(
                    ticket_id=str(uuid.uuid4()),
                    classification=r.classification,
                    processing_time_ms=r.processing_time_ms,
                    model_version=inference.model_version,
                )
                for r in results
            ],
            total_processing_time_ms=sum(r.processing_time_ms for r in results),
            model_version=inference.model_version,
        )

    except ValueError as e:
        CLASSIFICATION_REQUESTS.labels(endpoint="classify_batch", status="validation_error").inc()
        logger.warning("batch_classification_validation_error", request_id=request_id, error=str(e))
        raise HTTPException(
            status_code=400,
            detail=ErrorResponse(
                error=ErrorDetail(code="VALIDATION_ERROR", message=str(e)),
                request_id=request_id,
            ).model_dump(),
        ) from e
    except Exception as e:
        CLASSIFICATION_REQUESTS.labels(endpoint="classify_batch", status="error").inc()
        logger.exception("batch_classification_failed", request_id=request_id, error=str(e))
        raise HTTPException(
            status_code=500,
            detail=ErrorResponse(
                error=ErrorDetail(code="INTERNAL_ERROR", message="Batch classification failed"),
                request_id=request_id,
            ).model_dump(),
        ) from e
