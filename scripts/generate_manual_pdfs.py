"""
Generates data/ct200_manual_v1.pdf and data/ct200_manual_v2.pdf.

NOTE: The real assignment package ("AI Internship Assignment Files - CT-200")
was not provided to this environment -- only the assignment brief PDF was.
This script fabricates a realistic stand-in manual for the fictional
CardioTrack CT-200 device, and *deliberately* injects the structural
irregularities the assignment explicitly asks the parser to survive:

  1. Duplicate heading text in two different sections ("Safety Precautions"
     appears under 2.2 and again, unrelated, under 5.3).
  2. An unnumbered heading detected only by font styling ("Battery
     Installation" under section 3, no "3.x" prefix).
  3. A heading-level skip (section 6's sub-items are styled/rendered as
     H3-depth headings with no intervening H1/H2 container).
  4. A genuine table (error code table, spec table).
  5. A figure caption with no real embedded image object ("Figure 1: ...").
  6. A section whose body text is split across a page break.
  7. Inconsistent numbering style (dotted "3.2.1" vs bare "6.1.1" with no
     parent "6" heading actually present in the number sequence).

v2 changes relative to v1 (for versioning / staleness testing):
  - 4.3 Error Codes: the E3 pressure threshold changes 300 mmHg -> 320 mmHg
    (a *content* change that should flag any test case generated from that
    section as stale).
  - 3.2 heading renamed "Cuff Placement" -> "Cuff Fitting & Placement" but
    body text is otherwise the same (tests fuzzy/heading-drift matching).
  - Section 8 "Warranty" is removed entirely (tests node deletion).
  - A new section 9 "Regulatory Compliance" is added (tests new-node
    detection).
  - Everything else (including the duplicate "Safety Precautions" sections)
    is left byte-identical (tests that unchanged nodes are NOT flagged).
"""
import os
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle,
)

OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
os.makedirs(OUT_DIR, exist_ok=True)

H_TITLE = ParagraphStyle("HTitle", fontName="Helvetica-Bold", fontSize=22, leading=26, spaceAfter=18)
H1 = ParagraphStyle("H1", fontName="Helvetica-Bold", fontSize=16, leading=20, spaceBefore=14, spaceAfter=8)
H2 = ParagraphStyle("H2", fontName="Helvetica-Bold", fontSize=13, leading=17, spaceBefore=10, spaceAfter=6)
H3 = ParagraphStyle("H3", fontName="Helvetica-Bold", fontSize=11, leading=14, spaceBefore=8, spaceAfter=4)
BODY = ParagraphStyle("Body", fontName="Helvetica", fontSize=10, leading=14, spaceAfter=6)
CAPTION = ParagraphStyle("Caption", fontName="Helvetica-Oblique", fontSize=9, leading=12, spaceAfter=10, textColor=colors.grey)


