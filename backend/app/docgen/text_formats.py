"""文字だけの形式：CSV（Shift_JIS）、HTML（Web 見積）、メール本文（日本語・英語）。"""

from __future__ import annotations

import csv
import io
from datetime import datetime, time
from email.message import EmailMessage
from email.utils import format_datetime
from html import escape
from zoneinfo import ZoneInfo

from app.docgen.base import Dates, QuoteView, yen

TOKYO = ZoneInfo("Asia/Tokyo")


def render_csv_sjis(v: QuoteView, dates: Dates) -> bytes:
    """基幹システムから出した CSV。見出しの前に書誌の行があり、CRLF・Shift_JIS（CP932）。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["見積書"])
    w.writerow(["見積番号", v.quote_no])
    w.writerow(["発行日", dates.slash(v.issued_on)])
    if v.valid_text:
        w.writerow(["有効期限", v.valid_text])
    w.writerow(["宛先", f"{v.buyer_company} {v.buyer_section} {v.buyer_person} 様"])
    w.writerow(["発行元", v.supplier_name, v.supplier_tel])
    w.writerow(["件名", v.subject])
    w.writerow(["納入場所", v.delivery_location])
    w.writerow([])
    w.writerow(["No", "品名", "数量", "単位", "単価", "金額", "納期"])
    for n, li in enumerate(v.lines, 1):
        w.writerow(
            [n, li.description, li.quantity, li.unit, li.unit_price, li.amount, v.delivery_text]
        )
    w.writerow([])
    w.writerow(["小計", "", "", "", "", v.stated_subtotal])
    w.writerow(["消費税", "", "", "", "", v.tax])
    w.writerow(["合計", "", "", "", "", v.total])
    for o in v.options:
        w.writerow(["オプション", o.name, o.quantity, o.unit, o.unit_price, o.amount])
    for r in v.remarks:
        w.writerow(["備考", r])
    return buf.getvalue().encode("cp932")


def render_html(v: QuoteView) -> bytes:
    """EC サイトの見積画面を「名前を付けて保存」したもの。ナビやフッタなどの余計な文字も含む。"""
    rows = "\n".join(
        f"<tr><td>{escape(li.description)}</td><td class=n>{yen(li.unit_price)}円</td>"
        f"<td class=n>{li.quantity}</td><td class=n>{yen(li.amount)}円</td></tr>"
        for li in v.lines
    )
    remarks = "".join(f"<li>{escape(r)}</li>" for r in v.remarks)
    valid = f"<dt>有効期限</dt><dd>{escape(v.valid_text)}</dd>" if v.valid_text else ""
    page = f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><title>お見積書 {escape(v.quote_no)} | {escape(v.supplier_name)} Web ショップ</title>
<style>
body{{font-family:sans-serif;color:#222;margin:0}} header,footer{{background:#2d6a4f;color:#fff;padding:12px 24px}}
nav a{{color:#fff;margin-right:16px}} main{{max-width:860px;margin:24px auto;padding:0 16px}}
table{{border-collapse:collapse;width:100%}} td,th{{border:1px solid #ccc;padding:6px 8px}} .n{{text-align:right}}
.sum td{{font-weight:bold}} dl{{display:grid;grid-template-columns:8em 1fr}} .cta{{background:#f4a261;padding:8px 16px}}
</style>
<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments)}}</script>
</head><body>
<header><strong>{escape(v.supplier_name)} Web ショップ</strong>
<nav><a href="#">トップ</a><a href="#">商品一覧</a><a href="#">マイページ</a><a href="#">カート（0）</a></nav></header>
<main>
<p><small>ホーム ＞ マイページ ＞ 見積履歴 ＞ 見積詳細</small></p>
<h1>お見積書</h1>
<dl>
<dt>見積番号</dt><dd>{escape(v.quote_no)}</dd>
<dt>見積日</dt><dd>{escape(v.issued)}</dd>
{valid}
<dt>お客様</dt><dd>{escape(v.buyer_company)} {escape(v.buyer_section)} {escape(v.buyer_person)} 様</dd>
<dt>お届け先</dt><dd>{escape(v.delivery_location)}</dd>
<dt>お届け予定</dt><dd>{escape(v.delivery_text)}</dd>
</dl>
<table>
<thead><tr><th>商品名</th><th>単価（税抜）</th><th>数量</th><th>金額（税抜）</th></tr></thead>
<tbody>
{rows}
<tr class=sum><td colspan=3>小計（税抜）</td><td class=n>{yen(v.stated_subtotal)}円</td></tr>
<tr><td colspan=3>消費税（10%）</td><td class=n>{yen(v.tax)}円</td></tr>
<tr class=sum><td colspan=3>合計（税込）</td><td class=n>{yen(v.total)}円</td></tr>
</tbody></table>
<h2>ご注意</h2><ul>{remarks}</ul>
<p><a class=cta href="#">この見積でカートに入れる</a></p>
<p><small>※在庫状況により、お届け日が前後する場合があります。</small></p>
</main>
<footer><small>&copy; {escape(v.supplier_name)}　{escape(v.supplier_address)}　TEL {escape(v.supplier_tel)}</small></footer>
</body></html>
"""
    return page.encode("utf-8")


