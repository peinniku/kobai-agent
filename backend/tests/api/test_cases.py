from __future__ import annotations

from httpx import AsyncClient

from tests.api.conftest import login


async def test_list_and_detail(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    rows = (await client.get("/api/cases", headers=h)).json()
    assert {r["case_no"] for r in rows} >= {"REQ-2026-0512", "REQ-2026-0525"}
    d = (await client.get("/api/cases/REQ-2026-0512", headers=h)).json()
    assert d["status_label"] == "確認・比較中"
    assert d["desired_date"] == "2026-10-23"
    assert [r["key"] for r in d["requirements"]] == ["memory", "ssd", "os", "warranty"]
    # 見積 3 通は原本の取り込みを通して入る
    assert [e["type"] for e in d["events"]] == ["case.requested", "case.assigned"] + [
        "quote.received"
    ] * 3


async def test_filter_by_status(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    rows = (await client.get("/api/cases", params={"status": "approved"}, headers=h)).json()
    assert all(r["status"] == "approved" for r in rows)
    base = [r["case_no"] for r in rows if r["case_no"] >= "REQ-2026-0500"]  # 背景案件は 04xx
    assert base == ["REQ-2026-0533"]


async def test_requester_sees_only_own_department(client: AsyncClient) -> None:
    h = await login(client, "koike")  # 総務課
    rows = (await client.get("/api/cases", headers=h)).json()
    assert all(r["department_name"] == "総務課" for r in rows)
    assert {"REQ-2026-0518", "REQ-2026-0537"} <= {r["case_no"] for r in rows}
    assert (await client.get("/api/cases/REQ-2026-0512", headers=h)).status_code == 404


async def test_evaluation_matches_golden(client: AsyncClient) -> None:
    """DB に入った見積から API 経由で判定しても、基準案件の正解と一致する（基準日＝今日）。"""
    from app.domain.loader import load_world

    h = await login(client, "mizuno")
    world = load_world()
    for case in world.cases:
        r = await client.get(f"/api/cases/{case.case_no}/evaluation", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        exp = case.expected
        assert body["tier"] == exp.tier, case.case_no
        assert body["recommendation"]["quote_id"] == exp.recommendation.quote, case.case_no
        assert body["recommendation"]["hold"] == exp.recommendation.hold, case.case_no
        for q in body["quotes"]:
            assert q["total"] == exp.quotes[q["id"]].total, (case.case_no, q["id"])
            got = {f["rule_id"]: f["result"] for f in q["findings"]}
            assert got == exp.quotes[q["id"]].findings, (case.case_no, q["id"])


async def test_evaluation_aggregation_and_approver(client: AsyncClient) -> None:
    h = await login(client, "ishida")
    body = (await client.get("/api/cases/REQ-2026-0536/evaluation", headers=h)).json()
    assert body["aggregation"] == {"case_nos": ["REQ-2026-0533"], "combined_total": 655600}
    assert body["approver_name"] == "石田 恭介"
    body = (await client.get("/api/cases/REQ-2026-0512/evaluation", headers=h)).json()
    assert body["headline_cheapest"] == "Q-0512-02"
    tl = next(q for q in body["quotes"] if q["id"] == "Q-0512-02")
    assert [i["label"] for i in tl["breakdown"]] == [
        "本体",
        "3年オンサイト保証延長（翌営業日）",
        "送料",
    ]
    assert tl["options"][0]["required_for"] == "3 年オンサイト保証（翌営業日対応）"


async def test_overview(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    rows = {r["case_no"]: r for r in (await client.get("/api/cases/-/overview", headers=h)).json()}
    assert rows["REQ-2026-0512"]["recommended_supplier"] == "アオバ情報システム株式会社"
    assert rows["REQ-2026-0525"]["hold"] is True
    assert rows["REQ-2026-0529"]["out_of_scope"] is True
    assert rows["REQ-2026-0512"]["tally"]["fail"] == 1
    assert rows["REQ-2026-0512"]["attention"] == []
    assert rows["REQ-2026-0512"]["excluded"] == 1
    assert rows["REQ-2026-0521"]["attention"] == ["価格の妥当性"]
    assert rows["REQ-2026-0536"]["attention"] == ["分割発注"]


async def test_evaluation_priority_and_status(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    body = (await client.get("/api/cases/REQ-2026-0512/evaluation", headers=h)).json()
    rec = body["recommendation"]
    assert (rec["priority"], rec["quote_id"], rec["cheapest_quote_id"], rec["premium"]) == (
        "delivery",
        "Q-0512-01",
        "Q-0512-03",
        90000,
    )
    assert {q["id"]: q["status"] for q in body["quotes"]} == {
        "Q-0512-01": "recommended",
        "Q-0512-02": "excluded",
        "Q-0512-03": "candidate",
    }
    body = (await client.get("/api/cases/REQ-2026-0525/evaluation", headers=h)).json()
    assert {q["status"] for q in body["quotes"]} == {"waiting"}
    # 評価基準未満（第 10 条）は、理由を書けば選べる。「除外」とは分ける
    body = (await client.get("/api/cases/REQ-2026-0536/evaluation", headers=h)).json()
    q2 = next(q for q in body["quotes"] if q["id"] == "Q-0536-02")
    assert (q2["status"], q2["selectable"]) == ("needs_reason", True)
