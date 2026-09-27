from __future__ import annotations

from httpx import AsyncClient

from app.domain.loader import load_world
from tests.api.conftest import login


async def test_suppliers_with_evaluation(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    rows = {s["code"]: s for s in (await client.get("/api/suppliers", headers=h)).json()}
    world = load_world()
    assert len(rows) == len(world.suppliers)
    for s in world.suppliers:
        ev = rows[s.code]["evaluation"]
        assert ev["on_time_rate"] == s.on_time_rate, s.code
    assert rows["SUP-104"]["evaluation"]["meets_threshold"] is False  # 81%
    assert rows["SUP-103"]["evaluation"]["meets_threshold"] is False  # 82%
    assert rows["SUP-112"]["status"] == "suspended"
    assert rows["SUP-101"]["evaluation"]["meets_threshold"] is True


async def test_supplier_detail(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    r = await client.get("/api/suppliers/SUP-101", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert len(body["recent_orders"]) == 10
    assert 11 <= len(body["monthly"]) <= 13
    assert (await client.get("/api/suppliers/NOPE", headers=h)).status_code == 404


async def test_budgets_match_domain(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    rows = {b["name"]: b for b in (await client.get("/api/budgets", headers=h)).json()}
    for a in load_world().catalog.budgets.accounts:
        assert rows[a.name]["annual_amount"] == a.annual
        assert rows[a.name]["executed_amount"] == a.executed_at_anchor, a.name


async def test_approval_tiers(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    tiers = (await client.get("/api/approval-tiers", headers=h)).json()
    assert [t["approver_name"] for t in tiers] == ["岡田 千尋", "石田 恭介", "松浦 美紀", "堀 正和"]
