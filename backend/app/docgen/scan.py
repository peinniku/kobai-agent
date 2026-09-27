"""スキャンした見積書：PDF を画像にし、傾き・紙の色・かすれ・印影を加える。"""

from __future__ import annotations

import io
import random

import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from app.docgen.base import QuoteView
from app.docgen.pdf import render_pdf

SCALE = 2  # 144 dpi 相当


def render_scan_image(v: QuoteView) -> Image.Image:
    pdf = pdfium.PdfDocument(render_pdf(v, stamp=True))
    try:
        img = pdf[0].render(scale=SCALE).to_pil().convert("RGB")
    finally:
        pdf.close()
    rng = random.Random(v.quote_id)  # 見積ごとに決まった揺らぎ

    # 紙のわずかな黄ばみ
    paper = Image.new("RGB", img.size, (246, 243, 234))
    img = Image.blend(img, paper, 0.10)
    # 置き方のずれ（0.4〜0.8°）
    poor = v.scan_quality == "poor"
    angle = rng.uniform(1.0, 1.6) if poor else rng.uniform(0.4, 0.8)
    angle *= rng.choice([-1, 1])
    img = img.rotate(
        angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(240, 238, 230)
    )
    # 読み取りのにじみと、まばらな点
    img = img.filter(ImageFilter.GaussianBlur(0.9 if poor else 0.45))
    px = img.load()
    assert px is not None
    w, h = img.size
    for _ in range(w * h // (250 if poor else 900)):
        x, y = rng.randrange(w), rng.randrange(h)
        g = rng.randrange(150, 215)
        px[x, y] = (g, g, g)
    return img


def _quality(v: QuoteView) -> int:
    return 50 if v.scan_quality == "poor" else 72


def render_scan_jpg(v: QuoteView) -> bytes:
    out = io.BytesIO()
    render_scan_image(v).save(out, "JPEG", quality=_quality(v), optimize=True)
    return out.getvalue()


def render_scan_pdf(v: QuoteView) -> bytes:
    """スキャン画像を 1 枚の PDF に包む（複合機の「PDF でスキャン」）。文字の層は持たない。"""
    img = render_scan_image(v)
    jpg = io.BytesIO()
    img.save(jpg, "JPEG", quality=_quality(v), optimize=True)
    jpg.seek(0)
    out = io.BytesIO()
    c = Canvas(out, pagesize=A4, invariant=1)
    c.drawImage(ImageReader(jpg), 0, 0, width=A4[0], height=A4[1])
    c.showPage()
    c.save()
    return out.getvalue()
