# Factory Floor Traffic & Bay Interlock System

Backend and operator console for managing shared factory intersections (`Junction A` seeded by default; additional junctions can be created or removed at runtime). Built for the CSI Smart Tech technical assessment.

## Tech Stack

- **Backend:** Python 3.12, Django 5.1, Django REST Framework, Gunicorn (`uvicorn-worker` ASGI)
- **Domain Engine:** Pure Python (`backend/domain/`) with zero framework or ORM imports
- **Persistence & Real-Time:** PostgreSQL 16, Redis 7 Pub/Sub, Server-Sent Events (SSE)
- **Background Worker:** Dedicated Django ticker (`scheduler` container, 200ms loop, no blocking `sleep()` in HTTP handlers)
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, TanStack Query, Nginx reverse proxy
- **API Docs & Tests:** `drf-spectacular` (OpenAPI 3.0 / Swagger UI), Postman v2.1 collection, `pytest`

## Quick Start

```bash
# Optional: create .env from .env.example (Docker works out of the box with defaults even without this step)
cp .env.example .env          # Linux / macOS / Git Bash
# Copy-Item .env.example .env # Windows PowerShell

docker compose up --build -d
```

- **Operator Console:** http://localhost:3000
- **Swagger UI:** http://localhost:3000/api/docs/
- **Health Check:** http://localhost:3000/api/health
- **API Files:** `docs/openapi-schema.yaml` and `docs/Factory_Traffic_Bay_Interlock.postman_collection.json`

### Running Tests

```bash
# Full suite inside Docker (19 tests: pure domain + API + multi-threaded PostgreSQL concurrency)
docker compose exec backend pytest

# Pure domain engine tests only (11 tests, no DB or Django required)
docker compose exec backend python -m unittest tests/test_domain_engine.py -v
```

### Main API Endpoints

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Check PostgreSQL and Redis status |
| `GET` / `POST` | `/api/junctions` | List junctions or create a new junction |
| `GET` / `DELETE` | `/api/junctions/:id` | Get junction snapshot or delete a non-active junction |
| `POST` | `/api/telemetry/events` | Idempotent `VEHICLE_ARRIVED` / `VEHICLE_CLEARED` ingestion |
| `POST` | `/api/junctions/:id/commands` | Submit `MANUAL_GREEN_REQUEST`, `RETURN_TO_AUTOMATIC`, `RECOVER_DEGRADED`, or PLC sim mode |
| `POST` | `/api/controller/ack` | Simulate PLC `ACK`, `DELAYED_ACK`, `NACK`, `OFFLINE`, or `ONLINE` |
| `GET` | `/api/junctions/:id/history` | Filterable immutable audit log (`event_type`, `direction`, `mode`, `limit`) |
| `GET` | `/api/junctions/:id/stream` | Live SSE stream for junction state updates |

---

## 1. Architecture & Concurrency Strategy

### Layer Separation

- **Domain Engine (`backend/domain/`):** Pure Python state machine, phase scorer, and safety invariant checks (`enums.py`, `entities.py`, `invariants.py`, `scheduler.py`, `state_machine.py`). An AST unit test enforces that no Django, DRF, or Redis imports exist here.
- **Application & Persistence (`backend/interlock/`):** Django models (`Junction`, `VehicleState`, `ProcessedTelemetryEvent`, immutable `AuditLog`) and `InterlockApplicationService`.
- **Controller Adapter (`backend/interlock/controller_adapter.py`):** Simulates a physical PLC controller (`AUTO_ACK` with 350ms relay delay in Docker, `MANUAL_ACK`, or `OFFLINE`).
- **Transport (`views.py`, `pubsub.py`, `frontend/`):** REST API for all state-changing intents/telemetry and Redis-backed SSE for live UI updates.

### Concurrency & Idempotency

- **Per-Junction Row Locking:** Every write operation (`telemetry`, `commands`, `controller/ack`) runs inside `transaction.atomic()` with PostgreSQL `SELECT ... FOR UPDATE` on the target `Junction` row. Concurrent requests serialize cleanly per junction without blocking other junctions. The `scheduler` worker uses `SELECT ... FOR UPDATE SKIP LOCKED`.
- **Idempotency:** `ProcessedTelemetryEvent.event_id` has a database `UNIQUE` constraint. Duplicate events return `200 OK` with `"deduplicated": true` and do not change queues.
- **Out-of-Order Sequences:** `VehicleState` stores `last_sequence_no` per `(junction_id, vehicle_id)`. Events with `sequence_no <= last_sequence_no` are logged as `STALE_SEQUENCE_IGNORED`. Unmatched `VEHICLE_CLEARED` events record the sequence and keep queues clamped at `>= 0`.

---

## 2. Scheduling & State Machine

### Phase Scoring Formula

Each direction `d` (`NORTH`, `SOUTH`, `EAST`, `WEST`) is scored as:

```text
Score(d) = (3.0 * QueueSize) + PrioritySum + (0.5 * OldestWaitSec) + StarvationBonus
```

- **Vehicle Priority Weights:** `EMERGENCY = 1000`, `TRUCK = 10`, `FORKLIFT = 5`, `EMPLOYEE_VEHICLE = 2`.
- **Starvation Protection:** Once a lane has waited `>= 30s`, `StarvationBonus = 50.0 + 2.0 * (OldestWaitSec - 30.0)` applies so low-priority vehicles cannot be starved indefinitely.
- **Corridor Totals & Cycling:** `Score(NS) = Score(NORTH) + Score(SOUTH)` and `Score(EW) = Score(EAST) + Score(WEST)`. In `AUTOMATIC` mode, an active green corridor holds for at least `min_green_seconds = 6s` (or `3s` if its own lanes empty while the other side waits) and yields after `max_green_seconds = 12s` whenever opposing traffic is waiting.

