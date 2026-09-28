"""見積原本の生成器：どの形式にも共通する材料。

案件 YAML の見積（正解の値）と document ヒント（見た目・わな）から、形式に依らない
「見積書に載せる内容」（QuoteView）を作る。各形式の renderer はこれを描くだけ。

日付はすべて Dates を通して文字にする。デモの日付へ写すときは、写す前後の文字列の
対応を記録しておき、記録済みの抽出結果（replay）も同じ対応で書き換える。
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time
from email.utils import format_datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.domain.loader import World
from app.domain.schema import CaseFile, Quote, Supplier

GENERATOR_VERSION = "1"

# 固定の日時（原本のメタデータに入れる）。同じ YAML から毎回同じバイト列を作るため
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)

MEDIA_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "csv": "text/csv",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "html": "text/html",
    "eml": "message/rfc822",
}

EXTENSIONS = {
    "xlsx": "xlsx",
    "pdf": "pdf",
    "scan_jpg": "jpg",
    "scan_pdf": "pdf",
    "csv_sjis": "csv",
    "docx": "docx",
    "html": "html",
    "mail_body": "eml",
    "mail_body_en": "eml",
}

# 見積書のレターヘッドにだけ使う架空の所在地（判定には使わない）
LETTERHEADS: dict[str, tuple[str, str]] = {
    "SUP-101": ("〒220-0012 神奈川県横浜市西区みなとみらい 4-6-2", "045-000-1101"),
    "SUP-102": ("〒105-0014 東京都港区芝 2-11-8 芝ゲートビル 5F", "03-0000-1102"),
    "SUP-103": ("〒231-0023 神奈川県横浜市中区山下町 88", "045-000-1103"),
    "SUP-104": ("〒420-0858 静岡県静岡市葵区伝馬町 9-3", "054-000-1104"),
    "SUP-105": ("〒101-0047 東京都千代田区内神田 1-4-10", "03-0000-1105"),
    "SUP-106": ("〒422-8067 静岡県静岡市駿河区南町 14-25", "054-000-1106"),
    "SUP-107": ("〒424-0806 静岡県静岡市清水区辻 2-7-1", "054-000-1107"),
    "SUP-108": ("〒577-0011 大阪府東大阪市荒本北 1-2-3", "06-0000-1108"),
    "SUP-109": ("〒210-0007 神奈川県川崎市川崎区駅前本町 3-1", "044-000-1109"),
    "SUP-110": ("Level 12, 1-1-1 Shibaura, Minato-ku, Tokyo 105-0023", "+81-3-0000-1110"),
    "SUP-111": ("〒330-0854 埼玉県さいたま市大宮区桜木町 2-3-5", "048-000-1111"),
    "SUP-113": ("〒231-0861 神奈川県横浜市中区元町 3-120", "045-000-1113"),
    "SUP-114": ("〒440-0888 愛知県豊橋市駅前大通 2-8", "0532-00-1114"),
    "SUP-115": ("〒150-0002 東京都渋谷区渋谷 3-6-2", "03-0000-1115"),
}

_EN_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class Dates:
    """日付を原本の文字にする。

    shift を与えると写した日付で書き、写す前の文字列 → 写した後の文字列の対応を
    substitutions に残す（短い表記の衝突を避けるため、置き換えは長い順に行う）。
    """

    def __init__(self, shift: Callable[[date], date] | None = None, year_hint: int = 2026) -> None:
        self.shift = shift
        self.year_hint = year_hint
        self.era = False  # True なら和暦（令和）で書く
        self.substitutions: dict[str, str] = {}

    def _emit(self, d: date, fmt: Callable[[date], str]) -> str:
        if self.shift is None:
            return fmt(d)
        before, after = fmt(d), fmt(self.shift(d))
        if before != after:
            self.substitutions[before] = after
        return after

    def ja(self, d: date) -> str:
        if self.era:
            return self._emit(d, lambda x: f"令和{x.year - 2018}年{x.month}月{x.day}日")
        return self._emit(d, lambda x: f"{x.year}年{x.month}月{x.day}日")

    def ja_md(self, d: date) -> str:
        return self._emit(d, lambda x: f"{x.month}月{x.day}日")

    def slash(self, d: date) -> str:
        return self._emit(d, lambda x: f"{x.year}/{x.month:02d}/{x.day:02d}")

    def mail_header(self, d: date) -> str:
        """メールの Date ヘッダ（送信は発行日の 10:12、東京）。"""

        def fmt(x: date) -> str:
            return format_datetime(datetime.combine(x, time(10, 12), ZoneInfo("Asia/Tokyo")))

        return self._emit(d, fmt)

    def en(self, d: date) -> str:
        return self._emit(d, lambda x: f"{_EN_MONTHS[x.month - 1]} {x.day}, {x.year}")

    _JA = re.compile(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日")
    _EN = re.compile(r"\b(" + "|".join(_EN_MONTHS) + r") (\d{1,2}), (\d{4})\b")

    def text(self, s: str) -> str:
        """YAML に文字で書かれた日付（備考など）も写す。写さないときはそのまま。"""
        if self.shift is None:
            return s

        def ja(m: re.Match[str]) -> str:
            y = int(m.group(1)) if m.group(1) else self.year_hint
            d = date(y, int(m.group(2)), int(m.group(3)))
            return self.ja(d) if m.group(1) else self.ja_md(d)

        def en(m: re.Match[str]) -> str:
            return self.en(date(int(m.group(3)), _EN_MONTHS.index(m.group(1)) + 1, int(m.group(2))))

        return self._EN.sub(en, self._JA.sub(ja, s))


_KANA = dict(
    zip(
        "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
        "がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ",
        [
            "a",
            "i",
            "u",
            "e",
            "o",
            "ka",
            "ki",
            "ku",
            "ke",
            "ko",
            "sa",
            "shi",
            "su",
            "se",
            "so",
            "ta",
            "chi",
            "tsu",
            "te",
            "to",
            "na",
            "ni",
            "nu",
            "ne",
            "no",
            "ha",
            "hi",
            "fu",
            "he",
            "ho",
            "ma",
            "mi",
            "mu",
            "me",
            "mo",
            "ya",
            "yu",
            "yo",
            "ra",
            "ri",
            "ru",
            "re",
            "ro",
            "wa",
            "o",
            "n",
            "ga",
            "gi",
            "gu",
            "ge",
            "go",
            "za",
            "ji",
            "zu",
            "ze",
            "zo",
            "da",
            "ji",
            "zu",
            "de",
            "do",
            "ba",
            "bi",
            "bu",
            "be",
            "bo",
            "pa",
            "pi",
            "pu",
            "pe",
            "po",
        ],
        strict=True,
    )
)
_YOON = {"ゃ": "a", "ゅ": "u", "ょ": "o"}


def romaji(kana: str) -> str:
    """ひらがなの名前をヘボン式のローマ字にする（英文メールの宛名用。長音の記号は付けない）。"""
    out: list[str] = []
    sokuon = False
    for ch in kana:
        if ch == "っ":
            sokuon = True
            continue
        if ch in _YOON and out:
            prev = out.pop()
            out.append(
                (prev[:-1] if prev.endswith(("shi", "chi", "ji")) else prev[:-1] + "y") + _YOON[ch]
            )
            continue
        r = _KANA.get(ch, ch)
        if sokuon:
            r = ("t" if r.startswith("ch") else r[0]) + r
            sokuon = False
        out.append(r)
    return "".join(out).capitalize()


def yen(n: int) -> str:
    return f"{n:,}"


@dataclass(frozen=True)
class Line:
    description: str
    quantity: int
    unit: str
    unit_price: int
    amount: int


@dataclass(frozen=True)
class Option:
    name: str
    unit_price: int
    quantity: int
    unit: str

    @property
    def amount(self) -> int:
        return self.unit_price * self.quantity


@dataclass
class QuoteView:
    """形式に依らない「見積書に載せる内容」。値はすべて見積書に書かれる文字どおり。"""

    quote_id: str
    format: str
    language: str
    quote_no: str
    issued: str  # 日付は Dates で文字にしたもの
    issued_on: date
    mail_date: str  # メールの Date ヘッダ
    valid_text: str | None
    delivery_text: str
    buyer_company: str
    buyer_section: str
    buyer_person: str
    buyer_family_en: str
    buyer_email: str
    subject: str
    delivery_location: str
    supplier_name: str
    supplier_name_en: str | None
    supplier_address: str
    supplier_tel: str
    supplier_contact: str
    supplier_email: str
    lines: list[Line]
    stated_subtotal: int
    tax: int
    total: int
    options: list[Option]
    remarks: list[str]
    sales_copy: str | None
    stamp: dict[str, Any] | None
    discount: int = 0
    # 異常系の原本のための見せ方（docs/m3_ingest.md §2.3）
    tax_included: bool = False  # 金額を税込でだけ書く
    currency: str = "JPY"
    fullwidth: bool = False  # 数字を全角で書く
    conditions_sheet: bool = False  # Excel：条件を別シートに置く
    scan_quality: str = "normal"  # スキャン：normal / poor
    substitutions: dict[str, str] = field(default_factory=dict)

    @property
    def tax_label(self) -> str:
        return "税込" if self.tax_included else "税抜"

    def t(self, s: str) -> str:
        """原本に書く文字。全角の指定があれば数字と記号を全角にする。"""
        return s.translate(_FULLWIDTH) if self.fullwidth else s

    def money(self, n: int, *, symbol: bool = True) -> str:
        """金額の書き方。表の中では見出しに通貨を書くので、記号を省く（symbol=False）。"""
        if self.currency == "USD":
            return self.t(f"{'US$' if symbol else ''}{n:,}.00")
        return self.t(f"{n:,}")


_FULLWIDTH = str.maketrans("0123456789,.-/%", "０１２３４５６７８９，．－／％")
_SHIPPING_WORDS = re.compile(r"送料|配送料|運賃|shipping", re.IGNORECASE)
_VALIDITY_WORDS = re.compile(r"有効期限|valid", re.IGNORECASE)


def build_view(world: World, case: CaseFile, quote: Quote, dates: Dates) -> QuoteView:
    supplier: Supplier = world.supplier(quote.supplier)
    hints: dict[str, Any] = quote.document.model_dump() if quote.document else {}
    language = hints.get("language", "ja")
    en = language == "en"
    buyer = next(u for u in world.company.users if u.login == case.buyer)
    unit = hints.get("unit") or case.request.unit
    dates.year_hint = quote.issued_on.year
    dates.era = hints.get("date_style") == "wareki"
    # 税込でだけ書く見積：正解（税抜）に 1.1 を掛けた値を書く（正解は割り切れる値にしておく）
    tax_included = hints.get("tax_display") == "included"

    def shown(n: int) -> int:
        return n * 11 // 10 if tax_included else n

    lines = [
        Line(li.description, li.quantity, unit, shown(li.unit_price), shown(li.amount))
        for li in quote.lines
    ]
    options = (
        []
        if hints.get("options_in_text")
        else [Option(o.name, shown(o.unit_price), o.quantity, unit) for o in quote.options]
    )
    remarks = [dates.text(r) for r in hints.get("remarks", [])]
    if "warranty_text" in hints:
        remarks.insert(0, ("Warranty: " if en else "保証：") + hints["warranty_text"])

    # 送料：備考や本文で触れていなければ、形に合わせた既定の一文を足す（記載なしのときは何も書かない）
    sh = quote.shipping
    if not any(_SHIPPING_WORDS.search(r) for r in remarks):
        if sh.mode == "included":
            remarks.append("Shipping: included" if en else "送料込み")
        elif sh.mode == "separate":
            remarks.append(
                f"Shipping: JPY {yen(sh.amount)}" if en else f"送料 {yen(sh.amount)}円（税抜）"
            )
        elif sh.mode == "free_over":
            remarks.append(
                f"Free shipping on orders of JPY {yen(sh.threshold)} or more"
                if en
                else f"{yen(sh.threshold)}円以上のご注文で送料無料"
            )

    # 有効期限：備考で触れていれば（「30 日間有効」など）欄には書かない
    valid_text = None
    vu = quote.valid_until
    if vu is not None and not any(_VALIDITY_WORDS.search(r) for r in remarks):
        valid_text = dates.en(vu) if en else dates.ja(vu)

    if "delivery_text" in hints:
        delivery_text = dates.text(hints["delivery_text"])
    else:
        dv = quote.delivery
        if dv.kind == "arrival":
            delivery_text = (
                f"Delivered by {dates.en(dv.date)}" if en else f"{dates.ja(dv.date)} 貴社着"
            )
        elif dv.kind == "shipment":
            delivery_text = f"Ships on {dates.en(dv.date)}" if en else f"{dates.ja(dv.date)} 出荷"
        else:
            delivery_text = dv.text or ("To be advised" if en else "別途ご相談")

    subtotal = shown(quote.stated_subtotal)
    discount = shown(quote.discount)
    tax = 0 if tax_included else (subtotal - discount) // 10
    issued = dates.en(quote.issued_on) if en else dates.ja(quote.issued_on)
    address, tel = LETTERHEADS[supplier.code]
    return QuoteView(
        quote_id=quote.id,
        format=quote.format,
        language=language,
        quote_no=quote.quote_no,
        issued=issued,
        issued_on=quote.issued_on,
        mail_date=dates.mail_header(quote.issued_on),
        valid_text=valid_text,
        delivery_text=delivery_text,
        buyer_company=world.company.company.name,
        buyer_section="購買課",
        buyer_person=buyer.name,
        buyer_family_en=romaji(buyer.kana.split()[0]),
        buyer_email=f"{buyer.login}@{world.company.company.email_domain}",
        subject=case.title,
        delivery_location=case.request.delivery_location,
        supplier_name=supplier.name,
        supplier_name_en=supplier.name_en,
        supplier_address=address,
        supplier_tel=tel,
        supplier_contact=supplier.contact.name,
        supplier_email=supplier.contact.email,
        lines=lines,
        stated_subtotal=subtotal,
        tax=tax,
        total=subtotal - discount + tax,
        options=options,
        remarks=remarks,
        sales_copy=dates.text(hints["sales_copy"]) if "sales_copy" in hints else None,
        stamp=hints.get("stamp"),
        discount=discount,
        tax_included=tax_included,
        currency=hints.get("currency", "JPY"),
        fullwidth=bool(hints.get("fullwidth")),
        conditions_sheet=bool(hints.get("conditions_sheet")),
        scan_quality=hints.get("scan_quality", "normal"),
    )


_CORE_TIME = re.compile(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:)")


def normalize_zip(data: bytes) -> bytes:
    """Office 文書（zip）の中の日時を固定して、同じ内容なら同じバイト列にする。"""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            fixed = zipfile.ZipInfo(info.filename, date_time=FIXED_ZIP_TIME)
            fixed.compress_type = zipfile.ZIP_DEFLATED
            fixed.external_attr = info.external_attr
            data = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                # 保存した時刻が書き込まれるので、固定の時刻に置き換える
                data = _CORE_TIME.sub(rb"\g<1>2026-01-01T00:00:00Z\g<2>", data)
            dst.writestr(fixed, data)
    return out.getvalue()
