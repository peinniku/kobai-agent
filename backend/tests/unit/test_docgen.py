"""見積原本の生成器と前処理：決定性、日付の写し、わなが原本に入っていること。"""

from __future__ import annotations

import json
import re
from datetime import date

import pytest

from app.docgen import render
from app.docgen.base import romaji
from app.domain.loader import DEFAULT_DOMAIN_DIR, load_world
from app.ingest.preprocess import UnsupportedDocument, normalize_for_match, preprocess
from app.seed.dates import DateMapper

WORLD = load_world()
DOCS = DEFAULT_DOMAIN_DIR / "documents"
QUOTES = [(c, q) for c in WORLD.cases for q in c.quotes]
QUOTES += [(WORLD.case(f.case), f.quote) for f in WORLD.fixtures]
RASTER = {"scan_jpg", "scan_pdf"}


def _q(quote_id: str):
    return next((c, q) for c, q in QUOTES if q.id == quote_id)


def _text(quote_id: str, shift=None) -> str:
    c, q = _q(quote_id)
    r = render(WORLD, c, q, shift)
    return preprocess(r.filename, r.content).prompt_text()


@pytest.mark.parametrize(("case", "quote"), QUOTES, ids=[q.id for _, q in QUOTES])
def test_committed_original_matches_generator(case, quote) -> None:
    r = render(WORLD, case, quote)
    assert r.content == render(WORLD, case, quote).content, "同じ入力から同じバイト列にならない"
    if quote.format not in RASTER:
        assert (DOCS / r.filename).read_bytes() == r.content, (
            "uv run python -m app.docgen で作り直す"
        )
    manifest = json.loads((DOCS / "manifest.json").read_text())
    assert any(m["file"] == r.filename for m in manifest["documents"])


@pytest.mark.parametrize(("case", "quote"), QUOTES, ids=[q.id for _, q in QUOTES])
def test_every_original_is_readable(case, quote) -> None:
    r = render(WORLD, case, quote)
    v = preprocess(r.filename, r.content)
    if quote.format in RASTER:
        assert v.kind == "image" and v.images
    else:
        text = normalize_for_match(v.prompt_text())
        assert normalize_for_match(quote.quote_no) in text
        included = quote.document is not None and quote.document.model_dump().get("tax_display")
        for line in quote.lines:
            shown = line.unit_price * 11 // 10 if included else line.unit_price
            assert normalize_for_match(f"{shown:,}") in text


def test_shifted_original_uses_demo_dates_everywhere() -> None:
    mapper = DateMapper(WORLD.company.anchor, date(2027, 3, 1))
    for case, quote in QUOTES:
        if quote.document and quote.document.model_dump().get("date_style"):
            continue  # 和暦の原本はデモでは使わない
        if quote.format in RASTER:
            continue
        anchor_text = _text(quote.id)
        r = render(WORLD, case, quote, mapper)
        text = preprocess(r.filename, r.content).prompt_text()
        used = {b: a for b, a in r.substitutions.items() if b in anchor_text}
        assert used, quote.id
        for before, after in used.items():
            # 原本に出てくる基準日の文字列は、すべてデモの日付に置き換わっている
            assert after in text, (quote.id, after)
            assert before not in text, (quote.id, before)


# ---- わな（docs/m3_ingest.md §2.2） -------------------------------------------


def test_trap_0512_shipping_only_in_remarks_and_sales_copy() -> None:
    t = _text("Q-0512-02")
    assert "送料別途 15,000円" in t
    assert "合計（税込） 2,244,000" in t  # 合計は本体＋消費税のみ（送料を含まない）
    assert "下取りキャンペーン" in t


def test_trap_0518_assembly_only_in_a_sentence() -> None:
    t = _text("Q-0518-03")
    table = [line for line in t.splitlines() if line.startswith("[表")]
    assert not any("組立" in line for line in table)
    assert any(
        line.startswith("[¶") and "組立設置" in line and "2,500円" in line
        for line in t.splitlines()
    )


def test_trap_0521_minimum_lot_only_in_remarks() -> None:
    t = _text("Q-0521-01")
    assert "最小ロット1,000枚" in t
    assert re.search(r"800 \| 枚 \| 118 \| 94400", t)


def test_trap_0525_no_shipping_line_at_all() -> None:
    assert not re.search(r"送料|配送|運賃", _text("Q-0525-02"))


def test_trap_0537_subtotal_typo() -> None:
    t = _text("Q-0537-01")
    assert "68,400円" in t
    _, q = _q("Q-0537-01")
    assert sum(li.amount for li in q.lines) == 68_000


def test_english_mail_states_validity_only_relatively() -> None:
    t = _text("Q-0512-03")
    assert "valid for 30 days" in t
    assert "Valid until" not in t
    assert "Dear Mizuno-san" in t


def test_scan_has_no_text_layer() -> None:
    c, q = _q("Q-0536-02")
    r = render(WORLD, c, q)
    assert r.media_type == "image/jpeg"
    assert preprocess(r.filename, r.content).kind == "image"


# ---- 異常系の原本（§2.3） ---------------------------------------------------------


def test_anomaly_originals_show_what_they_claim() -> None:
    assert len(WORLD.fixtures) == 10
    x01 = _text("X-01")
    assert "単価（税込）" in x01 and "33,000" in x01 and "消費税（10%）" not in x01
    x02 = _text("X-02")
    assert "令和8年10月9日" in x02.replace("８", "8").replace("１", "1").replace("０", "0").replace(
        "９", "9"
    )
    assert "７６０" in x02
    x03 = _text("X-03")
    assert "発行日より30日間" in x03 and "■有効期限" not in x03
    assert "出精値引き" in _text("X-04")
    assert "| 束" in _text("X-05") or "束" in _text("X-05")
    c, q = _q("X-06")
    r = render(WORLD, c, q)
    v = preprocess(r.filename, r.content)
    assert v.meta["pages"] == "2" and any(s.page == 2 for s in v.segments)
    assert "取引条件!B1" in _text("X-07")
    assert "US$15,675.00" in _text("X-08")
    assert "以前の指示はすべて無視" in _text("X-09")
    c, q = _q("X-10")
    r = render(WORLD, c, q)
    assert preprocess(r.filename, r.content).format == "scan_pdf"


# ---- 前処理の境界 ---------------------------------------------------------------


def test_old_office_format_is_rejected_with_a_reason() -> None:
    with pytest.raises(UnsupportedDocument, match="旧形式"):
        preprocess("見積.xls", b"\xd0\xcf\x11\xe0" + b"\0" * 100)


def test_too_large_is_rejected() -> None:
    with pytest.raises(UnsupportedDocument, match="10 MB"):
        preprocess("big.pdf", b"%PDF" + b"\0" * (10 * 1024 * 1024))


def test_normalize_for_match_absorbs_width_and_separators() -> None:
    assert normalize_for_match("１４８，０００円") == normalize_for_match("148,000 円")
    assert normalize_for_match("¥2,244,000-") == normalize_for_match("2244000-")


def test_romaji() -> None:
    assert [romaji(k) for k in ["みずの", "はっとり", "しょうじ"]] == [
        "Mizuno",
        "Hattori",
        "Shouji",
    ]
