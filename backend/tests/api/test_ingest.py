"""見積の取り込みの API：原本・出所・受け付け・読み取り・修正・確定・取消・権限。

データベースはテスト全体で共有するので、受け付けた見積は各テストの最後に取り消す。
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from app.docgen import render
from app.domain.loader import load_world
from app.eval.oracle import oracle_answer
from app.ingest import service
from app.ingest.preprocess import preprocess
from app.llm.providers.fake import FakeProvider
from app.llm.service import LLMService
from tests.api.conftest import login

WORLD = load_world()
CASE = "REQ-2026-0525"  # 担当：北村（受け付けた見積は各テストの最後に取り消す）


async def test_seeded_quotes_come_with_originals_and_sources(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    rows = (await client.get("/api/cases/REQ-2026-0512/quotes", headers=h)).json()
    assert [(r["key"], r["status"], r["filename"]) for r in rows] == [
        ("Q-0512-02", "active", "Q-0512-02.pdf"),
        ("Q-0512-01", "active", "Q-0512-01.xlsx"),
        ("Q-0512-03", "active", "Q-0512-03.eml"),
    ]
    ex = (
        await client.get("/api/cases/REQ-2026-0512/quotes/Q-0512-02/extraction", headers=h)
    ).json()
    assert ex["status"] == "active" and ex["can_edit"] is False
    assert ex["document"]["kind"] == "text" and ex["document"]["format"] == "pdf"
    ship = ex["sources"]["shipping.amount"]
    assert (
        "15,000" in ship["quote"] and ship["verified"] is True and ship["where"].startswith("p1 ")
    )
    assert ex["preview"]["total"] == 2_340_000

    view = (await client.get(f"/api/documents/{ex['document']['id']}/view", headers=h)).json()
    assert view["kind"] == "text" and any(s["loc"] == ship["where"] for s in view["segments"])
    f = await client.get(f"/api/documents/{ex['document']['id']}/file", headers=h)
    assert f.status_code == 200 and f.headers["content-type"] == "application/pdf"
    assert f.content.startswith(b"%PDF")


async def test_scanned_original_is_served_as_pages(client: AsyncClient) -> None:
    h = await login(client, "mizuno")
    ex = (
        await client.get("/api/cases/REQ-2026-0536/quotes/Q-0536-02/extraction", headers=h)
    ).json()
    assert ex["document"]["kind"] == "image" and ex["document"]["pages"] == 1
    assert all(s["verified"] is None for s in ex["sources"].values())  # 画像では確かめられない
    page = await client.get(f"/api/documents/{ex['document']['id']}/pages/1", headers=h)
    assert page.status_code == 200 and page.content[:3] == b"\xff\xd8\xff"


def _original(qid: str) -> tuple[str, bytes, dict[str, Any]]:
    case, q = next((c, q) for c in WORLD.cases for q in c.quotes if q.id == qid)
    r = render(WORLD, case, q)
    return r.filename, r.content, oracle_answer(WORLD, case, q, preprocess(r.filename, r.content))


async def _upload(client: AsyncClient, h: dict[str, str], name: str, data: bytes) -> str:
    r = await client.post(
        f"/api/cases/{CASE}/documents", headers=h, files=[("files", (name, data))]
    )
    assert r.status_code == 202, r.text
    (row,) = r.json()
    assert row["status"] == "reading"
    return row["key"]


async def test_without_a_key_the_buyer_fills_it_in_by_hand(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    name, data, _ = _original("Q-0525-02")
    # 同じ原本は二重に入らないので、シードの見積をいったん取り消してから入れる（最後に戻す）
    await client.post(f"/api/cases/{CASE}/quotes/Q-0525-02/cancel", headers=h)
    key = await _upload(client, h, name, data)
    ex = (await client.get(f"/api/cases/{CASE}/quotes/{key}/extraction", headers=h)).json()
    # 記録がなく API キーもないので、空の下書きで人に回る
    assert ex["status"] == "review" and ex["meta"]["source"] == "manual" and ex["can_edit"]
    assert "API キー" in ex["error"]
    assert ex["preview"] == {"ready": False, "reason": "仕入先を選んでください", "total": None,
                             "arrival": None, "findings": []}  # fmt: skip
    r = await client.post(f"/api/cases/{CASE}/quotes/{key}/confirm", headers=h)
    assert r.status_code == 409

    edits = [
        {"path": "supplier_code", "value": "SUP-114"},
        {"path": "lines[0]", "value": {"description": "ニトリル手袋 PF M 100枚/箱", "quantity": 200,
                                       "unit": "箱", "unit_price": 740, "amount": 148000}},
        {"path": "stated_subtotal", "value": 148000},
        {"path": "valid_until", "value": "2026-10-29"},
        {"path": "shipping", "value": {"mode": "included"}},
        {"path": "delivery", "value": {"kind": "arrival", "date": "2026-10-08"}},
        {"path": "requirements", "value": {"size": "base", "powder": "base", "pack": "base"}},
    ]  # fmt: skip
    ex = (
        await client.patch(f"/api/cases/{CASE}/quotes/{key}", headers=h, json={"edits": edits})
    ).json()
    assert ex["preview"]["ready"] is True and ex["preview"]["total"] == 148_000
    assert [e["path"] for e in ex["edits"]] == [e["path"] for e in edits]
    assert ex["issues"] == []  # 直した項目の「要確認」は消える

    ex = (await client.post(f"/api/cases/{CASE}/quotes/{key}/confirm", headers=h)).json()
    assert ex["status"] == "active" and ex["can_edit"] is False
    ev = (await client.get(f"/api/cases/{CASE}/evaluation", headers=h)).json()
    assert key in [q["id"] for q in ev["quotes"]]

    await client.post(f"/api/cases/{CASE}/quotes/{key}/cancel", headers=h)
    ev = (await client.get(f"/api/cases/{CASE}/evaluation", headers=h)).json()
    assert key not in [q["id"] for q in ev["quotes"]]
    await client.post(f"/api/cases/{CASE}/quotes/Q-0525-02/restore", headers=h)


async def test_upload_is_read_by_the_model(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    name, data, answer = _original("Q-0525-01")
    fake = FakeProvider(lambda _r: answer)

    class WithFake(LLMService):
        def __init__(self, settings, store, **kw: Any) -> None:
            super().__init__(settings, store, live=lambda _m: fake)

    monkeypatch.setattr(service, "LLMService", WithFake)
    h = await login(client, "kitamura")
    await client.post(f"/api/cases/{CASE}/quotes/Q-0525-01/cancel", headers=h)  # 最後に戻す
    key = await _upload(client, h, name, data)
    ex = (await client.get(f"/api/cases/{CASE}/quotes/{key}/extraction", headers=h)).json()
    assert ex["status"] == "review" and ex["meta"]["source"] == "live" and ex["error"] is None
    assert ex["issues"] == [] and len(fake.calls) == 1
    assert ex["draft"]["supplier_code"] == "SUP-109"
    assert ex["preview"]["total"] == 156_000
    rows = (await client.get(f"/api/cases/{CASE}/quotes", headers=h)).json()
    assert next(r for r in rows if r["key"] == key)["supplier_name"] == "セーフティワークス株式会社"

    # 同じ原本は二重に入らない。取り消した後に入れ直しても、API は呼ばない（キャッシュ）
    r = await client.post(
        f"/api/cases/{CASE}/documents", headers=h, files=[("files", (name, data))]
    )
    assert r.status_code == 409
    r = await client.post(f"/api/cases/{CASE}/quotes/{key}/cancel", headers=h)
    assert r.json()["status"] == "cancelled"
    key2 = await _upload(client, h, name, data)
    ex2 = (await client.get(f"/api/cases/{CASE}/quotes/{key2}/extraction", headers=h)).json()
    assert ex2["meta"]["source"] == "cache" and len(fake.calls) == 1
    # 同じ原本が入っているあいだは、取り消した方を戻せない
    r = await client.post(f"/api/cases/{CASE}/quotes/{key}/restore", headers=h)
    assert r.status_code == 409
    await client.post(f"/api/cases/{CASE}/quotes/{key2}/cancel", headers=h)
    r = await client.post(f"/api/cases/{CASE}/quotes/{key}/restore", headers=h)
    assert r.json()["status"] == "review"
    await client.post(f"/api/cases/{CASE}/quotes/{key}/cancel", headers=h)
    await client.post(f"/api/cases/{CASE}/quotes/Q-0525-01/restore", headers=h)


async def test_only_the_assigned_buyer_can_change_quotes(client: AsyncClient) -> None:
    other = await login(client, "mizuno")
    name, data, _ = _original("Q-0533-01")
    r = await client.post(
        f"/api/cases/{CASE}/documents", headers=other, files=[("files", (name, data))]
    )
    assert r.status_code == 403
    approver = await login(client, "okada")
    ex = (
        await client.get("/api/cases/REQ-2026-0512/quotes/Q-0512-01/extraction", headers=approver)
    ).json()
    assert ex["can_edit"] is False
    r = await client.post("/api/cases/REQ-2026-0512/quotes/Q-0512-01/cancel", headers=approver)
    assert r.status_code == 403


async def test_bad_edits_are_rejected(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    name, data, _ = _original("Q-0533-01")
    key = await _upload(client, h, name, data)
    bad = [{"path": "supplier_code", "value": "SUP-999"}]
    r = await client.patch(f"/api/cases/{CASE}/quotes/{key}", headers=h, json={"edits": bad})
    assert r.status_code == 422
    bad = [{"path": "lines[5].amount", "value": 1}]
    r = await client.patch(f"/api/cases/{CASE}/quotes/{key}", headers=h, json={"edits": bad})
    assert r.status_code == 422
    await client.post(f"/api/cases/{CASE}/quotes/{key}/cancel", headers=h)


async def test_old_office_files_are_explained(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    key = await _upload(client, h, "見積.xls", b"\xd0\xcf\x11\xe0" + b"\0" * 64)
    ex = (await client.get(f"/api/cases/{CASE}/quotes/{key}/extraction", headers=h)).json()
    assert "旧形式" in ex["error"] and ex["document"]["kind"] == "unsupported"
    await client.post(f"/api/cases/{CASE}/quotes/{key}/cancel", headers=h)
