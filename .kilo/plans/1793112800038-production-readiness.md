# Production Readiness Plan
## Support Ticket Classification & Routing System

**Target**: Reach 9.5/10 production-hardened rating
**Scope**: Database persistence, auth migration, observability, code quality, validation
**Execution**: To be run by an implementation-capable agent (this plan does not modify source)

---

## Current State

**Strengths (working in docker-compose today):**
- FastAPI app with async lifespan, Redis-backed rate limiting, circuit breaker, PII redaction
- Structured JSON logging, Prometheus metrics, Grafana dashboard
- v1 + v2 API endpoints, JWT auth (in-memory user store), structured errors
- 24 passing tests, CI/CD pipeline (lint, typecheck, test, load-test, docker build, deploy stages)

**Gaps to close (blocking production):**
1. No PostgreSQL service in `docker-compose.yml` — only Redis; app defaults to SQLite
2. No Alembic migrations configured — schema changes will break production
3. Auth uses in-memory `_USERS` dict in `app/auth/jwt.py` — no DB-backed users, SHA-256 password hashing (weak)
4. Circuit breaker Prometheus metrics defined but not verified exposed via `/metrics`
5. No API versioning deprecation policy (v1/v2 coexist without migration path)
6. Lint issues (~104 ruff warnings, mostly FastAPI patterns — style only, non-blocking)

---

## Decision Log

| Decision | Value | Rationale |
|----------|-------|-----------|
| Password hashing | `bcrypt` | Battle-tested, pure-Python, no C compilation issues |
| Database | PostgreSQL for production; SQLite retained for local dev | Production parity with CI/CD |
| Migrations | Alembic with initial migration capturing current schema | Enables schema evolution without data loss |
| Auth store | SQLAlchemy `User` table replaces in-memory `_USERS` dict | Persistence, multi-instance safety |
| Redis rate limiter | Keep Redis-backed via `slowapi` | Already working; no change needed |
| Circuit breaker metrics | Already implemented via `prometheus_client.Gauge` | Verify exposure via `/metrics`, no new code needed |

---

## Execution Plan

### Stage 1: Database Infrastructure (Prerequisite for auth migration)

**Goal**: Replace SQLite-only setup with PostgreSQL + Alembic migration support.

1.1 Add `postgres` service to `docker-compose.yml`:
   - Image: `postgres:15-alpine`
   - Env: `POSTGRES_USER=postgres`, `POSTGRES_PASSWORD=postgres`, `POSTGRES_DB=ticket_classifier`
   - Ports: `5432:5432`
   - Healthcheck: `pg_isready -U postgres`
   - Volume: `postgres_data`
   - Add `postgres_data` named volume
   - Make `api` depend on both `redis` and `postgres`

1.2 Update `app/core/config.py`:
   - Change `database_url` default to `postgresql+asyncpg://postgres:postgres@localhost:5432/ticket_classifier`
   - Keep SQLite as override option via `.env`

1.3 Initialize Alembic:
   - Run `alembic init alembic` in project root
   - Update `alembic.ini` `sqlalchemy.url` to use `get_settings().database_url`
   - Update `alembic/env.py` to import `app.db.models.Base` and set `target_metadata = Base.metadata`
   - Configure `asyncio` mode for Alembic (use `asyncio.run` with async engine)

1.4 Generate initial migration:
   - Run `alembic revision --autogenerate -m "initial_schema"`
   - Verify migration creates `users`, `classifications`, `routing_rules`, `audit_logs` tables

**Exit criteria**: `docker compose up -d` starts all 4 services (api, redis, postgres, prometheus, grafana) without errors; `alembic upgrade head` applies cleanly.

---

### Stage 2: Authentication Migration (DB-backed users + bcrypt)

**Goal**: Replace in-memory `_USERS` dict with database-backed users using bcrypt password hashing.

2.1 Add dependency:
   - Add `bcrypt>=4.2.0` to `pyproject.toml` dependencies
   - Run `pip install -e .`

2.2 Update `app/auth/jwt.py`:
   - Remove `_USERS` in-memory dict
   - Remove `hash_password`/`verify_password` SHA-256 functions
   - Add bcrypt-based `hash_password`/`verify_password`
   - Add `get_user_by_id(user_id: str, session: AsyncSession) -> User | None` that queries the `User` table
   - Update `verify_token(token: str, session: AsyncSession) -> User | None` to accept session param
   - Update `get_user_by_id` callers to pass `session`

2.3 Update `app/auth/dependencies.py`:
   - Inject `AsyncSession` via `Depends(get_session)` from `app.db.session`
   - Pass session to `verify_token`

2.4 Update `app/routes/classify.py` (v1 and v2):
   - Update `classify_ticket` and `classify_batch` to pass session to auth dependency

2.5 Seed default users in `app/db/session.py` `init_db()`:
   - Keep existing seed logic (admin, service) but use bcrypt hash
   - Ensure migration creates tables before seeding

**Exit criteria**: `pytest tests/test_api.py` passes with DB-backed auth; login with `admin`/`any` and `service`/`any` works; `get_user_by_id` queries database not in-memory dict.

---

### Stage 3: Observability & API Versioning

**Goal**: Verify circuit breaker metrics exposure; document v1 deprecation path; add GZip compression.

