"""Word の見積書。挨拶の文章と表からなり、条件の一部は段落の文章にだけ書かれる。"""

from __future__ import annotations

import io
from datetime import datetime

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from app.docgen.base import QuoteView, normalize_zip, yen

FONT = "BIZ UDPゴシック"


def render_docx(v: QuoteView) -> bytes:
    doc = Document()
    core = doc.core_properties
    core.author = v.supplier_name
    core.last_modified_by = v.supplier_name
    core.created = datetime(2026, 1, 1)
    core.modified = datetime(2026, 1, 1)
    core.revision = 1

    style = doc.styles["Normal"]
    style.font.name = FONT  # type: ignore[attr-defined]
    style.font.size = Pt(10.5)  # type: ignore[attr-defined]

    def para(
        text: str = "", *, size: float | None = None, bold: bool = False, align: str | None = None
    ) -> None:
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        if size:
            run.font.size = Pt(size)
        if align == "right":
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif align == "center":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    para(f"見積番号：{v.quote_no}", align="right")
    para(v.issued, align="right")
    para(f"{v.buyer_company}　御中", size=13, bold=True)
    para(f"{v.buyer_section}　{v.buyer_person} 様")
    para(v.supplier_name, bold=True, align="right")
    para(v.supplier_address, size=9, align="right")
    para(f"TEL {v.supplier_tel}　担当 {v.supplier_contact}", size=9, align="right")
    para("御見積書", size=16, bold=True, align="center")
    para(
        "拝啓　時下ますますご清栄のこととお慶び申し上げます。平素は格別のお引き立てを賜り、厚く御礼申し上げます。"
    )
    para(
        f"さて、ご依頼いただきました「{v.subject}」につきまして、下記のとおりお見積り申し上げます。"
        "ご検討のほど、よろしくお願い申し上げます。"
    )
    para("敬具", align="right")
    para("記", align="center")

    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    for cell, h in zip(
        table.rows[0].cells, ["品名", "数量", "単位", "単価（円）", "金額（円）"], strict=True
    ):
        cell.text = h
    for li in v.lines:
        cells = table.add_row().cells
        for cell, val in zip(
            cells,
            [li.description, yen(li.quantity), li.unit, yen(li.unit_price), yen(li.amount)],
            strict=True,
        ):
            cell.text = val
    for k, val in [("小計", v.stated_subtotal), ("消費税（10%）", v.tax), ("合計", v.total)]:
        cells = table.add_row().cells
        cells[3].text = k
        cells[4].text = yen(val)

    if v.options:
        para()
        para("オプション（ご希望の場合）", bold=True)
        for o in v.options:
            para(f"・{o.name}　{yen(o.unit_price)}円 × {o.quantity}{o.unit}")

    para()
    para(f"納入場所：{v.delivery_location}")
    para(f"納期：{v.delivery_text}")
    if v.valid_text:
        para(f"有効期限：{v.valid_text}")
    para()
    # 備考は箇条書きではなく文章でつなぐ（大事な条件が文中に埋もれる）
    if v.remarks:
        para("なお、" + "".join(r if r.endswith("。") else r + "。" for r in v.remarks))
    para("以上", align="right")

    buf = io.BytesIO()
    doc.save(buf)
    return normalize_zip(buf.getvalue())
