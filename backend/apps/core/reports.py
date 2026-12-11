"""Reporting engine: CSV and PDF exports for any queryset/rows."""
import csv
import io
from pathlib import Path

from django.http import HttpResponse
from django.utils import timezone


def csv_response(filename, headers, rows):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    resp = HttpResponse(buf.getvalue(), content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    return resp


def pdf_bytes(title, headers, rows, subtitle=""):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4) if len(headers) > 6 else A4, title=title)
    styles = getSampleStyleSheet()
    story = []
    mark = Path(__file__).resolve().parent / "assets" / "netpilot-mark.png"
    if mark.exists():
        from reportlab.platypus import Image
        story.append(Image(str(mark), width=42, height=42))
    story.append(Paragraph(f"NetPilot — {title}", styles["Title"]))
    story.append(Paragraph(subtitle or f"Generated {timezone.localtime():%d %b %Y %H:%M}", styles["Normal"]))
    story.append(Spacer(1, 12))
    data = [list(headers)] + [[("" if v is None else str(v))[:60] for v in r] for r in rows]
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B1F4D")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
    ]))
    story.append(table)
    doc.build(story)
    return buf.getvalue()


def pdf_response(filename, title, headers, rows, subtitle=""):
    resp = HttpResponse(pdf_bytes(title, headers, rows, subtitle), content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
    return resp


def export(request, filename, title, headers, rows):
    fmt = request.query_params.get("format_type") or request.query_params.get("export", "csv")
    rows = list(rows)
    if fmt == "pdf":
        return pdf_response(filename, title, headers, rows)
    return csv_response(filename, headers, rows)
