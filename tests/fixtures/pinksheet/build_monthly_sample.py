"""Rebuild monthly_sample.xlsx: a synthetic Pink Sheet-style workbook (22 columns, 30 months).

Values are synthetic but on the Pink Sheet's own unit scale (cocoa and coffee $/kg, copper
$/mt, iron ore $/dmtu, ...), so catalog thresholds can be checked against them. Run from the
repo root: python tests/fixtures/pinksheet/build_monthly_sample.py
"""
import zipfile
from datetime import date
from pathlib import Path

OUT = Path(__file__).with_name("monthly_sample.xlsx")
BASE = {
    "CRUDE_BRENT": 70.0, "CRUDE_WTI": 68.0, "NGAS_US": 3.2, "DIESEL_US": 3.8,
    "WHEAT_US_HRW": 250.0, "MAIZE": 180.0, "SOYBEANS": 450.0, "RICE_05": 500.0,
    "SUGAR_WLD": 0.20, "COCOA": 8.0, "COFFEE_ARABICA": 3.5, "COTTON_A_INDEX": 1.8,
    "COPPER": 9500.0, "ALUMINUM": 2200.0, "IRON_ORE": 105.0, "PALM_OIL": 900.0,
    "RAPESEED_OIL": 1100.0, "SOYBEAN_OIL": 1000.0, "DAP": 500.0, "UREA_EE_BULK": 300.0,
    "TSP": 400.0, "POTASSIUM_CHLORIDE": 280.0,
}
COLS = list(BASE)
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def main():
    rows = ['<row r="1"><c r="A1" t="inlineStr"><is><t>Date</t></is></c>'
            + "".join(f'<c r="{col(i)}1" t="inlineStr"><is><t>{c}</t></is></c>' for i, c in enumerate(COLS, 2))
            + "</row>"]
    for i in range(30):
        d = date(2023 + i // 12, i % 12 + 1, 1)
        r = i + 2
        cells = f'<c r="A{r}" t="inlineStr"><is><t>{d.isoformat()}</t></is></c>'
        for j, c in enumerate(COLS, 2):
            v = round(BASE[c] * (1 + 0.01 * ((i % 7) - 3) + i * 0.002), 4)
            cells += f'<c r="{col(j)}{r}"><v>{v}</v></c>'
        rows.append(f'<row r="{r}">{cells}</row>')
    parts = {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/></Types>'),
        "_rels/.rels": f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" '
                       'Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets>'
                           '<sheet name="Monthly Prices" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" '
                                      f'Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{NS}"><sheetData>{"".join(rows)}</sheetData></worksheet>',
    }
    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), data,
                       compress_type=zipfile.ZIP_DEFLATED)  # stable bytes
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
