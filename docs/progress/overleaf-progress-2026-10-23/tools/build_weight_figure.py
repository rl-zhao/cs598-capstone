"""Redraw the existing aggregate histogram at print-readable size; no patient data."""
import csv
from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor

ROOT = Path(__file__).resolve().parents[1]
with (ROOT / "Evidence/relative_weight_bins.csv").open(newline="") as stream:
    rows = list(csv.DictReader(stream))
assert sum(int(row["count"]) for row in rows) == 100220
c = canvas.Canvas(str(ROOT / "Fig/relative_weight_histogram.pdf"), pagesize=(468, 130))
c.setTitle("CMS V43 reference-cohort relative-weight histogram")
c.setAuthor("CS598 capstone team")
left, bottom, width, height = 40, 32, 422, 88
c.setFont("Times-Roman", 8.5)
for tick in (0, 10000, 20000, 30000):
    y = bottom + height * tick / 30000
    c.setStrokeColor(HexColor("#dce2e8"))
    c.line(left, y, left + width, y)
    c.setFillColor(HexColor("#354254"))
    c.drawRightString(left - 5, y - 3, f"{tick // 1000}k" if tick else "0")
step = width / len(rows)
for i, row in enumerate(rows):
    x = left + (i + .13) * step
    bar_height = height * int(row["count"]) / 30000
    c.setFillColor(HexColor("#2c7fb8"))
    c.rect(x, bottom, step * .74, bar_height, fill=1, stroke=0)
    c.setFillColor(HexColor("#354254"))
    c.drawCentredString(left + (i + .5) * step, bottom - 12, row["bin"].replace("–", "-"))
c.drawCentredString(left + width / 2, 5, "Relative-weight band (unequal numeric widths; admission counts)")
c.saveState()
c.translate(9, bottom + height / 2)
c.rotate(90)
c.drawCentredString(0, 0, "Admissions")
c.restoreState()
c.save()
