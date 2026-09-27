"""Excel の見積書。社内の帳票をそのまま Excel にしたような、結合セルの多い形。"""

from __future__ import annotations

import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from app.docgen.base import QuoteView, normalize_zip

FONT = "BIZ UDPゴシック"
THIN = Side(style="thin", color="999999")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill("solid", fgColor="E9EDF3")
YEN = "#,##0"


def render_xlsx(v: QuoteView) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "御見積書"
    wb.properties.creator = v.supplier_name
    wb.properties.created = datetime(2026, 1, 1)
    wb.properties.modified = datetime(2026, 1, 1)
    wb.properties.lastModifiedBy = v.supplier_name

    for col, width in zip("ABCDEFGH", [5, 34, 8, 6, 12, 14, 4, 22], strict=True):
        ws.column_dimensions[col].width = width

    def put(
        ref: str,
        value: object,
        *,
        size: float = 10,
        bold: bool = False,
        fmt: str | None = None,
        align: str | None = None,
        fill: PatternFill | None = None,
        border: bool = False,
    ) -> None:
        cell = ws[ref]
        cell.value = value  # type: ignore[assignment]
        cell.font = Font(name=FONT, size=size, bold=bold)
        if fmt:
            cell.number_format = fmt
        if align:
            cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=True)
        if fill:
            cell.fill = fill
        if border:
            cell.border = BOX

    ws.merge_cells("A1:H1")
    put("A1", "御　見　積　書", size=18, bold=True, align="center")
    ws.row_dimensions[1].height = 34

    put("F3", "見積番号", align="right")
    put("H3", v.quote_no)
    put("F4", "発行日", align="right")
    put("H4", v.issued)

    ws.merge_cells("A3:D3")
    put("A3", f"{v.buyer_company}　御中", size=13, bold=True)
    put("A4", f"{v.buyer_section}　{v.buyer_person} 様")
    put("A6", "下記のとおりお見積り申し上げます。")

    put("F6", v.supplier_name, bold=True)
    put("F7", v.supplier_address, size=9)
    put("F8", f"TEL {v.supplier_tel}　担当：{v.supplier_contact}", size=9)

    row = 8
    # 取引条件：別シートに置く指定があれば、表紙には件名と納入場所だけ
    terms = [("納期", v.delivery_text)] + ([("有効期限", v.valid_text)] if v.valid_text else [])
    conds = [("件名", v.subject), ("納入場所", v.delivery_location)]
    if v.conditions_sheet:
        conds.append(("取引条件", "別紙「取引条件」シートのとおり"))
    else:
        conds += terms
    for k, val in conds:
        put(f"A{row}", k)
        ws.merge_cells(f"B{row}:D{row}")
        put(f"B{row}", val)
        row += 1

    row += 1
    put(f"A{row}", "御見積金額（税込）", bold=True)
    ws.merge_cells(f"A{row}:B{row}")
    put(f"C{row}", v.total, size=13, bold=True, fmt='"¥"#,##0"-"')
    ws.merge_cells(f"C{row}:E{row}")

    row += 2
    heads = [
        "No.",
        "品名・仕様",
        "数量",
        "単位",
        f"単価（{v.tax_label}）",
        f"金額（{v.tax_label}）",
    ]
    for col, h in zip("ABCDEF", heads, strict=True):
        put(f"{col}{row}", h, bold=True, align="center", fill=HEAD, border=True)
    for n, li in enumerate(v.lines, 1):
        row += 1
        put(f"A{row}", n, align="center", border=True)
        put(f"B{row}", li.description, align="left", border=True)
        put(f"C{row}", li.quantity, fmt=YEN, border=True)
        put(f"D{row}", li.unit, align="center", border=True)
        put(f"E{row}", li.unit_price, fmt=YEN, border=True)
        # 金額は書かれた値のまま（数式にしない。誤記の再現も値でできるように）
        put(f"F{row}", li.amount, fmt=YEN, border=True)
        ws.row_dimensions[row].height = 30 if len(li.description) > 24 else 18

    totals: list[tuple[str, int]] = [("小計", v.stated_subtotal)]
    if v.discount:
        totals.append(("出精値引き", -v.discount))
    if not v.tax_included:
        totals.append(("消費税（10%）", v.tax))
    totals.append(("合計（税込）", v.total))
    for k, val in totals:
        row += 1
        put(f"E{row}", k, align="center", fill=HEAD, border=True)
        put(f"F{row}", val, fmt=YEN, border=True)

    if v.options:
        row += 2
        put(f"A{row}", "オプション（ご希望の場合）", bold=True)
        for o in v.options:
            row += 1
            put(f"B{row}", o.name, border=True)
            put(f"C{row}", o.quantity, fmt=YEN, border=True)
            put(f"D{row}", o.unit, align="center", border=True)
            put(f"E{row}", o.unit_price, fmt=YEN, border=True)
            put(f"F{row}", o.amount, fmt=YEN, border=True)

    if v.conditions_sheet:
        cs = wb.create_sheet("取引条件")
        cs.column_dimensions["A"].width = 12
        cs.column_dimensions["B"].width = 60
        for i, (k, val) in enumerate([*terms, *(("備考", r) for r in v.remarks)], 1):
            cs[f"A{i}"] = k
            cs[f"B{i}"] = val
            cs[f"A{i}"].font = cs[f"B{i}"].font = Font(name=FONT, size=10)
    else:
        row += 2
        put(f"A{row}", "備考", bold=True)
        for r in v.remarks or [""]:
            row += 1
            ws.merge_cells(f"A{row}:F{row}")
            put(f"A{row}", r, size=9)

    if v.sales_copy:
        row += 2
        ws.merge_cells(f"A{row}:F{row}")
        put(f"A{row}", f"★ {v.sales_copy}", size=9, fill=PatternFill("solid", fgColor="FFF4D6"))

    ws.print_area = f"A1:H{row}"
    buf = io.BytesIO()
    wb.save(buf)
    return normalize_zip(buf.getvalue())