### Transition Rules & Safety Invariants

`assert_safety_invariants()` runs after every transition:
1. **No Conflicting Greens:** `{NORTH, SOUTH}` and `{EAST, WEST}` can never be non-`RED` at the same time.
2. **Mandatory Clearance Sequence:** Every switch follows `GREEN -> YELLOW (5s) -> ALL_RED (2s) -> GREEN`. Direct `GREEN -> GREEN` and `YELLOW -> GREEN` jumps are forbidden.
3. **Desired vs. Actual State:** Commands update `desired_signals` and wait for PLC confirmation before updating `actual_signals`. Clearance dwell timers (`5s` yellow, `2s` all-red) start only after `actual_signals == desired_signals`. On `NACK`, `OFFLINE`, corrupted conflicting controller feedback, or `ACK` timeout (`6s`), the junction enters `DEGRADED` (`SAFE_ALL_RED`).

### Arbitration Policy (`DEGRADED > EMERGENCY > MANUAL > AUTOMATIC`)

- **Emergency During Manual Mode:** `EMERGENCY` cancels the active `MANUAL` override (`EMERGENCY_PREEMPTED_MANUAL`) and runs the safe `YELLOW -> ALL_RED -> GREEN` transition for the emergency corridor.
- **Manual During Emergency or Degraded:** `MANUAL_GREEN_REQUEST` is rejected with `409 Conflict`.
- **Conflicting Operator Commands:** The latest valid `MANUAL_GREEN_REQUEST` replaces the previous target (`MANUAL_OVERRIDE_SUPERSEDED`), always stepping through `YELLOW (5s) -> ALL_RED (2s)`.
- **Manual Override Expiration:** Every manual override has a TTL (default `60s`, max `180s`). When expired, the `scheduler` worker automatically returns the junction to `AUTOMATIC`.

---

## 3. Crash Recovery Protocol

All junction state, queues, idempotency keys, audit logs, and deadlines (`phase_deadline_at`, `ack_deadline_at`, `scheduled_ack_at`, `manual_override_expires_at`) are persisted in PostgreSQL (`pgdata` Docker volume). No timer relies solely on process memory.

If `backend` or `scheduler` crashes mid-transition and restarts:
1. `run_interlock_ticker` runs `recover_after_crash()` on boot under `SELECT ... FOR UPDATE` and logs `CRASH_RECOVERY_INSPECTED` for any junction paused mid-clearance or diverged.
2. **Mid-`YELLOW` or Mid-`ALL_RED` (already ACKed):** Holds the remaining deadline if time is left, or advances on the next tick (`YELLOW -> ALL_RED`, never skipping `ALL_RED`).
3. **Mid-Transition with `desired_signals != actual_signals`:** Continues waiting if `now < ack_deadline_at`; if the restart took longer than `ack_timeout_seconds`, immediately enters `DEGRADED / FAIL_SAFE` (`ALL_RED`) because physical signal state was unverified during the outage.

---

## 4. Assumptions, Edge Cases & Trade-Offs

- **Corridor Pairing (`NS` vs. `EW`):** Opposite non-conflicting lanes (`NORTH+SOUTH` and `EAST+WEST`) share green phases for corridor throughput, while vehicle queues, sequence tracking, and audit filters work per individual direction.
- **Sensor-Driven Vehicle Clearing:** Turning a signal `GREEN` grants permission to move, but does not auto-decrement queues. Queues only decrement on `VEHICLE_CLEARED` telemetry (or the UI's `Clear` / `Clear Oldest` controls) so stalled vehicles are never dropped silently.
- **Non-Blocking `DELAYED_ACK`:** `POST /api/controller/ack` with `DELAYED_ACK` saves `scheduled_ack_at` and returns `202 Accepted` immediately; the 200ms `scheduler` worker completes the ACK when due.
- **Host Ports in Docker:** PostgreSQL maps to `5433:5432` and Redis to `6380:6379` by default to avoid clashing with local installations on `5432`/`6379`.

---

## 5. Implementation Status & Next Steps

**Completed:**
- Pure Python domain engine (`domain/`) with all 4 safety invariants and 11 isolated unit tests
- Django + DRF REST API, PostgreSQL row-level concurrency, idempotency ledger, and immutable `AuditLog`
- Deterministic scheduler with starvation protection and 12s max-green cycling
- Emergency preemption, manual override arbitration + expiry, and PLC simulator (`ACK`, `DELAYED_ACK`, `NACK`, `OFFLINE`)
- Non-blocking 200ms `scheduler` worker and startup crash recovery
- Responsive React + TypeScript Operator Console with SSE live sync, 1-click Concurrent Stress Test, multi-junction add/delete, and filterable audit log
- Docker Compose setup, OpenAPI 3.0 spec, and Postman collection

**Next Steps for Production:**
- Add MQTT (QoS 1/2) and Modbus TCP / OPC-UA adapters for physical field sensors and PLCs (without changing `domain/`).
- Pair software interlocks with hardwired PLC relay interlocks and a physical hardware watchdog.
- Add operator authentication/RBAC (JWT/OIDC) and Prometheus metrics/alerting for `DEGRADED` events.

---

## 6. AI / Tool Usage

- **Tool Used:** Google Antigravity AI coding assistant.
- **Usage:** Used for scaffolding Django serializers/views, React/Tailwind components, OpenAPI/Postman files, and test cases. All safety invariants, concurrency locking behavior, crash recovery paths, and UI flows were verified through automated `pytest`/`unittest` runs and manual browser testing.