def _mail(v: QuoteView, subject: str, body: str) -> bytes:
    msg = EmailMessage()
    sender = v.supplier_name_en if v.language == "en" and v.supplier_name_en else v.supplier_name
    msg["From"] = f"{v.supplier_contact} ({sender}) <{v.supplier_email}>"
    msg["To"] = f"{v.buyer_person} <{v.buyer_email}>"
    msg["Subject"] = subject
    sent = datetime.combine(v.issued_on, time(10, 12), TOKYO)
    msg["Date"] = format_datetime(sent)
    msg["Message-ID"] = f"<{v.quote_no.lower()}@{v.supplier_email.split('@')[1]}>"
    msg.set_content(body, charset="utf-8", cte="8bit")
    return bytes(msg)


def render_mail_ja(v: QuoteView) -> bytes:
    """本文に見積を書いたメール。挨拶や署名の中に数字が混ざる。"""
    items = "\n".join(
        f"■品名：{li.description}\n■数量：{yen(li.quantity)}{li.unit}\n"
        f"■単価：{yen(li.unit_price)}円（税抜）\n■金額：{yen(li.amount)}円（税抜）"
        for li in v.lines
    )
    valid = f"■有効期限：{v.valid_text}\n" if v.valid_text else ""
    remarks = "\n".join(f"※{r}" for r in v.remarks)
    body = f"""{v.buyer_company}
{v.buyer_section} {v.buyer_person} 様

いつも大変お世話になっております。
{v.supplier_name}の{v.supplier_contact}でございます。

先日はお見積りのご依頼をいただき、誠にありがとうございました。
「{v.subject}」の件、下記のとおりお見積り申し上げます。

――――――――――――――――――
見積番号：{v.quote_no}
{items}
■納期：{v.delivery_text}
■納入場所：{v.delivery_location}
{valid}――――――――――――――――――
{remarks}

ご不明な点がございましたら、お気軽にお申し付けください。
何卒よろしくお願い申し上げます。

--
{v.supplier_name}
営業部　{v.supplier_contact}
{v.supplier_address}
TEL：{v.supplier_tel}　Mail：{v.supplier_email}
"""
    return _mail(v, f"【お見積り】{v.subject}（{v.quote_no}）", body)


def render_mail_en(v: QuoteView) -> bytes:
    """外資系販社の英語のメール。通貨と税の扱いは注記で伝える。"""
    items = "\n".join(
        f"- {li.description}\n  Qty: {li.quantity} / Unit price: JPY {yen(li.unit_price)} / Amount: JPY {yen(li.amount)}"
        for li in v.lines
    )
    valid = f"Valid until: {v.valid_text}\n" if v.valid_text else ""
    remarks = "\n".join(f"* {r}" for r in v.remarks)
    name = v.supplier_name_en or v.supplier_name
    body = f"""Dear {v.buyer_family_en}-san,

Thank you for your request for quotation. Please find our quotation below.

Quotation No.: {v.quote_no}
Date: {v.issued}

{items}

Subtotal: JPY {yen(v.stated_subtotal)}
{v.delivery_text}
{valid}
Notes:
{remarks}

Should you have any questions, please do not hesitate to contact me.

Best regards,
{v.supplier_contact}
Sales, {name}
{v.supplier_address}
Tel: {v.supplier_tel}
"""
    return _mail(v, f"Quotation {v.quote_no} / {name}", body)
