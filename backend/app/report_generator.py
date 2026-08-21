"""
GeneRisk — PDF Report Generator
=================================
Generates a downloadable PDF report for the patient using ReportLab.
Pure compute — no external services.
"""
import io
import base64
from datetime import datetime


class ReportGenerator:
    def generate_pdf(self, report_id, prs_results, fused_results, explanations,
                      shap_charts, user_profile) -> str:
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.colors import HexColor, white
            from reportlab.lib.units import cm
            from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer,
                                             Table, TableStyle, HRFlowable)

            buffer = io.BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=2*cm, leftMargin=2*cm,
                                     topMargin=2*cm, bottomMargin=2*cm)
            styles = getSampleStyleSheet()
            PRIMARY, ACCENT, HIGH, LOW = (HexColor("#1F3864"), HexColor("#2E75B6"),
                                           HexColor("#E24B4A"), HexColor("#1D9E75"))

            title_style = ParagraphStyle("Title", parent=styles["Title"], fontSize=20,
                                          textColor=PRIMARY, spaceAfter=6)
            h2_style = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=13,
                                       textColor=ACCENT, spaceBefore=12, spaceAfter=4)
            body_style = ParagraphStyle("Body", parent=styles["Normal"], fontSize=10,
                                         leading=14, spaceAfter=6)
            disclaimer_style = ParagraphStyle("Disclaimer", parent=styles["Normal"], fontSize=8,
                                               textColor=HexColor("#888888"), leading=11)

            story = [
                Paragraph("GeneRisk Genomic Risk Report", title_style),
                Paragraph("AI-Powered Genomic Risk Intelligence System",
                          ParagraphStyle("sub", parent=styles["Normal"], fontSize=11,
                                         textColor=ACCENT, spaceAfter=4)),
                HRFlowable(width="100%", thickness=2, color=PRIMARY),
                Spacer(1, 0.3*cm),
                Paragraph(f"<b>Report ID:</b> {report_id}", body_style),
                Paragraph(f"<b>Generated:</b> {datetime.now().strftime('%d %B %Y, %H:%M')}", body_style),
            ]
            age, sex = user_profile.get("age", "N/A"), user_profile.get("sex", "N/A")
            story.append(Paragraph(f"<b>Patient:</b> Age {age}, {sex.title()}", body_style))
            story.append(Spacer(1, 0.4*cm))
            story.append(Paragraph("Disease Risk Summary", h2_style))

            table_data = [["Disease", "Risk Level", "Multiplier", "Fused Risk"]]
            for disease, data in prs_results.items():
                fused = fused_results.get(disease, {})
                table_data.append([
                    disease.replace("_", " ").title(), data.get("risk_level", "N/A"),
                    f"{data.get('risk_multiplier', 0):.2f}x", fused.get("fused_risk_level", "N/A"),
                ])
            table = Table(table_data, colWidths=[5.5*cm, 3*cm, 3*cm, 3.5*cm])
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), PRIMARY), ("TEXTCOLOR", (0, 0), (-1, 0), white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, 0), 10),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [HexColor("#F5F5F5"), white]),
                ("GRID", (0, 0), (-1, -1), 0.5, HexColor("#CCCCCC")), ("FONTSIZE", (0, 1), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ]))
            story.append(table)
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("Detailed Findings", h2_style))
            for disease, exp_data in explanations.items():
                risk_level = prs_results.get(disease, {}).get("risk_level", "Unknown")
                story.append(Paragraph(f"<b>{disease.replace('_', ' ').title()}</b> — {risk_level}",
                                        ParagraphStyle("DiseaseTitle", parent=styles["Normal"],
                                                        fontSize=11, textColor=PRIMARY,
                                                        spaceBefore=8, spaceAfter=3)))
                explanation = exp_data.get("explanation", "No explanation available.")
                explanation = explanation.replace("<", "&lt;").replace(">", "&gt;")
                story.append(Paragraph(explanation, body_style))

            story.append(Spacer(1, 0.5*cm))
            story.append(HRFlowable(width="100%", thickness=1, color=HexColor("#CCCCCC")))
            story.append(Spacer(1, 0.2*cm))
            story.append(Paragraph(
                "IMPORTANT DISCLAIMER: This report is generated by an AI system for "
                "educational and research purposes only. It is NOT a medical diagnosis. "
                "Genetic risk scores are probabilistic indicators based on population studies. "
                "Please consult a qualified physician or genetic counsellor before making any "
                "health decisions. Developed by JNNCE Batch B13 — GeneRisk Project.",
                disclaimer_style))

            doc.build(story)
            buffer.seek(0)
            return base64.b64encode(buffer.read()).decode("utf-8")
        except Exception as e:
            print(f"[REPORT] PDF generation error: {e}")
            return ""
