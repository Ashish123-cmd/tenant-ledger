# Tenant Ledger

A tenant-scoped, append-only money movement API built with FastAPI, SQLAlchemy and SQLite (PostgreSQL-compatible schema).

## Run
1. `python -m venv .venv && source .venv/bin/activate` (Windows: `.venv\\Scripts\\activate`).
2. `pip install -r requirements.txt`
3. `uvicorn app.main:app --reload` (interactive API docs at `/docs`).
4. `python -m pytest -q`
5. Set `DATABASE_URL` to a PostgreSQL SQLAlchemy URL to use PostgreSQL.

## API overview
Send `X-Tenant-ID` on every tenant-scoped request and optionally `X-Actor-ID` for audit attribution. Create/import entries at `POST /entries` and `POST /entries/import`; inspect history, balance, monthly summary and minimal support view under `/clients/{client_ref}`. Reverse a mistake with `POST /entries/{id}/reverse?reason=...`; original rows are never edited or deleted.

Amounts are positive decimal values; direction is represented by entry type. Balances are reported separately per currency and are never converted implicitly. `deposit` increases balance; `withdrawal`, `fee`, and `transfer` decrease it.
