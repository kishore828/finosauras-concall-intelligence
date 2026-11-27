# Concall Intelligence — developer & operator commands

.PHONY: up down logs api worker beat frontend test backend-test frontend-build migrate probe samples clean

# ---- Docker (production shape) ----
up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api worker

# ---- Local development without Docker ----
# 1. start PostgreSQL + Redis, then:
migrate:
	cd backend && .venv/bin/alembic upgrade head

api:
	cd backend && .venv/bin/uvicorn app.main:app --port 8000 --reload

worker:
	cd backend && .venv/bin/celery -A app.worker.celery_app worker --pool=threads -c 4 -Q concall --loglevel=info

beat:
	cd backend && .venv/bin/celery -A app.worker.celery_app beat --loglevel=info

frontend:
	cd frontend && npm run dev

# ---- Quality ----
backend-test:
	cd backend && .venv/bin/python -m pytest -q

frontend-build:
	cd frontend && npx tsc --noEmit && npm run build

probe:
	cd backend && .venv/bin/python -m app.cli probe-exchanges

# ---- Data ----
samples:
	cd backend && .venv/bin/python -m app.cli init-db && .venv/bin/python -m app.cli import-samples --samples-dir ../samples
