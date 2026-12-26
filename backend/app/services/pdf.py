from __future__ import annotations

import io
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer


def _build_pdf(story_fn) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )
    styles = getSampleStyleSheet()
    story = story_fn(styles)
    doc.build(story)
    return buf.getvalue()


def render_resume_pdf(
    *,
    full_name: str,
    headline: str,
    contact_line: str,
    summary: str,
    skills: list[str],
    tailored_bullets: list[str],
    master_resume_excerpt: str,
    target_role: str,
    company: str,
) -> bytes:
    def build(styles):
        name_style = ParagraphStyle(
            "Name",
            parent=styles["Title"],
            fontSize=20,
            leading=24,
            textColor=HexColor("#0f172a"),
            spaceAfter=2,
            alignment=0,
        )
        sub_style = ParagraphStyle(
            "Sub",
            parent=styles["Normal"],
            fontSize=10.5,
            leading=14,
            textColor=HexColor("#334155"),
            spaceAfter=4,
        )
        contact_style = ParagraphStyle(
            "Contact",
            parent=styles["Normal"],
            fontSize=9,
            leading=12,
            textColor=HexColor("#475569"),
            spaceAfter=8,
        )
        h_style = ParagraphStyle(
            "SectionHeading",
            parent=styles["Heading2"],
            fontSize=10.5,
            leading=14,
            textColor=HexColor("#1d4ed8"),
            spaceBefore=10,
            spaceAfter=4,
            textTransform="uppercase",
        )
        body_style = ParagraphStyle(
            "Body",
            parent=styles["Normal"],
            fontSize=9.5,
            leading=13.5,
            textColor=HexColor("#1e293b"),
            spaceAfter=4,
        )
        bullet_style = ParagraphStyle(
            "Bullet",
            parent=body_style,
            leftIndent=14,
            bulletIndent=4,
            spaceAfter=3,
        )

        story = [
            Paragraph(escape(full_name or "Candidate Name"), name_style),
            Paragraph(escape(headline or f"Target Role: {target_role}"), sub_style),
            Paragraph(escape(contact_line or ""), contact_style),
            HRFlowable(width="100%", thickness=1, color=HexColor("#cbd5e1")),
        ]

        if summary:
            story.append(Paragraph(escape(f"Summary — Tailored for {company}"), h_style))
            story.append(Paragraph(escape(summary), body_style))

        if skills:
            story.append(Paragraph("Core Skills", h_style))
            story.append(Paragraph(escape(" • ".join(skills)), body_style))

        if tailored_bullets:
            story.append(Paragraph("Relevant Highlights", h_style))
            for item in tailored_bullets:
                story.append(Paragraph(escape(item), bullet_style, bulletText="•"))

        if master_resume_excerpt:
            story.append(Paragraph("Experience & Background", h_style))
            for para in master_resume_excerpt.splitlines():
                cleaned = para.strip()
                if not cleaned:
                    story.append(Spacer(1, 3))
                    continue
                if cleaned.startswith(("-", "•", "*")):
                    story.append(
                        Paragraph(
                            escape(cleaned.lstrip("-•* ").strip()),
                            bullet_style,
                            bulletText="•",
                        )
                    )
                else:
                    story.append(Paragraph(escape(cleaned), body_style))

        return story

    return _build_pdf(build)


def render_cover_letter_pdf(
    *,
    full_name: str,
    contact_line: str,
    company: str,
    title: str,
    letter_text: str,
) -> bytes:
    def build(styles):
        name_style = ParagraphStyle(
            "Name",
            parent=styles["Title"],
            fontSize=18,
            leading=22,
            textColor=HexColor("#0f172a"),
            spaceAfter=2,
            alignment=0,
        )
        contact_style = ParagraphStyle(
            "Contact",
            parent=styles["Normal"],
            fontSize=9,
            leading=12,
            textColor=HexColor("#475569"),
            spaceAfter=8,
        )
        meta_style = ParagraphStyle(
            "Meta",
            parent=styles["Normal"],
            fontSize=10,
            leading=14,
            textColor=HexColor("#1d4ed8"),
            spaceBefore=10,
            spaceAfter=10,
        )
        body_style = ParagraphStyle(
            "Body",
            parent=styles["Normal"],
            fontSize=10,
            leading=15,
            textColor=HexColor("#1e293b"),
            spaceAfter=9,
        )

        story = [
            Paragraph(escape(full_name or "Candidate Name"), name_style),
            Paragraph(escape(contact_line or ""), contact_style),
            HRFlowable(width="100%", thickness=1, color=HexColor("#cbd5e1")),
            Paragraph(escape(f"Application for {title} at {company}"), meta_style),
        ]

        for block in letter_text.split("\n\n"):
            cleaned = block.strip()
            if not cleaned:
                continue
            html_block = "<br/>".join(escape(line) for line in cleaned.splitlines())
            story.append(Paragraph(html_block, body_style))

        return story

    return _build_pdf(build)
