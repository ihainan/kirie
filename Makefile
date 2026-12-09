.PHONY: setup dev test lint build

PYTHON ?= python3
VENV_PY := backend/.venv/bin/python
VENV_PIP := backend/.venv/bin/pip
VENV_RUFF := backend/.venv/bin/ruff
VENV_PYTEST := backend/.venv/bin/pytest
VENV_UVICORN := backend/.venv/bin/uvicorn

setup:
	$(PYTHON) -m venv backend/.venv
	$(VENV_PIP) install -r backend/requirements-dev.txt
	cd frontend && npm ci

dev:
	@trap 'kill 0' EXIT; \
	(cd backend && .venv/bin/uvicorn kirie.app:app --reload --host 127.0.0.1 --port 8000) & \
	(cd frontend && npm run dev -- --host 127.0.0.1 --port 5173) & \
	wait

lint:
	cd backend && .venv/bin/ruff check kirie tests
	cd frontend && npm run lint
	cd frontend && ./node_modules/.bin/tsc -b --noEmit

test:
	cd backend && .venv/bin/pytest -v
	cd frontend && npm test

build:
	cd frontend && npm run build
