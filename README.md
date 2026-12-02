# Support Ticket Classification & Routing

[![GitHub Repo](https://img.shields.io/badge/GitHub-gunasekhar--7%2FSupport--Ticket--Classification--Routing-blue?logo=github)](https://github.com/gunasekhar-7/Support-Ticket-Classification-Routing)

A production-ready API for classifying and routing support tickets using ML.

**Repository**: https://github.com/gunasekhar-7/Support-Ticket-Classification-Routing

## Features

- **Classification**: DistilBERT-based ticket categorization (technical, billing, account, security, etc.)
- **Routing**: Intelligent team assignment with priority and SLA calculation
- **Async Inference**: Batched async inference pipeline with configurable timeouts
- **Observability**: Structured JSON logging, Prometheus metrics, health endpoints, **OpenTelemetry distributed tracing**
- **Security**: PII redaction, rate limiting, input validation, **bcrypt password hashing**, **password complexity requirements**
- **Production Ready**: Lifespan management, graceful shutdown, structured errors, **multi-worker Gunicorn deployment**, **model checksum caching**, **Redis key cleanup**

## API Endpoints

### v1 (Legacy)

- `POST /api/v1/classify` - Classify a single ticket
- `POST /api/v1/classify/batch` - Classify multiple tickets
- `GET /api/v1/health` - Basic health check
- `GET /api/v1/health/live` - Liveness probe
- `GET /api/v1/health/ready` - Readiness probe with component checks
- `GET /api/v1/metrics` - Prometheus metrics

### v2 (Enhanced)

- `POST /api/v2/classify` - Classify a single ticket with enhanced response (routing details, language, source, urgency)
- `POST /api/v2/classify/batch` - Classify multiple tickets with enhanced responses
- `GET /api/v2/health` - Basic health check
- `GET /api/v2/health/live` - Liveness probe
- `GET /api/v2/health/ready` - Readiness probe with component checks
- `GET /api/v2/metrics` - Prometheus metrics

### Authentication

- `POST /api/v1/auth/login` - Authenticate and get JWT tokens
- `POST /api/v1/auth/refresh` - Refresh access token
- `GET /api/v1/auth/me` - Get current user info
- `POST /api/v1/auth/logout` - Logout

## Quick Start

```bash
# Install dependencies
pip install -e ".[dev]"

# Run development server
uvicorn app.main:app --reload

# Run with Docker (includes Tempo for tracing)
docker-compose up
```

## Configuration

Environment variables (or `.env` file):

```bash
ENVIRONMENT=development
LOG_LEVEL=INFO
LOG_FORMAT=console
MODEL_PATH=models/distilbert
REDIS_URL=redis://localhost:6379/0
RATE_LIMIT_REQUESTS=100
RATE_LIMIT_WINDOW=60

# JWT Secret (REQUIRED in production)
JWT_SECRET_KEY=your-secure-random-secret-key

# OpenTelemetry Tracing (optional)
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
OTEL_SERVICE_NAME=ticket-classifier
```

### Production Requirements

- **JWT_SECRET_KEY**: Must be set to a secure random value in production (not the default dev value)
- **Database**: PostgreSQL with asyncpg driver
- **Redis**: For rate limiting, routing rules, and caching
- **Model**: DistilBERT model artifacts at `MODEL_PATH` or configured S3/GCS download

## API Versioning

The API supports two versions:

- **v1** (`/api/v1`): Legacy endpoint set. Returns basic classification results without routing details.
- **v2** (`/api/v2`): Enhanced endpoint set. Returns detailed routing information (team, SLA hours, escalation level) and supports extended request fields (language, source, urgency).

### Migration Path

Clients should migrate from v1 to v2. The v1 API is maintained for backward compatibility but will be deprecated after a 90-day notice period. New integrations should use v2.

### Deprecation Schedule

| Version | Status | Deprecation Date | Sunset Date |
|---------|--------|-----------------|-------------|
| v1 | Active (legacy) | TBD | TBD |
| v2 | Current | — | — |

## Testing

```bash
pytest
pytest --cov=app
```

## Monitoring

- **Prometheus**: http://localhost:9090
- **Grafana**: http://localhost:3000 (admin/admin)
- **Tempo (Traces)**: http://localhost:3200 (when using docker-compose)

### Alerting Rules

Pre-configured Prometheus alerts for:
- Service downtime
- High error rates
- High latency (P95)
- Database connectivity
- Redis memory usage
- Rate limiting saturation
- Low classification confidence

### Distributed Tracing

OpenTelemetry tracing is integrated with auto-instrumentation for:
- FastAPI requests
- SQLAlchemy database queries
- Redis operations
- HTTPX client calls

Configure `OTEL_EXPORTER_OTLP_ENDPOINT` to send traces to Tempo, Jaeger, or any OTLP-compatible backend.

## Architecture

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Client    │────▶│   API v1/v2 │────▶│  Inference  │
└─────────────┘     └─────────────┘     │  Service    │
       │                  │             └──────┬──────┘
       │                  ▼                    ▼
       │           ┌─────────────┐     ┌─────────────┐
       │           │  Routing    │     │  DistilBERT │
       │           │  Service    │     │   Model     │
       │           └──────┬──────┘     └─────────────┘
       ▼                  ▼
┌─────────────┐     ┌─────────────┐
│  Prometheus │     │    Tempo    │
│  (Metrics)  │     │  (Traces)   │
└─────────────┘     └─────────────┘
```

## Security

- **Password Hashing**: bcrypt with salt (replaced SHA256)
- **Password Policy**: Minimum 12 chars, uppercase, lowercase, digit, special character
- **JWT**: HS256 with access/refresh tokens, role-based access (admin/user/service)
- **Rate Limiting**: Per-IP with Redis backend
- **PII Redaction**: Configurable regex patterns for SSN, credit card, email, phone
- **Input Validation**: Length limits, email format, request size limits
- **CORS**: Configurable origins, credentials, methods, headers

## Deployment

### Docker (Development)

```bash
docker-compose up
```

### Docker (Production)

```bash
# Build image
docker build -t ticket-classifier .

# Run with production settings
docker run -d \
  --name ticket-classifier \
  -p 8000:8000 \
  -e ENVIRONMENT=production \
  -e JWT_SECRET_KEY=$(openssl rand -hex 32) \
  -e DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/db \
  -e REDIS_URL=redis://redis:6379/0 \
  -e OTEL_EXPORTER_OTLP_ENDPOINT=http://tempo:4317 \
  ticket-classifier
```

### Kubernetes

The API is designed for horizontal scaling:
- Multiple workers via Gunicorn (configure `WORKERS` env var)
- Stateless design - scale API pods independently
- Model loaded per worker (consider Triton/TorchServe for shared model serving at scale)
- Health endpoints for liveness/readiness probes

## Project Structure

```
app/
├── auth/           # JWT authentication, login, token refresh
├── core/           # Config, logging, metrics, rate limiter, circuit breaker, tracing
├── db/             # SQLAlchemy models, session management, migrations
├── middleware/     # Request ID, error handling, security, sanitization
├── routes/         # API endpoints (v1, v2, shared base logic)
├── schemas/        # Pydantic request/response models
├── services/       # Inference (batched async), Routing (Redis-backed)
└── main.py         # FastAPI app factory, lifespan, middleware
```

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Run with coverage
pytest --cov=app

# Lint
ruff check app/
ruff format app/

# Type check
mypy app/
```

## License

MIT