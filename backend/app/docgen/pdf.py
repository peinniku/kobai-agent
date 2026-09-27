"""PDF の見積書（文字の PDF）。スキャン画像もこの PDF を画像にして作る。"""

from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Any

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from app.docgen.base import QuoteView

FONT = "BIZUDPGothic"
_FONT_FILE = Path(__file__).parent / "fonts" / "BIZUDPGothic-Regular.ttf"

INK = HexColor("#1b1b1b")
MUTED = HexColor("#555555")
RULE = HexColor("#9a9a9a")
HEAD_BG = HexColor("#e9edf3")


def _register_font() -> None:
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, str(_FONT_FILE)))


def _bold(
    c: Canvas,
    x: float,
    y: float,
    text: str,
    size: float,
    *,
    right: bool = False,
    center: bool = False,
) -> None:
    """太字の代わりに、塗りと細い線で文字を少し太らせる（フォントは Regular だけ持つ）。"""
    t = c.beginText()
    t.setFont(FONT, size)
    t.setTextRenderMode(2)
    w = pdfmetrics.stringWidth(text, FONT, size)
    t.setTextOrigin(x - w if right else x - w / 2 if center else x, y)
    c.setLineWidth(size * 0.035)
    t.textOut(text)
    t.setTextRenderMode(0)  # 文字の描き方は後の文字にも引き継がれるので戻す
    c.drawText(t)


def _text(
    c: Canvas,
    x: float,
    y: float,
    text: str,
    size: float = 9,
    *,
    right: bool = False,
    color: Color = INK,
) -> None:
    c.setFillColor(color)
    c.setFont(FONT, size)
    if right:
        c.drawRightString(x, y, text)
    else:
        c.drawString(x, y, text)
    c.setFillColor(INK)


def _wrap(text: str, size: float, width: float) -> list[str]:
    """和文を幅で折り返す（1 文字ずつ測る）。"""
    out, cur = [], ""
    for ch in text:
        if pdfmetrics.stringWidth(cur + ch, FONT, size) > width:
            out.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


