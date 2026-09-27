"""見積原本の生成器（docs/m3_ingest.md §2）。

render(world, case, quote)                 # 基準日の原本（リポジトリに入れるもの）
render(world, case, quote, shift=mapper)   # デモの日付へ写した原本と、日付の置き換え表
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from app.docgen.base import EXTENSIONS, GENERATOR_VERSION, MEDIA_TYPES, Dates, build_view
from app.docgen.docx import render_docx
from app.docgen.pdf import render_pdf
from app.docgen.scan import render_scan_jpg, render_scan_pdf
from app.docgen.text_formats import render_csv_sjis, render_html, render_mail_en, render_mail_ja
from app.docgen.xlsx import render_xlsx
from app.domain.loader import World
from app.domain.schema import CaseFile, Quote

__all__ = ["GENERATOR_VERSION", "Rendered", "render"]


@dataclass(frozen=True)
class Rendered:
    quote_id: str
    case_no: str
    format: str
    filename: str
    media_type: str
    content: bytes
    # 基準日の文字列 → 写した後の文字列（写さないときは空）
    substitutions: dict[str, str]

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


def render(
    world: World, case: CaseFile, quote: Quote, shift: Callable[[date], date] | None = None
) -> Rendered:
    dates = Dates(shift)
    v = build_view(world, case, quote, dates)
    fmt = quote.format
    match fmt:
        case "xlsx":
            content = render_xlsx(v)
        case "pdf":
            content = render_pdf(v)
        case "scan_jpg":
            content = render_scan_jpg(v)
        case "scan_pdf":
            content = render_scan_pdf(v)
        case "csv_sjis":
            content = render_csv_sjis(v, dates)
        case "docx":
            content = render_docx(v)
        case "html":
            content = render_html(v)
        case "mail_body":
            content = render_mail_ja(v)
        case "mail_body_en":
            content = render_mail_en(v)
    ext = EXTENSIONS[fmt]
    return Rendered(
        quote_id=quote.id,
        case_no=case.case_no,
        format=fmt,
        filename=f"{quote.id}.{ext}",
        media_type=MEDIA_TYPES["jpg" if ext == "jpg" else ext],
        content=content,
        substitutions=dict(dates.substitutions),
    )
