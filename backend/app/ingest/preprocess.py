"""前処理：原本を「位置付きのテキスト」か画像に直す（docs/m3_ingest.md §3）。

LLM にはできるだけテキストを渡す。画像より安く、引用が原本に実在するかをコードで
確かめられるため。スキャン（文字の層がない PDF・画像）だけは画像のまま渡す。
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from typing import Literal

PREPROCESS_VERSION = "1"
MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 20
MAX_IMAGE_SIDE = 2000

DetectedFormat = Literal["xlsx", "pdf", "scan_pdf", "image", "csv", "docx", "html", "eml"]


class UnsupportedDocument(Exception):
    """読めない形式・大きすぎる原本。人に回す。"""


@dataclass(frozen=True)
class Segment:
    """位置付きのテキストの 1 片。"""

    loc: str  # 例：「御見積書!F21」「p1 L23」「R12」「¶5」「表1 R2」「L14」
    text: str
    page: int | None = None
    # PDF の行の位置（ページに対する 0〜1 の割合：x0, top, x1, bottom）。画面のハイライト用
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class DocumentView:
    format: DetectedFormat
    kind: Literal["text", "image"]
    segments: list[Segment] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)  # JPEG（スキャンのみ）
    meta: dict[str, str] = field(default_factory=dict)

    def plain_text(self) -> str:
        """位置を付けない本文（引用の照合用。行をまたぐ引用も見つかるよう、行を続けてつなぐ）。"""
        return "\n".join(s.text for s in self.segments)

    def prompt_text(self) -> str:
        """LLM に渡す形：1 行 1 片、先頭に位置。"""
        return "\n".join(f"[{s.loc}] {s.text}" for s in self.segments)


# ---- 形式の判定 ---------------------------------------------------------------


def detect(filename: str, data: bytes) -> DetectedFormat:
    name = filename.lower()
    if data.startswith(b"%PDF"):
        return "pdf"
    if data[:3] == b"\xff\xd8\xff" or data.startswith(b"\x89PNG"):
        return "image"
    if data.startswith(b"PK"):
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except zipfile.BadZipFile as e:
            raise UnsupportedDocument("壊れた Office 文書です") from e
        if any(n.startswith("xl/") for n in names):
            return "xlsx"
        if any(n.startswith("word/") for n in names):
            return "docx"
        raise UnsupportedDocument("読めない Office 文書です")
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise UnsupportedDocument(
            "旧形式の Office 文書（.xls / .doc）は読めません。新しい形式で保存し直してください"
        )
    if name.endswith(".eml") or re.match(
        rb"(?im)^(from|received|message-id|subject):", data[:2000]
    ):
        return "eml"
    if name.endswith((".html", ".htm")) or re.search(rb"(?i)<html|<!doctype html", data[:2000]):
        return "html"
    if name.endswith(".csv"):
        return "csv"
    raise UnsupportedDocument("この形式の原本はまだ読めません")


def preprocess(filename: str, data: bytes) -> DocumentView:
    """原本を AI に渡せる形にする。読めないものは UnsupportedDocument（人の入力に回す）。
    壊れた原本で別の例外が出ても、読み取り中のまま止まらないよう UnsupportedDocument に包む。"""
    if not data:
        raise UnsupportedDocument("空のファイルです")
    if len(data) > MAX_BYTES:
        raise UnsupportedDocument("10 MB を超える原本は読めません")
    fmt = detect(filename, data)
    try:
        return _dispatch(fmt, data)
    except UnsupportedDocument:
        raise
    except Exception as e:
        raise UnsupportedDocument(f"壊れているか、開けない原本です（{type(e).__name__}）") from e


def _dispatch(fmt: str, data: bytes) -> DocumentView:
    match fmt:
        case "xlsx":
            return _xlsx(data)
        case "pdf":
            return _pdf(data)
        case "image":
            return DocumentView("image", "image", images=[_jpeg(data)])
        case "csv":
            return _csv(data)
        case "docx":
            return _docx(data)
        case "html":
            return _html(data.decode(_charset_of_html(data), errors="replace"))
        case "eml":
            return _eml(data)
        case "scan_pdf":  # detect() は返さない（_pdf が文字の層の有無で決める）
            raise AssertionError
    raise UnsupportedDocument("この形式の原本はまだ読めません")


# ---- Excel --------------------------------------------------------------------


def _cell_text(value: object, number_format: str) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int | float):
        if "#,##0" in number_format or "¥" in number_format:
            return f"{value:,.0f}" if float(value).is_integer() else f"{value:,}"
        return f"{value:g}" if isinstance(value, float) else str(value)
    if isinstance(value, datetime):
        return (
            value.date().isoformat()
            if value.time() == datetime.min.time()
            else value.isoformat(" ")
        )
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _xlsx(data: bytes) -> DocumentView:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=True)  # 数式は計算済みの値で
    segs: list[Segment] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                text = _cell_text(cell.value, cell.number_format or "")
                if text:
                    segs.append(Segment(f"{ws.title}!{cell.coordinate}", text))
    return DocumentView(
        "xlsx", "text", segs, meta={"sheets": ", ".join(ws.title for ws in wb.worksheets)}
    )


# ---- PDF ----------------------------------------------------------------------


def _pdf(data: bytes) -> DocumentView:
    import pdfplumber

    segs: list[Segment] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > MAX_PAGES:
            raise UnsupportedDocument(f"{MAX_PAGES} ページを超える原本は読めません")
        for pno, page in enumerate(pdf.pages, 1):
            w, h = float(page.width), float(page.height)
            for n, line in enumerate(page.extract_text_lines(layout=False), 1):
                text = str(line["text"]).strip()
                if text:
                    bbox = (line["x0"] / w, line["top"] / h, line["x1"] / w, line["bottom"] / h)
                    segs.append(Segment(f"p{pno} L{n}", text, page=pno, bbox=bbox))
        pages = len(pdf.pages)
    # 文字の層がほとんどなければスキャン：ページを画像にする
    if sum(len(s.text) for s in segs) < 20 * pages:
        return DocumentView("scan_pdf", "image", images=_pdf_pages_to_jpeg(data))
    return DocumentView("pdf", "text", segs, meta={"pages": str(pages)})


def _pdf_pages_to_jpeg(data: bytes) -> list[bytes]:
    import pypdfium2 as pdfium

    out = []
    doc = pdfium.PdfDocument(data)
    try:
        for page in doc:
            img = page.render(scale=2).to_pil()
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "PNG")
            out.append(_jpeg(buf.getvalue()))
    finally:
        doc.close()
    return out


def _jpeg(data: bytes) -> bytes:
    """画像を JPEG にし、長い辺を MAX_IMAGE_SIDE 以下に縮める。"""
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    img = img.convert("RGB")
    if max(img.size) > MAX_IMAGE_SIDE:
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


# ---- CSV ----------------------------------------------------------------------


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp932"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _csv(data: bytes) -> DocumentView:
    segs = []
    for n, row in enumerate(csv.reader(io.StringIO(_decode(data))), 1):
        cells = [c.strip() for c in row]
        if any(cells):
            segs.append(Segment(f"R{n}", " | ".join(cells)))
    return DocumentView("csv", "text", segs)


# ---- Word ---------------------------------------------------------------------


def _docx(data: bytes) -> DocumentView:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(data))
    segs: list[Segment] = []
    pn = tn = 0
    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            pn += 1
            if block.text.strip():
                segs.append(Segment(f"¶{pn}", block.text.strip()))
        elif isinstance(block, Table):
            tn += 1
            for rn, row in enumerate(block.rows, 1):
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    segs.append(Segment(f"表{tn} R{rn}", " | ".join(c for c in cells if c)))
    return DocumentView("docx", "text", segs)


# ---- HTML ---------------------------------------------------------------------

_BLOCK = {
    "p",
    "div",
    "li",
    "tr",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "dt",
    "dd",
    "header",
    "footer",
    "table",
    "br",
    "section",
    "article",
    "main",
    "nav",
    "ul",
    "ol",
    "dl",
    "title",
}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.cur: list[str] = []
        self.skip = 0

    def _flush(self) -> None:
        line = " ".join(" ".join(self.cur).split()).strip(" |")
        if line:
            self.lines.append(line)
        self.cur = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript"):
            self.skip += 1
        elif tag in _BLOCK:
            self._flush()
        elif tag in ("td", "th") and self.cur:
            self.cur.append("|")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript"):
            self.skip -= 1
        elif tag in _BLOCK:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self.skip and data.strip():
            self.cur.append(data.strip())


def _charset_of_html(data: bytes) -> str:
    m = re.search(rb'charset=["\']?([\w-]+)', data[:2000], re.I)
    return m.group(1).decode() if m else "utf-8"


def _html(text: str) -> DocumentView:
    p = _Text()
    p.feed(text)
    p._flush()
    return DocumentView(
        "html", "text", [Segment(f"H{n}", line) for n, line in enumerate(p.lines, 1)]
    )


# ---- メール --------------------------------------------------------------------


def _eml(data: bytes) -> DocumentView:
    msg = BytesParser(policy=policy.default).parsebytes(data)
    meta = {k: str(msg.get(k, "")) for k in ("From", "To", "Date", "Subject")}
    segs = [Segment(f"H:{k}", v) for k, v in meta.items() if v]
    body = msg.get_body(preferencelist=("plain", "html"))
    text = body.get_content() if body is not None else ""  # type: ignore[union-attr]
    if body is not None and body.get_content_type() == "text/html":
        text = "\n".join(s.text for s in _html(text).segments)
    for n, line in enumerate(text.splitlines(), 1):
        # 引用返信（「>」で始まる行）は、過去のやり取りなので読まない
        if line.strip() and not line.lstrip().startswith(">"):
            segs.append(Segment(f"L{n}", line.rstrip()))
    attachments = [a.get_filename() or "" for a in msg.iter_attachments()]
    if attachments:
        meta["attachments"] = ", ".join(attachments)
    return DocumentView("eml", "text", segs, meta=meta)


# ---- 引用の照合で使う正規化 ------------------------------------------------------


def normalize_for_match(s: str) -> str:
    """全角半角・空白・桁区切り・通貨記号の違いを吸収する（引用が原本に実在するかの照合用）。"""
    s = unicodedata.normalize("NFKC", s).lower()
    return re.sub(r"[\s,，、¥￥\\]", "", s)
