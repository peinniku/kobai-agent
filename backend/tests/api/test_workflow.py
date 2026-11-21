"""申請書と決裁の API：選定・起草（SSE）・修正・版・検証・提出・承認・差し戻し・権限。

データベースはテスト全体で共有するので、各テストの後に案件を元の状態へ戻す。
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, update

from app.application import agent
from app.application.template import template_draft
from app.core.db import get_sessionmaker
from app.llm.providers.fake import FakeProvider
from app.llm.service import LLMService
from app.llm.types import LLMUnavailable
from app.models import Application, Case, CaseEvent, CaseLock
from app.modules.application import router as app_router
from tests.api.conftest import login

CASES = ["REQ-2026-0512", "REQ-2026-0518", "REQ-2026-0536", "REQ-2026-0537"]


@pytest.fixture(autouse=True)
async def restore() -> AsyncIterator[None]:
    async with get_sessionmaker()() as s:
        before = {
            c.case_no: c.status
            for c in (await s.scalars(select(Case).where(Case.case_no.in_(CASES)))).all()
        }
    yield
    async with get_sessionmaker()() as s:
        for no, st in before.items():
            case = await s.scalar(select(Case).where(Case.case_no == no))
            assert case is not None
            await s.execute(delete(Application).where(Application.case_id == case.id))
            await s.execute(delete(CaseLock).where(CaseLock.case_id == case.id))
            await s.execute(delete(CaseEvent).where(
                CaseEvent.case_id == case.id,
                CaseEvent.type.in_(["application.started", "application.submitted", "application.withdrawn",
                                    "approval.step_approved", "approval.approved", "approval.returned",
                                    "selection.changed"]),
            ))  # fmt: skip
            await s.execute(update(Case).where(Case.id == case.id).values(
                status=st, selected_quote_key=None, optional_options={}))  # fmt: skip
        await s.commit()


def _fake_llm(monkeypatch: pytest.MonkeyPatch, respond: Any) -> FakeProvider:
    fake = FakeProvider(respond)

    class WithFake(LLMService):
        def __init__(self, settings, store, **kw: Any) -> None:
            super().__init__(settings, store, live=lambda _m: fake)

    monkeypatch.setattr(app_router, "LLMService", WithFake)
    return fake


def _good_text(ctx: agent.DraftContext) -> str:
    return agent.format_body(template_draft(ctx.sheet, ctx.required))


async def _events(r: Any) -> list[dict[str, Any]]:
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


async def _draft(
    client: AsyncClient, h: dict[str, str], case_no: str, **body: Any
) -> list[dict[str, Any]]:
    r = await client.post(f"/api/cases/{case_no}/application/draft", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/event-stream")
    return await _events(r)


async def _ctx(case_no: str) -> agent.DraftContext:
    from app.application import service
    from app.ingest.service import load_case

    async with get_sessionmaker()() as s:
        case = await load_case(s, case_no)
        assert case is not None
        ctx, _ = await service.context_for(s, case)
        return ctx


async def test_draft_revise_submit_and_approve(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await login(client, "mizuno")
    no = "REQ-2026-0512"
    first = (await client.get(f"/api/cases/{no}/application", headers=h)).json()
    assert first["status"] == "none" and first["selection"]["quote_id"] == "Q-0512-01"
    assert [r["code"] for r in first["required_reasons"]] == ["A13-3"]
    assert [(s["tier"], s["approver_name"]) for s in first["route"]] == [("T2", "石田 恭介")]

    ctx = await _ctx(no)
    good = _good_text(ctx)
    shorter = good.replace("、依頼の優先条件に照らして選定しなかった", "ため選定しなかった")
    fake = _fake_llm(monkeypatch, lambda req: {"text": shorter if req.task == "revise" else good})

    events = await _draft(client, h, no, instruction="簡潔に")
    kinds = [e["type"] for e in events]
    assert kinds[:3] == ["step", "step", "step"] and "delta" in kinds and kinds[-1] == "result"
    assert events[-1]["check"]["ok"] and events[-1]["version"] == 1
    sections = {e["section"] for e in events if e["type"] == "delta"}
    assert {"selection_reason", "special_reasons.A13-3"} <= sections

    app = (await client.get(f"/api/cases/{no}/application", headers=h)).json()
    assert app["status"] == "drafting" and app["case_status"] == "drafting"
    assert app["current"]["number"] == 1 and app["current"]["open_blocks"] == []

    # 指示で直した案（まだ版にしない）→ 採用して v2
    r = await client.post(
        f"/api/cases/{no}/application/revise", headers=h, json={"instruction": "もっと短く"}
    )
    proposal = next(e for e in await _events(r) if e["type"] == "proposal")
    assert proposal["base_number"] == 1
    assert (await client.get(f"/api/cases/{no}/application", headers=h)).json()["current"][
        "number"
    ] == 1
    r = await client.post(f"/api/cases/{no}/application/versions", headers=h,
                          json={"body": proposal["body"], "author_kind": "ai", "instruction": "もっと短く", "base_number": 1})  # fmt: skip
    assert r.json()["current"]["number"] == 2
    # 古い版を元にした保存は断る
    r = await client.post(f"/api/cases/{no}/application/versions", headers=h,
                          json={"body": proposal["body"], "base_number": 1})  # fmt: skip
    assert r.status_code == 409

    # 人が事実にない数字を書いた → 提出できない → 元の版に戻して提出
    body = dict(proposal["body"])
    body["selection_reason"] += "値引きは 55,000円 である[[F5]]。"
    r = await client.post(
        f"/api/cases/{no}/application/versions", headers=h, json={"body": body, "base_number": 2}
    )
    assert [i["span"] for i in r.json()["current"]["open_blocks"]] == ["55,000"]
    assert (await client.post(f"/api/cases/{no}/application/submit", headers=h)).status_code == 409
    # 数字は原本と照らして確認済みにできるが、理由の記入欄は確認済みにできない
    placeholder = dict(body, selection_reason=body["selection_reason"] + "【理由を書いてください】")
    r = await client.post(f"/api/cases/{no}/application/versions", headers=h,
                          json={"body": placeholder, "base_number": 3})  # fmt: skip
    reason = next(i for i in r.json()["current"]["open_blocks"] if i["kind"] == "reason")
    r = await client.post(f"/api/cases/{no}/application/acknowledge", headers=h, json=reason)
    assert r.status_code == 409
    r = await client.post(f"/api/cases/{no}/application/versions/2/restore", headers=h)
    assert r.json()["current"]["number"] == 5 and r.json()["current"]["open_blocks"] == []
    r = await client.post(f"/api/cases/{no}/application/submit", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert [s["state"] for s in r.json()["route"]] == ["current"]
    assert len(fake.calls) == 2

    # 課長は決裁者ではない。調達部長が承認する
    okada = await login(client, "okada")
    assert (
        await client.post(f"/api/cases/{no}/application/approve", headers=okada, json={})
    ).status_code == 403
    ishida = await login(client, "ishida")
    inbox = (await client.get("/api/approvals", headers=ishida)).json()
    # 背景の承認待ち（シード）もあるので、この案件だけを見る
    mine = [i for i in inbox if i["case_no"] == no]
    assert len(mine) == 1 and mine[0]["supplier_name"] == "アオバ情報システム"
    r = await client.post(
        f"/api/cases/{no}/application/approve", headers=ishida, json={"comment": "了承"}
    )
    assert r.json()["status"] == "approved" and r.json()["case_status"] == "approved"
    assert r.json()["route"][0]["state"] == "done"


async def test_return_and_resubmit_with_the_comment(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = await login(client, "kitamura")
    no = "REQ-2026-0518"
    ctx = await _ctx(no)
    _fake_llm(monkeypatch, lambda _r: {"text": _good_text(ctx)})
    await _draft(client, h, no)
    assert (await client.post(f"/api/cases/{no}/application/submit", headers=h)).json()[
        "status"
    ] == "pending"
    ishida = await login(client, "ishida")
    r = await client.post(
        f"/api/cases/{no}/application/return", headers=ishida, json={"comment": ""}
    )
    assert r.status_code == 409  # 理由は必須
    r = await client.post(f"/api/cases/{no}/application/return", headers=ishida,
                          json={"comment": "山手インテリアの非選定理由に納期も書いてください",
                                "targets": [{"section": "non_selection.Q-0518-03"}]})  # fmt: skip
    app = r.json()
    assert app["status"] == "returned" and app["route"][0]["state"] == "returned"
    mine = (await client.get(f"/api/cases/{no}/application", headers=h)).json()
    assert mine["last_return"]["comment"].startswith("山手") and mine["can_edit"]
    r = await client.post(f"/api/cases/{no}/application/submit", headers=h)
    assert r.json()["status"] == "pending"


async def test_two_step_route_when_choosing_a_supplier_below_the_threshold(
    client: AsyncClient,
) -> None:
    h = await login(client, "mizuno")
    no = "REQ-2026-0536"
    assert (
        await client.post(f"/api/cases/{no}/selection", headers=h, json={"quote": "Q-0536-02"})
    ).status_code == 204
    app = (await client.get(f"/api/cases/{no}/application", headers=h)).json()
    assert app["selection"]["quote_id"] == "Q-0536-02" and not app["selection"]["recommended"]
    assert [r["code"] for r in app["required_reasons"]] == ["A10"]
    ev = (await client.get(f"/api/cases/{no}/evaluation", headers=h)).json()
    assert ev["chosen"] == "Q-0536-02" and ev["selected"] == "Q-0536-02"
    # 予算超過など、選べない見積は断る
    r = await client.post(
        "/api/cases/REQ-2026-0512/selection", headers=h, json={"quote": "Q-0512-02"}
    )
    assert r.status_code == 409


async def test_without_ai_a_template_draft_is_written(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class NoAI(LLMService):
        async def stream(self, req: Any, **kw: Any) -> AsyncIterator[Any]:  # type: ignore[override]
            raise LLMUnavailable("キーも記録もない")
            yield  # 非同期ジェネレーターにするため

    monkeypatch.setattr(app_router, "LLMService", NoAI)
    h = await login(client, "kitamura")
    events = await _draft(client, h, "REQ-2026-0537")
    result = events[-1]
    assert result["author"] == "template" and result["check"]["ok"]
    assert any(e["type"] == "step" and "定型文" in e["label"] for e in events)


@pytest.mark.parametrize(
    ("case_no", "who"),
    [("REQ-2026-0512", "mizuno"), ("REQ-2026-0518", "kitamura"), ("REQ-2026-0536", "mizuno"),
     ("REQ-2026-0537", "kitamura")],
)  # fmt: skip
async def test_demo_cases_draft_from_the_recordings(
    client: AsyncClient, case_no: str, who: str
) -> None:
    """デモの案件は、キーがなくても記録（domain/replays/draft）から AI の下書きが流れ、検証を通る。

    事実の一覧・指示文・日付の写し方を変えると記録の鍵が変わり、ここが落ちる（定型文になる）。
    そのときは記録を取り直す：uv run python -m app.eval.drafting --record
    """
    h = await login(client, who)
    events = await _draft(client, h, case_no)
    result = events[-1]
    assert result["author"] == "ai" and result["usage"]["source"] == "replay", case_no
    assert result["check"]["ok"], result["check"]["issues"]
    assert any(e["type"] == "delta" for e in events)


async def test_only_the_assigned_buyer_can_write(client: AsyncClient) -> None:
    other = await login(client, "kitamura")
    r = await client.post("/api/cases/REQ-2026-0512/application/draft", headers=other, json={})
    assert r.status_code == 403
    approver = await login(client, "ishida")
    app = (await client.get("/api/cases/REQ-2026-0512/application", headers=approver)).json()
    assert app["can_edit"] is False


async def test_lock_survives_overlapping_take_and_release(client: AsyncClient) -> None:
    """開き直しで占有の取る・離すが重なっても、失敗しない（以前は行の取り合いで 500 になった）。"""
    import asyncio

    h = await login(client, "mizuno")
    url = "/api/cases/REQ-2026-0521/lock"
    rs = await asyncio.gather(
        *[
            client.post(url, headers=h) if i % 2 == 0 else client.delete(url, headers=h)
            for i in range(12)
        ]
    )
    assert {r.status_code for r in rs} == {204}
    assert (await client.post(url, headers=h)).status_code == 204
    other = await login(client, "kitamura")  # 担当ではないので占有できない
    assert (await client.post(url, headers=other)).status_code == 403
    await client.delete(url, headers=h)