def build(path: str, pressure_threshold_mmhg: int, cuff_heading: str,
          include_warranty: bool, include_regulatory: bool):
    doc = SimpleDocTemplate(path, pagesize=letter,
                             topMargin=0.9 * inch, bottomMargin=0.9 * inch,
                             leftMargin=0.9 * inch, rightMargin=0.9 * inch)
    s = []
    s.append(Paragraph("CardioTrack CT-200 Home Blood Pressure Monitor", H_TITLE))
    s.append(Paragraph("User &amp; Service Manual", H2))
    s.append(Spacer(1, 24))

    # 1. Introduction
    s.append(Paragraph("1. Introduction", H1))
    s.append(Paragraph("1.1 Intended Use", H2))
    s.append(Paragraph(
        "The CardioTrack CT-200 is an oscillometric blood pressure monitor intended for "
        "non-invasive measurement of systolic and diastolic blood pressure and pulse rate "
        "in adult patients in a home environment. It is not intended for use on neonates "
        "or pregnant patients.", BODY))
    s.append(Paragraph("1.2 Device Overview", H2))
    s.append(Paragraph(
        "The device consists of a main unit with an LCD display, a reusable arm cuff "
        "rated for 22-42 cm arm circumference, and a USB-C charging port. The main unit "
        "stores up to 200 readings across two user profiles.", BODY))

    # 2. Safety Information
    s.append(Paragraph("2. Safety Information", H1))
    s.append(Paragraph("2.1 General Warnings", H2))
    s.append(Paragraph(
        "Do not use this device if the cuff or tubing shows visible damage. Do not apply "
        "the cuff over an open wound. Consult a physician before use if you have a "
        "diagnosed arrhythmia, as oscillometric devices may produce inaccurate readings "
        "in the presence of irregular heartbeats.", BODY))
    s.append(Paragraph("2.2 Safety Precautions", H2))
    s.append(Paragraph(
        "Keep the device and cuff tubing away from children and pets. Do not disassemble "
        "the main unit; there are no user-serviceable parts inside. Store the device in a "
        "dry location between 5C and 40C when not in use.", BODY))

    # 3. Getting Started
    s.append(Paragraph("3. Getting Started", H1))
    s.append(Paragraph("3.1 Package Contents", H2))
    s.append(Paragraph(
        "1x CT-200 main unit, 1x reusable arm cuff, 1x USB-C cable, 1x quick start card, "
        "1x carrying pouch.", BODY))
    s.append(Paragraph(f"3.2 {cuff_heading}", H2))
    s.append(Paragraph(
        "Wrap the cuff snugly around the bare upper arm, approximately 2 cm above the "
        "elbow, with the tubing aligned over the brachial artery. The cuff should fit "
        "snugly but allow two fingers to slide underneath.", BODY))
    s.append(Paragraph("3.2.1 Correct Positioning", H3))
    s.append(Paragraph(
        "Sit with your back supported, feet flat on the floor, and the cuff positioned "
        "at approximately heart level. Rest for five minutes before taking a reading.", BODY))
    # Irregularity: unnumbered heading, distinguishable only by font styling.
    s.append(Paragraph("Battery Installation", H2))
    s.append(Paragraph(
        "Slide open the battery cover on the underside of the main unit and insert 4x AA "
        "batteries observing correct polarity, or connect the USB-C cable to charge the "
        "internal battery.", BODY))

    # Force a page break mid-manual so a later section's body text spans pages.
    s.append(PageBreak())

    # 4. Operation
    s.append(Paragraph("4. Operation", H1))
    s.append(Paragraph("4.1 Taking a Measurement", H2))
    s.append(Paragraph(
        "1) Press the START/STOP button. 2) Remain still and do not speak during "
        "inflation. 3) The device will inflate the cuff automatically and then release "
        "pressure gradually. 4) Systolic, diastolic and pulse values are shown on the "
        "display and stored automatically.", BODY))
    s.append(Paragraph("4.2 Understanding Readings", H2))
    table_data = [
        ["Category", "Systolic (mmHg)", "Diastolic (mmHg)"],
        ["Normal", "< 120", "< 80"],
        ["Elevated", "120-129", "< 80"],
        ["Hypertension Stage 1", "130-139", "80-89"],
        ["Hypertension Stage 2", ">= 140", ">= 90"],
    ]
    t = Table(table_data, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dddddd")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    s.append(t)
    s.append(Spacer(1, 10))
    s.append(Paragraph("4.3 Error Codes", H2))
    s.append(Paragraph(
        f"If cuff pressure exceeds the safe limit of {pressure_threshold_mmhg} mmHg during "
        "inflation, the device shall display error code E3 on the LCD and automatically "
        "begin deflation, reaching a safe residual pressure within 2 seconds of the "
        "over-pressure condition being detected.", BODY))
    err_table = [
        ["Code", "Meaning", "User Action"],
        ["E1", "Cuff not connected", "Check tubing connection"],
        ["E2", "Motion detected during measurement", "Remain still and retry"],
        ["E3", "Over-pressure safety cutoff", "Contact support if repeated"],
        ["E4", "Low battery", "Recharge or replace batteries"],
    ]
    t2 = Table(err_table, hAlign="LEFT")
    t2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dddddd")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    s.append(t2)

    # 5. Maintenance
    s.append(Paragraph("5. Maintenance", H1))
    s.append(Paragraph("5.1 Cleaning", H2))
    s.append(Paragraph(
        "Wipe the main unit with a soft, dry cloth. The cuff may be spot-cleaned with a "
        "damp cloth and mild detergent; do not submerge in water.", BODY))
    s.append(Paragraph("5.2 Calibration", H2))
    s.append(Paragraph(
        "Calibration should be verified annually against a mercury sphygmomanometer by a "
        "qualified technician using the calibration test port shown below.", BODY))
    s.append(Paragraph("Figure 1: Calibration test port location on the underside of the main unit.", CAPTION))
    # Irregularity: duplicate heading text of section 2.2, different content.
    s.append(Paragraph("5.3 Safety Precautions", H2))
    s.append(Paragraph(
        "During calibration, the cuff must be connected to a certified reference manometer "
        "rated for at least 300 mmHg. Do not perform calibration on a cuff that is fitted "
        "to a patient.", BODY))

    # 6. Troubleshooting -- irregularity: sub-items styled at H3 depth with no
    # real "6.1" H2 container heading actually present (numbering jumps straight
    # from top-level "6." into "6.1.1"-style bare items).
    s.append(Paragraph("6. Troubleshooting", H1))
    s.append(Paragraph("6.1.1 Cuff Won't Inflate", H3))
    s.append(Paragraph(
        "Confirm the cuff tubing is fully seated in the main unit port. Confirm batteries "
        "are inserted correctly or the USB-C cable is connected.", BODY))
    s.append(Paragraph("6.1.2 Display Shows Dashes", H3))
    s.append(Paragraph(
        "This indicates the device could not obtain a stable reading. Ensure the patient "
        "is seated still and the cuff is positioned correctly, then retry.", BODY))

    # 7. Specifications
    s.append(Paragraph("7. Specifications", H1))
    spec_table = [
        ["Parameter", "Value"],
        ["Measurement method", "Oscillometric"],
        ["Pressure range", "0-300 mmHg"],
        ["Accuracy", "+/- 3 mmHg"],
        ["Power", "4x AA or USB-C, 5V/1A"],
        ["Memory", "200 readings x 2 users"],
    ]
    t3 = Table(spec_table, hAlign="LEFT")
    t3.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dddddd")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    s.append(t3)

    if include_warranty:
        s.append(Paragraph("8. Warranty", H1))
        s.append(Paragraph(
            "CardioTrack warrants the CT-200 main unit against manufacturing defects for a "
            "period of 24 months from the date of purchase. The cuff is warranted for 6 "
            "months. This warranty does not cover damage from misuse.", BODY))

    if include_regulatory:
        s.append(Paragraph("9. Regulatory Compliance", H1))
        s.append(Paragraph(
            "The CT-200 complies with IEC 80601-2-30 for automated non-invasive "
            "sphygmomanometers and has been validated per the AAMI/ANSI SP10 protocol. "
            "EMC compliance is certified per IEC 60601-1-2.", BODY))

    doc.build(s)
    print(f"wrote {path}")


if __name__ == "__main__":
    build(
        os.path.join(OUT_DIR, "ct200_manual_v1.pdf"),
        pressure_threshold_mmhg=300,
        cuff_heading="Cuff Placement",
        include_warranty=True,
        include_regulatory=False,
    )
    build(
        os.path.join(OUT_DIR, "ct200_manual_v2.pdf"),
        pressure_threshold_mmhg=320,
        cuff_heading="Cuff Fitting & Placement",
        include_warranty=False,
        include_regulatory=True,
    )