3.1 Verify circuit breaker metrics:
   - Confirm `prometheus_client.Gauge` instances in `app/core/circuit_breaker.py` are auto-registered
   - Verify `/api/v1/metrics` exposes `circuit_breaker_state`, `circuit_breaker_failures_total`, `circuit_breaker_last_failure_timestamp`
   - If missing, ensure metrics module imports circuit breaker module at startup

3.2 Add GZip compression middleware:
   - Add `GZipMiddleware` from `starlette.middleware.gzip` to `app/main.py` `create_app()`
   - Set `minimum_size=1000`

3.3 Document API versioning strategy:
   - Add `API_VERSIONING.md` or section in `README.md` documenting:
     - v1: legacy, frozen, deprecation date TBD
     - v2: current, enhanced response format with routing details
     - Migration path: clients should move to v2; v1 sunset after 90-day notice

**Exit criteria**: `GET /api/v1/metrics` contains circuit breaker metrics; gzip responses have `Content-Encoding: gzip`; versioning doc exists.

---

### Stage 4: Code Quality

**Goal**: Reduce lint noise; verify type safety.

4.1 Run ruff auto-fix:
   - `ruff check app tests --fix --unsafe-fixes`
   - `ruff format app tests`

4.2 Review remaining warnings:
   - Manually review `B008` (Depends in defaults) — FastAPI standard, add `# noqa: B008` where intentional
   - Manually review `ARG001` (unused args) — test fixtures, add `# noqa: ARG001` where intentional
   - Manually review `PLR0913` (too many args) — route handlers, add `# noqa: PLR0913` where intentional

4.3 Run mypy:
   - `mypy app` — fix any real type errors (ignore false positives with `# type: ignore`)

**Exit criteria**: `ruff check app tests` reports 0 errors (warnings acceptable with `# noqa`); `mypy app` reports 0 errors.

---

### Stage 5: Validation

**Goal**: Prove the system works end-to-end with PostgreSQL + DB-backed auth.

5.1 Full test suite:
   - `pytest tests -v --tb=short` — all tests pass
   - `pytest tests --cov=app --cov-report=term-missing` — coverage >= 80%

5.2 Docker Compose validation:
   - `docker compose down -v` (clean volumes)
   - `docker compose up --build -d`
   - `curl http://localhost:8000/api/v1/health/live` → 200 OK
   - `curl http://localhost:8000/api/v1/health/ready` → 200 OK
   - `curl http://localhost:8000/api/v1/metrics` → 200 OK, contains circuit breaker metrics

5.3 Auth validation:
   - `POST /api/v1/auth/login` with `admin`/`any` → 200, returns `access_token`
   - `POST /api/v1/classify` with valid token → 200, returns classification
   - `POST /api/v1/classify` without token → 401

5.4 CI/CD validation:
   - `ruff check app tests` — clean
   - `mypy app` — clean

**Exit criteria**: All tests pass; docker-compose starts all services; API responds to all key endpoints; auth works with DB-backed users.

---

## Rollback Plan

- **Database**: Keep `DATABASE_URL=sqlite+aiosqlite:///./dev.db` as `.env` override for instant rollback
- **Auth**: Keep `bcrypt` import optional; if migration fails, revert `app/auth/jwt.py` to in-memory dict (git revert)
- **Alembic**: `alembic downgrade base` to reset schema; `git checkout -- alembic/` to remove migration files
- **Docker**: `docker compose down -v` removes postgres volume; revert `docker-compose.yml` to Redis-only

---

## Open Questions (for implementation agent)

None — all decisions resolved:
- Password hashing: bcrypt ✅
- Database: PostgreSQL for production, SQLite override for dev ✅
- Migrations: Alembic with initial migration ✅
- Auth: DB-backed users via SQLAlchemy `User` table ✅
- Circuit breaker metrics: Already implemented, verify exposure ✅
- API versioning: Document v1 deprecation strategy ✅
- Lint: Fix with `ruff --fix --unsafe-fixes`, `# noqa` for intentional FastAPI patterns ✅

---

## Files to Modify

| File | Change |
|------|--------|
| `docker-compose.yml` | Add postgres service + volume; make api depend on postgres |
| `app/core/config.py` | Change `database_url` default to PostgreSQL |
| `alembic.ini` | New file — Alembic config |
| `alembic/env.py` | New file — Alembic env with async engine |
| `alembic/versions/xxxx_initial_schema.py` | New file — initial migration |
| `app/auth/jwt.py` | Remove `_USERS` dict; bcrypt hashing; DB-backed `get_user_by_id`/`verify_token` |
| `app/auth/dependencies.py` | Inject `AsyncSession`; pass to `verify_token` |
| `app/routes/v1/classify.py` | Pass session to auth dependency |
| `app/routes/v2/classify.py` | Pass session to auth dependency |
| `app/db/session.py` | Seed default users with bcrypt hash in `init_db()` |
| `pyproject.toml` | Add `bcrypt>=4.2.0` dependency |
| `README.md` | Add API versioning documentation section |

---

## Validation Commands (for implementation agent)

```bash
# Lint
ruff check app tests
ruff format --check app tests

# Type check
mypy app

# Tests
pytest tests -v --tb=short
pytest tests --cov=app --cov-report=term-missing

# Docker
docker compose down -v
docker compose up --build -d
curl http://localhost:8000/api/v1/health/live
curl http://localhost:8000/api/v1/health/ready
curl http://localhost:8000/api/v1/metrics | grep circuit_breaker

# Auth
curl -X POST http://localhost:8000/api/v1/auth/login -d '{"username":"admin","password":"any"}'
```

---
