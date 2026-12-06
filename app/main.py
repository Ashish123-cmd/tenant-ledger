from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from .database import Base, engine, get_db
from .models import AuditEvent, LedgerEntry
from .schemas import CorrectionRequest, EntryCreate, EntryOut, ImportResult

Base.metadata.create_all(bind=engine)
app = FastAPI(title="Tenant Ledger", version="1.0.0", description="Append-only, tenant-scoped money movement ledger")

SUPPORTED_TYPES = {"deposit", "withdrawal", "fee", "transfer"}

def tenant_context(x_tenant_id: str = Header(..., min_length=1, max_length=100), x_actor_id: str = Header("system", alias="X-Actor-ID")):
    return x_tenant_id, x_actor_id

def signed_amount(entry: LedgerEntry) -> Decimal:
    amount = Decimal(entry.amount)
    return amount if entry.entry_type == "deposit" else -amount

def record_audit(db: Session, tenant: str, actor: str, action: str, entity_id: str, details: str = ""):
    db.add(AuditEvent(tenant_id=tenant, actor=actor, action=action, entity_type="ledger_entry", entity_id=str(entity_id), details=details))

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/entries", response_model=EntryOut, status_code=201)
def create_entry(payload: EntryCreate, context=Depends(tenant_context), db: Session = Depends(get_db)):
    tenant, actor = context
    entry = LedgerEntry(tenant_id=tenant, client_ref=payload.client_ref, external_id=payload.external_id,
        entry_type=payload.entry_type, amount=payload.amount, currency=payload.currency,
        effective_at=payload.effective_at, description=payload.description, created_by=actor)
    db.add(entry)
    try:
        db.flush()
        record_audit(db, tenant, actor, "created", entry.id, f"external_id={entry.external_id};type={entry.entry_type}")
        db.commit()
        db.refresh(entry)
        return entry
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="duplicate external_id for this tenant")

@app.post("/entries/import", response_model=ImportResult)
def import_entries(rows: list[dict], context=Depends(tenant_context), db: Session = Depends(get_db)):
    """Best-effort import: each row commits independently; one invalid/duplicate row does not block others."""
    tenant, actor = context
    accepted, rejected = [], []
    for index, raw_row in enumerate(rows):
        try:
            payload = EntryCreate.model_validate(raw_row)
        except ValidationError as exc:
            rejected.append({"row": index, "reason": exc.errors(include_url=False)})
            continue
        entry = LedgerEntry(tenant_id=tenant, client_ref=payload.client_ref, external_id=payload.external_id,
            entry_type=payload.entry_type, amount=payload.amount, currency=payload.currency,
            effective_at=payload.effective_at, description=payload.description, created_by=actor)
        try:
            db.add(entry)
            db.flush()
            record_audit(db, tenant, actor, "imported", entry.id, f"external_id={entry.external_id}")
            db.commit()
            db.refresh(entry)
            accepted.append(entry)
        except IntegrityError:
            db.rollback()
            rejected.append({"row": index, "external_id": payload.external_id, "reason": "duplicate external_id for this tenant"})
    return {"accepted": accepted, "rejected": rejected}

