"""異常系（docs/m7_evaluation.md §3.3）：壊れた原本・同じ原本の二重・別の依頼の見積で、黙って間違えない。"""

from __future__ import annotations

from httpx import AsyncClient

from app.ingest.normalize import build_draft
from tests.api.conftest import login

CASE = "REQ-2026-0525"  # 担当：北村


async def _upload(client: AsyncClient, h: dict[str, str], name: str, data: bytes) -> list[dict]:
    r = await client.post(f"/api/cases/{CASE}/documents", files={"files": (name, data)}, headers=h)
    assert r.status_code == 202, r.text
    return r.json()


async def test_broken_or_empty_originals_go_to_a_person(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    for name, data, why in [
        ("empty.pdf", b"", "空のファイルです"),
        ("cut.pdf", b"%PDF-1.7\n1 0 obj << /Type /Catalog", "壊れているか、開けない原本です"),
        ("bad.xlsx", b"PK\x03\x04garbage", "壊れた Office 文書です"),
    ]:
        [row] = await _upload(client, h, name, data)
        ex = (
            await client.get(f"/api/cases/{CASE}/quotes/{row['key']}/extraction", headers=h)
        ).json()
        # 「読み取り中」のまま止まらず、人の入力に回る（理由が出る）
        assert ex["status"] == "review", name
        assert why in (ex.get("error") or ""), (name, ex.get("error"))
        await client.post(f"/api/cases/{CASE}/quotes/{row['key']}/cancel", headers=h)


async def test_the_same_original_is_not_counted_twice(client: AsyncClient) -> None:
    h = await login(client, "kitamura")
    data = "品名,数量,単価\nニトリル手袋,200,740\n".encode()
    [row] = await _upload(client, h, "uni.csv", data)
    r = await client.post(
        f"/api/cases/{CASE}/documents", files={"files": ("uni-copy.csv", data)}, headers=h
    )
    assert r.status_code == 409 and row["key"] in r.json()["detail"]
    await client.post(f"/api/cases/{CASE}/quotes/{row['key']}/cancel", headers=h)
    # 取り消した後なら、同じ原本をもう一度入れられる
    [again] = await _upload(client, h, "uni.csv", data)
    await client.post(f"/api/cases/{CASE}/quotes/{again['key']}/cancel", headers=h)


def _raw(quantity: int, moq: int | None = None) -> dict:
    f = lambda v, q: {"found": True, "value": v, "quote": q}  # noqa: E731
    raw = {
        "supplier_name": f("ユニ保安用品株式会社", "ユニ保安用品株式会社"),
        "lines": [{"description": f("ニトリル手袋", "ニトリル手袋"), "quantity": f(quantity, str(quantity)),
                   "unit_price": f(740, "740"), "amount": f(740 * quantity, str(740 * quantity))}],
    }  # fmt: skip
    if moq:
        raw["min_order_qty"] = f(moq, str(moq))
    return raw


def test_a_quote_for_another_request_is_flagged() -> None:
    def kinds(quantity: int, moq: int | None = None) -> set[str]:
        d = build_draft(_raw(quantity, moq), document_text=None, request_unit="箱", requirement_ids=[],
                        suppliers=[], request_quantity=200)  # fmt: skip
        return {i.kind for i in d.issues}

    assert "quantity" in kinds(50)  # 依頼は 200 箱、見積は 50 箱：別の依頼の見積かもしれない
    assert "quantity" not in kinds(200)
    assert "quantity" not in kinds(300, moq=300)  # 最小発注数量のため多い（R-B5 で扱う）
