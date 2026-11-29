"""Export generated material to PPTX in the lecturer's look.

If the lecturer uploaded a PPTX, it is used as the template (masters, layouts, fonts, colors);
otherwise a clean 16:9 deck with the learned accent color is created.
"""

import io
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

from app.models import Course, Document, Material


def _clear_slides(prs) -> None:
    slide_ids = prs.slides._sldIdLst  # python-pptx has no public delete API
    for slide_id in list(slide_ids):
        prs.part.drop_rel(slide_id.rId)
        slide_ids.remove(slide_id)


def _content_layout(prs, preferred_index: int | None = None):
    if preferred_index is not None and 0 <= preferred_index < len(prs.slide_layouts):
        layout = prs.slide_layouts[preferred_index]
        # A selected layout may be visual-only (for example a cover).  It remains a
        # valid choice for the lecturer, but generated explanatory slides need title
        # and body placeholders to be editable and readable.
        indices = {placeholder.placeholder_format.idx for placeholder in layout.placeholders}
        if 0 in indices and 1 in indices:
            return layout
    for layout in prs.slide_layouts:
        if layout.name.lower() in ("title and content", "titel und inhalt"):
            return layout
    return prs.slide_layouts[1] if len(prs.slide_layouts) > 1 else prs.slide_layouts[0]


def _rgb(hex_color: str | None) -> RGBColor | None:
    if not hex_color or len(hex_color) != 7:
        return None
    return RGBColor.from_string(hex_color[1:].upper())


def _add_slide(
    prs,
    title: str,
    lines: list[str],
    notes: str,
    accent: RGBColor | None,
    from_template: bool,
    layout_index: int | None = None,
) -> None:
    slide = prs.slides.add_slide(_content_layout(prs, layout_index))
    slide.shapes.title.text = title
    if accent and not from_template:
        for run in slide.shapes.title.text_frame.paragraphs[0].runs:
            run.font.color.rgb = accent
            run.font.bold = True
    body = next((ph for ph in slide.placeholders if ph.placeholder_format.idx == 1), None)
    if body is not None:
        frame = body.text_frame
        frame.clear()
        for i, line in enumerate(lines):
            para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            para.text = line
            if not from_template:
                para.font.size = Pt(22 if len(lines) <= 5 else 18)
    if notes:
        slide.notes_slide.notes_text_frame.text = notes


def material_to_pptx(material: Material, course: Course, template: Document | None) -> bytes:
    from_template = bool(template and Path(template.path).exists() and template.path.lower().endswith(".pptx"))
    if from_template:
        prs = Presentation(template.path)
        _clear_slides(prs)
    else:
        prs = Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    accent = _rgb((course.style_profile or {}).get("accent_color"))
    c = material.content
    style = c.get("style") or {}
    layout_index = style.get("layout_index") if from_template else None
    sources = "Sources: " + "; ".join(s["label"] for s in material.sources) if material.sources else ""

    if material.kind == "slide":
        lines = list(c.get("bullets", []))
        if c.get("example"):
            lines.append(f"Example: {c['example']}")
        _add_slide(
            prs,
            c.get("title", material.title),
            lines,
            "\n\n".join(filter(None, [c.get("speaker_notes"), sources])),
            accent,
            from_template,
            layout_index,
        )
    elif material.kind == "slides":  # a sequence: misconception -> explanation -> example
        for i, slide in enumerate(c.get("slides", [])):
            lines = list(slide.get("bullets", []))
            if slide.get("example"):
                lines.append(f"Example: {slide['example']}")
            notes = [slide.get("speaker_notes", "")]
            if i == 0 and c.get("builds_on"):
                notes.append(f"Follows {c['builds_on']}.")
            if i == len(c.get("slides", [])) - 1:
                notes.append(sources)
            _add_slide(
                prs,
                slide.get("title", material.title),
                lines,
                "\n\n".join(filter(None, notes)),
                accent,
                from_template,
                layout_index,
            )
    elif material.kind == "exercise":
        _add_slide(
            prs,
            c.get("title", material.title),
            c.get("statement", "").splitlines(),
            sources,
            accent,
            from_template,
            layout_index,
        )
        _add_slide(
            prs,
            "Hints",
            [f"Hint {i}: {h}" for i, h in enumerate(c.get("hints", []), 1)],
            "",
            accent,
            from_template,
            layout_index,
        )
        _add_slide(prs, "Solution", c.get("solution", "").splitlines(), "", accent, from_template, layout_index)
    elif material.kind == "faq":
        _add_slide(
            prs,
            c.get("question", material.title),
            c.get("answer", "").splitlines(),
            sources,
            accent,
            from_template,
            layout_index,
        )
    else:
        for task in c.get("tasks", []):
            _add_slide(
                prs,
                f"{task.get('title', 'Task')} ({task.get('points', '?')} pts)",
                task.get("statement", "").splitlines(),
                task.get("solution", ""),
                accent,
                from_template,
                layout_index,
            )
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()
