"""ロールごとのホーム（docs/m6_operations.md §4）。"""

from __future__ import annotations

from httpx import AsyncClient

from tests.api.conftest import login


async def test_buyer_todos_list_what_only_they_can_move(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    todos = (await client.get("/api/home/todos", headers=h)).json()
    kinds = {t["kind"] for t in todos}
    # 背景案件の見積回収中（回答期限切れ）は、担当なら「回答期限切れ」に出る
    assert kinds <= {"review", "unclear", "returned", "overdue"}
    k = await login(client, "kitamura")
    all_todos = todos + (await client.get("/api/home/todos", headers=k)).json()
    late = [t for t in all_todos if t["kind"] == "overdue"]
    assert len(late) == 1 and late[0]["text"].startswith("回答期限（")


async def test_requester_sees_stage_and_what_is_awaited(client: AsyncClient) -> None:
    h = await login(client, "takano")  # 品質保証課：0525（比較中）、0541（受付）
    rows = {r["case_no"]: r for r in (await client.get("/api/home/requests", headers=h)).json()}
    assert rows["REQ-2026-0525"]["stage"] == 2
    assert rows["REQ-2026-0541"]["waiting_for"] == "購買課が、見積を依頼する仕入先を選んでいます"
    assert all(r["case_no"] for r in rows.values())


async def test_approver_decisions_and_kpi_permissions(client: AsyncClient) -> None:
    okada = await login(client, "okada")
    ds = (await client.get("/api/home/decisions", headers=okada)).json()
    assert ds and {d["result"] for d in ds} <= {"approved", "returned"}
    k = (await client.get("/api/home/kpi", headers=okada)).json()
    assert k["days"] == 30 and k["approved"] >= 1 and k["approved_amount"] > 0
    assert k["stopped_quotes"] >= 1  # 基準案件には取引停止・有効期限切れの見積がある
    ishida = await login(client, "ishida")  # 調達部長：購買課ではない
    assert (await client.get("/api/home/kpi", headers=ishida)).status_code == 403
    mori = await login(client, "mori")
    assert (await client.get("/api/home/kpi", headers=mori)).status_code == 200