@app.get("/clients/{client_ref}/entries", response_model=list[EntryOut])
def client_history(client_ref: str, context=Depends(tenant_context), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    tenant, _ = context
    stmt = select(LedgerEntry).where(LedgerEntry.tenant_id == tenant, LedgerEntry.client_ref == client_ref).order_by(LedgerEntry.effective_at, LedgerEntry.id).limit(limit).offset(offset)
    return db.scalars(stmt).all()

@app.get("/clients/{client_ref}/balance")
def client_balance(client_ref: str, as_of: datetime | None = None, context=Depends(tenant_context), db: Session = Depends(get_db)):
    tenant, _ = context
    stmt = select(LedgerEntry).where(LedgerEntry.tenant_id == tenant, LedgerEntry.client_ref == client_ref)
    if as_of:
        if as_of.tzinfo is None:
            as_of = as_of.replace(tzinfo=timezone.utc)
        stmt = stmt.where(LedgerEntry.effective_at <= as_of)
    entries = db.scalars(stmt).all()
    balances: dict[str, Decimal] = defaultdict(Decimal)
    for entry in entries:
        balances[entry.currency] += signed_amount(entry)
    return {"client_ref": client_ref, "as_of": as_of, "balances": {k: str(v) for k, v in sorted(balances.items())}}

@app.post("/entries/{entry_id}/reverse", response_model=EntryOut, status_code=201)
def reverse_entry(entry_id: int, reason: str = Query(..., min_length=3, max_length=500), context=Depends(tenant_context), db: Session = Depends(get_db)):
    tenant, actor = context
    original = db.scalar(select(LedgerEntry).where(LedgerEntry.id == entry_id, LedgerEntry.tenant_id == tenant))
    if not original:
        raise HTTPException(status_code=404, detail="entry not found")
    existing = db.scalar(select(LedgerEntry).where(LedgerEntry.tenant_id == tenant, LedgerEntry.reverses_id == original.id))
    if existing:
        raise HTTPException(status_code=409, detail="entry already reversed")
    reverse_type = "withdrawal" if original.entry_type == "deposit" else "deposit"
    reversal = LedgerEntry(tenant_id=tenant, client_ref=original.client_ref, external_id=f"reversal:{original.id}",
        entry_type=reverse_type, amount=original.amount, currency=original.currency, effective_at=datetime.now(timezone.utc),
        description=f"Reversal of entry {original.id}: {reason}", reverses_id=original.id, created_by=actor)
    db.add(reversal)
    try:
        db.flush()
        record_audit(db, tenant, actor, "reversed", reversal.id, f"original_id={original.id};reason={reason}")
        db.commit()
        db.refresh(reversal)
        return reversal
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="entry already reversed")

@app.get("/clients/{client_ref}/monthly-summary")
def monthly_summary(client_ref: str, year: int = Query(..., ge=2000, le=2200), month: int | None = Query(None, ge=1, le=12), context=Depends(tenant_context), db: Session = Depends(get_db)):
    tenant, _ = context
    # Use UTC range predicates instead of database-specific date extraction.
    start = datetime(year, month or 1, 1, tzinfo=timezone.utc)
    if month:
        end = datetime(year + (month == 12), 1 if month == 12 else month + 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    stmt = select(LedgerEntry).where(LedgerEntry.tenant_id == tenant, LedgerEntry.client_ref == client_ref, LedgerEntry.effective_at >= start, LedgerEntry.effective_at < end)
    totals = defaultdict(lambda: {"inflows": Decimal("0"), "outflows": Decimal("0"), "fees": Decimal("0")})
    for entry in db.scalars(stmt).all():
        bucket = totals[entry.currency]
        amount = Decimal(entry.amount)
        if entry.entry_type == "deposit": bucket["inflows"] += amount
        elif entry.entry_type == "fee": bucket["fees"] += amount; bucket["outflows"] += amount
        else: bucket["outflows"] += amount
    return {"client_ref": client_ref, "year": year, "month": month, "currencies": {
        currency: {k: str(v) for k, v in {**values, "net_change": values["inflows"] - values["outflows"]}.items()}
        for currency, values in sorted(totals.items())}}

@app.get("/clients/{client_ref}/support-lookup")
def support_lookup(client_ref: str, context=Depends(tenant_context), db: Session = Depends(get_db)):
    """Minimal support view: opaque client ref and per-currency current balance only."""
    tenant, _ = context
    entries = db.scalars(select(LedgerEntry).where(LedgerEntry.tenant_id == tenant, LedgerEntry.client_ref == client_ref)).all()
    if not entries:
        raise HTTPException(status_code=404, detail="client not found")
    balances: dict[str, Decimal] = defaultdict(Decimal)
    for entry in entries:
        balances[entry.currency] += signed_amount(entry)
    return {"client_ref": client_ref, "balances": {k: str(v) for k, v in sorted(balances.items())}}

@app.get("/audit")
def audit_log(context=Depends(tenant_context), db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=1000)):
    tenant, _ = context
    events = db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant).order_by(AuditEvent.id.desc()).limit(limit)).all()
    return [{"id": e.id, "actor": e.actor, "action": e.action, "entity_type": e.entity_type, "entity_id": e.entity_id, "details": e.details, "occurred_at": e.occurred_at} for e in events]
