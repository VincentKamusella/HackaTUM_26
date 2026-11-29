"""Render the demo content into real PDF / PPTX files (so ingestion runs on genuine documents)."""

import io
from pathlib import Path

import pymupdf
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

PRIMARY = (0.12, 0.23, 0.54)
SLIDE_W, SLIDE_H = 960, 540


def _font_file(name: str) -> Path | None:
    """Prefer DejaVu, but keep the seeded demo portable across macOS and Linux."""
    candidates = {
        "regular": (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ),
        "bold": (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ),
    }
    return next((path for candidate in candidates[name] if (path := Path(candidate)).exists()), None)


def _fonts(page: pymupdf.Page) -> tuple[str, str]:
    regular, bold = _font_file("regular"), _font_file("bold")
    if regular and bold:
        page.insert_font(fontname="dv", fontfile=str(regular))
        page.insert_font(fontname="dvb", fontfile=str(bold))
        return "dv", "dvb"
    # PyMuPDF's built-in Helvetica family is available even on very small images.
    return "helv", "hebo"


def slides_pdf(lecture: dict, course_code: str = "ADS") -> bytes:
    doc = pymupdf.open()
    total = len(lecture["slides"])
    for number, (title, bullets) in enumerate(lecture["slides"], start=1):
        page = doc.new_page(width=SLIDE_W, height=SLIDE_H)
        regular, bold = _fonts(page)
        page.draw_rect(pymupdf.Rect(0, 0, SLIDE_W, 82), color=None, fill=PRIMARY)
        page.insert_textbox(pymupdf.Rect(40, 24, SLIDE_W - 40, 80), title, fontname=bold, fontsize=26, color=(1, 1, 1))
        y = 112
        for bullet in bullets:
            rect = pymupdf.Rect(70, y, SLIDE_W - 60, y + 90)
            left = page.insert_textbox(rect, bullet, fontname=regular, fontsize=19, color=(0.1, 0.1, 0.15))
            page.draw_rect(pymupdf.Rect(50, y + 8, 58, y + 16), color=None, fill=PRIMARY)
            y += (90 - left) + 14 if left >= 0 else 90
        page.draw_line((40, SLIDE_H - 34), (SLIDE_W - 40, SLIDE_H - 34), color=(0.8, 0.82, 0.88), width=0.8)
        footer = f"{course_code} · Lecture {lecture['lecture']} · Slide {number}/{total}"
        page.insert_text((40, SLIDE_H - 16), footer, fontname=regular, fontsize=10, color=(0.45, 0.47, 0.55))
    return doc.tobytes()


def text_pdf(spec: dict) -> bytes:
    """A4 document (exam, exercise sheet): one page per section."""
    doc = pymupdf.open()
    for heading, paragraphs in spec["pages"]:
        page = doc.new_page(width=595, height=842)
        regular, bold = _fonts(page)
        page.insert_textbox(pymupdf.Rect(56, 56, 539, 110), heading, fontname=bold, fontsize=15)
        y = 110
        for para in paragraphs:
            rect = pymupdf.Rect(56, y, 539, y + 160)
            left = page.insert_textbox(rect, para, fontname=regular, fontsize=11)
            y += (160 - left) + 10 if left >= 0 else 160
    return doc.tobytes()


def slides_pptx(lecture: dict) -> bytes:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    layout = prs.slide_layouts[1]  # Title and Content
    for title, bullets in lecture["slides"]:
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = title
        title_run = slide.shapes.title.text_frame.paragraphs[0].runs[0]
        title_run.font.color.rgb = RGBColor(0x1F, 0x3B, 0x8A)
        title_run.font.bold = True
        body = slide.placeholders[1].text_frame
        body.clear()
        for i, bullet in enumerate(bullets):
            para = body.paragraphs[0] if i == 0 else body.add_paragraph()
            para.text = bullet
            para.font.size = Pt(22)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()
