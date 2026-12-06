from datetime import datetime, timedelta, timezone
from decimal import Decimal


def payload(**overrides):
    data = {"client_ref": "client-opaque-1", "external_id": "custodian-001", "entry_type": "deposit",
            "amount": "125.50", "currency": "USD", "effective_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()}
    data.update(overrides)
    return data


def test_tenant_isolation_for_history_and_balance(client, headers):
    created = client.post("/entries", headers=headers, json=payload())
    assert created.status_code == 201
    other = {"X-Tenant-ID": "firm-b"}
    assert client.get("/clients/client-opaque-1/entries", headers=other).json() == []
    assert client.get("/clients/client-opaque-1/balance", headers=other).json()["balances"] == {}


def test_duplicate_external_id_is_rejected_per_tenant(client, headers):
    assert client.post("/entries", headers=headers, json=payload()).status_code == 201
    duplicate = client.post("/entries", headers=headers, json=payload(amount="999.00"))
    assert duplicate.status_code == 409
    # The same source identifier is valid in a different tenant.
    assert client.post("/entries", headers={"X-Tenant-ID": "firm-b"}, json=payload()).status_code == 201


def test_import_is_row_level_and_idempotent(client, headers):
    rows = [payload(), payload(external_id="custodian-002", amount="50.00"), payload(), payload(external_id="bad-row", amount="-9")]
    result = client.post("/entries/import", headers=headers, json=rows)
    assert result.status_code == 200
    body = result.json()
    assert len(body["accepted"]) == 2
    assert len(body["rejected"]) == 2
    assert body["rejected"][1]["row"] == 3


def test_invalid_money_and_future_dates_are_rejected(client, headers):
    assert client.post("/entries", headers=headers, json=payload(amount="-1")).status_code == 422
    assert client.post("/entries", headers=headers, json=payload(currency="XYZ")).status_code == 422
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert client.post("/entries", headers=headers, json=payload(effective_at=future)).status_code == 422


def test_balance_as_of_and_reversal_preserve_history(client, headers):
    original = client.post("/entries", headers=headers, json=payload()).json()
    reversal = client.post(f"/entries/{original['id']}/reverse", headers=headers, params={"reason": "wrong import"})
    assert reversal.status_code == 201
    assert reversal.json()["reverses_id"] == original["id"]
    current = client.get("/clients/client-opaque-1/balance", headers=headers).json()
    assert current["balances"]["USD"] == "0.00"
    history = client.get("/clients/client-opaque-1/entries", headers=headers).json()
    assert len(history) == 2
    again = client.post(f"/entries/{original['id']}/reverse", headers=headers, params={"reason": "duplicate correction"})
    assert again.status_code == 409


def test_monthly_summary_and_audit_are_tenant_scoped(client, headers):
    client.post("/entries", headers=headers, json=payload())
    year = datetime.now(timezone.utc).year
    summary = client.get(f"/clients/client-opaque-1/monthly-summary?year={year}", headers=headers).json()
    assert summary["currencies"]["USD"]["inflows"] == "125.50"
    assert len(client.get("/audit", headers=headers).json()) == 1
    assert client.get("/audit", headers={"X-Tenant-ID": "firm-b"}).json() == []


def test_support_lookup_returns_minimal_view(client, headers):
    client.post("/entries", headers=headers, json=payload())
    result = client.get("/clients/client-opaque-1/support-lookup", headers=headers).json()
    assert result == {"client_ref": "client-opaque-1", "balances": {"USD": "125.50"}}
    assert "external_id" not in result and "created_by" not in result
