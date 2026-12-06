# AI usage disclosure

- Tool: OpenAI ChatGPT (GPT-6), used to scaffold and review this take-home implementation.
- Key prompt: “Build a Python 3.11 FastAPI multi-tenant ledger with tenant isolation, idempotent imports, append-only reversals, audit trail, balance/history/reporting endpoints and pytest coverage.”
- Key prompt: “Prioritize money correctness, tenant isolation, row-level failure handling, small incremental commits and honest trade-offs.”
- Human review/corrections: chose `Decimal`/SQL `NUMERIC` instead of floating-point arithmetic; added tenant-scoped uniqueness and query predicates; changed imports to per-row commits; added tests for cross-tenant visibility, duplicates, invalid data and reversals.
- Rejected/limited: did not claim that a tenant header is authentication; documented that production must inject tenant and actor identities from trusted authorization middleware.
- Review note: the author must run the tests, inspect the implementation and be prepared to explain every endpoint and trade-off before submission.