def render_pdf(v: QuoteView, *, stamp: bool = False) -> bytes:
    """A4 縦の見積書（明細が長ければ複数ページ）。stamp=True なら印影を小計の近くに重ねる（スキャン用）。"""
    _register_font()
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A4, invariant=1)
    c.setTitle(f"御見積書 {v.quote_no}")
    c.setAuthor(v.supplier_name)
    W, H = A4
    L, R = 48, W - 48
    c.setStrokeColor(INK)

    def txt(x: float, y: float, s: str, *a: Any, **k: Any) -> None:
        _text(c, x, y, v.t(s), *a, **k)

    def bold(x: float, y: float, s: str, *a: Any, **k: Any) -> None:
        _bold(c, x, y, v.t(s), *a, **k)

    cur = "US$" if v.currency == "USD" else "円"

    # 見出し
    bold(W / 2, H - 70, "御 見 積 書", 20, center=True)
    c.setLineWidth(0.8)
    c.line(W / 2 - 70, H - 76, W / 2 + 70, H - 76)

    # 右上：番号・日付
    txt(R, H - 100, f"見積番号　{v.quote_no}", 9, right=True)
    txt(R, H - 114, f"発行日　{v.issued}", 9, right=True)

    # 宛先
    y = H - 140
    bold(L, y, f"{v.buyer_company}　御中", 13)
    c.setLineWidth(0.6)
    c.line(L, y - 5, L + 250, y - 5)
    txt(L, y - 22, f"{v.buyer_section}　{v.buyer_person} 様", 9)
    txt(L, y - 44, "下記のとおりお見積り申し上げます。", 9)

    # 発行元
    sx = W - 250
    bold(sx, y, v.supplier_name, 11)
    for i, s in enumerate(
        [v.supplier_address, f"TEL {v.supplier_tel}", f"担当：{v.supplier_contact}"]
    ):
        txt(sx, y - 16 - i * 13, s, 8.5, color=MUTED)

    # 条件
    y -= 78
    conds = [("件名", v.subject), ("納入場所", v.delivery_location), ("納期", v.delivery_text)]
    if v.valid_text:
        conds.append(("有効期限", v.valid_text))
    for k, val in conds:
        txt(L, y, k, 9, color=MUTED)
        txt(L + 60, y, val, 9)
        y -= 15

    # 合計（税込）を目立たせる帯
    y -= 8
    c.setFillColor(HEAD_BG)
    c.rect(L, y - 24, 260, 28, stroke=0, fill=1)
    c.setFillColor(INK)
    txt(L + 10, y - 14, "御見積金額（税込）" if v.currency == "JPY" else "御見積金額", 9)
    bold(
        L + 250,
        y - 15,
        v.money(v.total) if v.currency == "USD" else f"¥{v.money(v.total)}-",
        13,
        right=True,
    )

    # 明細の表
    y -= 50
    cols = [L, L + 26, L + 300, L + 350, L + 385, L + 440, R]
    tax_word = f"（{v.tax_label}）" if v.currency == "JPY" else f"（{cur}）"
    heads = ["No.", "品名・仕様", "数量", "単位", f"単価{tax_word}", f"金額{tax_word}"]
    row_h = 20

    def table_head(y: float) -> float:
        c.setFillColor(HEAD_BG)
        c.rect(L, y - row_h + 6, R - L, row_h, stroke=0, fill=1)
        c.setFillColor(INK)
        for i, h in enumerate(heads):
            txt(cols[i] + 4, y - 8, h, 8 if i >= 4 else 8.5)
        c.setLineWidth(0.5)
        c.setStrokeColor(RULE)
        c.line(L, y + 6, R, y + 6)
        return y - row_h

    y = table_head(y)
    page = 1
    for n, li in enumerate(v.lines, 1):
        desc = _wrap(li.description, 8.5, cols[2] - cols[1] - 8)
        h = max(row_h, 12 * len(desc) + 8)
        if y - h < 90:  # 明細が長ければ次のページへ続ける
            c.line(L, y + 6, R, y + 6)
            txt(R, 50, f"{page} / 次ページへ続く", 8, right=True, color=MUTED)
            c.showPage()
            page += 1
            txt(L, H - 60, f"御見積書（続き）　見積番号 {v.quote_no}", 9, color=MUTED)
            y = table_head(H - 90)
        c.line(L, y + 6, R, y + 6)
        txt(cols[0] + 4, y - 8, str(n), 8.5)
        for k, part in enumerate(desc):
            txt(cols[1] + 4, y - 8 - k * 12, part, 8.5)
        txt(cols[3] - 6, y - 8, f"{li.quantity:,}", 8.5, right=True)
        txt(cols[3] + 6, y - 8, li.unit, 8.5)
        txt(cols[5] - 6, y - 8, v.money(li.unit_price, symbol=False), 8.5, right=True)
        txt(cols[6] - 6, y - 8, v.money(li.amount, symbol=False), 8.5, right=True)
        y -= h
    c.line(L, y + 6, R, y + 6)

    # 小計・消費税・合計（「合計」は税込で、本体のみの見積なら送料を含まない）
    subtotal_y = y - 8
    rows: list[tuple[str, int]] = [("小計", v.stated_subtotal)]
    if v.discount:
        rows.append(("出精値引き", -v.discount))
    if not v.tax_included and v.currency == "JPY":
        rows.append(("消費税（10%）", v.tax))
    rows.append(("合計（税込）" if v.currency == "JPY" else "合計", v.total))
    for k, val in rows:
        txt(cols[4] + 4, y - 8, k, 8.5)
        txt(
            cols[6] - 6,
            y - 8,
            v.money(val, symbol=False) if val >= 0 else "-" + v.money(-val, symbol=False),
            8.5,
            right=True,
        )
        c.line(cols[4], y - 14, R, y - 14)
        y -= row_h

    # オプション
    if v.options:
        y -= 10
        txt(L, y, "オプション（ご希望の場合）", 9)
        y -= 16
        for o in v.options:
            txt(L + 10, y, o.name, 8.5)
            txt(
                cols[5] - 6,
                y,
                f"{v.money(o.unit_price)} {cur} × {o.quantity}{o.unit}",
                8.5,
                right=True,
            )
            txt(cols[6] - 6, y, v.money(o.amount, symbol=False), 8.5, right=True)
            y -= 14

    # 備考
    y -= 12
    txt(L, y, "備考", 9)
    c.setStrokeColor(RULE)
    c.rect(
        L,
        y - 8 - 13 * max(1, len(v.remarks)) - 4,
        R - L,
        13 * max(1, len(v.remarks)) + 8,
        stroke=1,
        fill=0,
    )
    y -= 18
    for r in v.remarks:
        txt(L + 8, y, r, 8, color=MUTED)
        y -= 13

    # 宣伝文（値引きではない）
    if v.sales_copy:
        y -= 24
        c.setFillColor(HexColor("#fff4d6"))
        c.rect(L, y - 8, R - L, 24, stroke=0, fill=1)
        c.setFillColor(INK)
        txt(L + 10, y, f"★ {v.sales_copy}", 8.5)

    if stamp and v.stamp:
        _draw_stamp(c, cols[6] - 40, subtotal_y + 4, v.stamp.get("text", "承認"))

    c.showPage()
    c.save()
    return buf.getvalue()


def _draw_stamp(c: Canvas, cx: float, cy: float, text: str) -> None:
    """朱肉の丸印。数字に一部重なる位置に、少し傾けて押す。"""
    red = Color(0.82, 0.12, 0.12, alpha=0.78)
    c.saveState()
    c.translate(cx, cy)
    c.rotate(-8)
    c.setStrokeColor(red)
    c.setFillColor(red)
    c.setLineWidth(2)
    c.circle(0, 0, 22, stroke=1, fill=0)
    c.setLineWidth(0.8)
    c.circle(0, 0, 18.5, stroke=1, fill=0)
    size = 13
    c.setFont(FONT, size)
    w = pdfmetrics.stringWidth(text, FONT, size)
    c.drawString(-w / 2, -size / 2 + 2, text)
    # かすれ：線を何本か白で抜く
    c.setStrokeColor(Color(1, 1, 1, alpha=0.55))
    c.setLineWidth(0.7)
    for k in range(4):
        a = math.radians(25 + k * 37)
        c.line(-22 * math.cos(a), -22 * math.sin(a), 22 * math.cos(a + 0.4), 22 * math.sin(a + 0.4))
    c.restoreState()
