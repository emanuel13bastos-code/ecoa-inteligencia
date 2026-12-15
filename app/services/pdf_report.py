"""Exportação do relatório mensal em PDF (aparência profissional, identidade Ecoa)."""
from __future__ import annotations

from io import BytesIO

from reportlab.graphics.charts.barcharts import HorizontalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

FLORESTA = colors.HexColor("#1F3B2D")
TERRACOTA = colors.HexColor("#C8643B")
SALVIA = colors.HexColor("#A9BFA4")
AREIA = colors.HexColor("#F3EDE2")
TINTA = colors.HexColor("#2B2B2B")

H1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=24, leading=28, textColor=FLORESTA, spaceAfter=6)
H2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=FLORESTA, spaceBefore=14, spaceAfter=6)
BODY = ParagraphStyle("b", fontName="Helvetica", fontSize=10, leading=14.5, textColor=TINTA, alignment=TA_LEFT)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=8, leading=11, textColor=colors.HexColor("#666666"))
BULLET = ParagraphStyle("li", parent=BODY, leftIndent=12, bulletIndent=2, spaceAfter=3)

METRIC_LABELS = {"views": "Visualizações", "reach": "Alcance", "weighted_interactions": "Índice de interação"}


def _esc(t) -> str:
    return (str(t or "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")


def _bullets(items) -> list:
    return [Paragraph(_esc(i), BULLET, bulletText="•") for i in items or []]


def _format_chart(by_format: dict) -> Drawing | None:
    if not by_format:
        return None
    names = list(by_format.keys())[:6]
    vals = [by_format[n]["avg"] for n in names]
    d = Drawing(170 * mm, 14 * mm + 9 * mm * len(names))
    ch = HorizontalBarChart()
    ch.x, ch.y = 32 * mm, 6 * mm
    ch.height, ch.width = 9 * mm * len(names), 120 * mm
    ch.data = [vals[::-1]]
    ch.categoryAxis.categoryNames = [f"{n} (n={by_format[n]['n']})" for n in names][::-1]
    ch.categoryAxis.labels.fontName = "Helvetica"
    ch.categoryAxis.labels.fontSize = 8
    ch.valueAxis.labels.fontSize = 7
    ch.valueAxis.valueMin = 0
    ch.bars[0].fillColor = TERRACOTA
    ch.bars[0].strokeColor = None
    ch.barSpacing = 2
    d.add(ch)
    d.add(String(0, 0, "Média por formato no critério de desempenho do período", fontSize=7, fillColor=colors.grey))
    return d


def build(client, report) -> bytes:
    buf = BytesIO()
    brand = client.brand or client.name

    def _decor(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(FLORESTA)
        canvas.rect(0, A4[1] - 8 * mm, A4[0], 8 * mm, stroke=0, fill=1)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.grey)
        canvas.drawString(18 * mm, 10 * mm, f"{brand} · Relatório {report.period_start:%d/%m/%Y} – {report.period_end:%d/%m/%Y}")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Página {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=20 * mm,
                            bottomMargin=18 * mm, title=f"Relatório {brand}")
    d, st = report.data, report.stats or {}
    el: list = []
    el.append(Paragraph("RELATÓRIO MENSAL DE REDES SOCIAIS", ParagraphStyle("k", parent=SMALL, textColor=TERRACOTA, fontSize=9)))
    el.append(Paragraph(_esc(brand), H1))
    el.append(Paragraph(f"{'@' + client.instagram_handle if client.instagram_handle else ''} · "
                        f"Período: {report.period_start:%d/%m/%Y} a {report.period_end:%d/%m/%Y}", SMALL))
    el.append(Spacer(1, 8))

    kpis = [("Publicações", st.get("total_posts", 0))]
    if st.get("average") is not None:
        kpis.append((f"Média ({METRIC_LABELS.get(st.get('basis'), 'métrica')})", f"{st['average']:,.0f}".replace(",", ".")))
    if st.get("posts_per_week"):
        kpis.append(("Posts por semana", str(st["posts_per_week"]).replace(".", ",")))
    if st.get("engagement_rate_reach_avg") is not None:
        kpis.append(("Engajamento s/ alcance", f"{st['engagement_rate_reach_avg']}%".replace(".", ",")))
    elif st.get("engagement_rate_followers_avg") is not None:
        kpis.append(("Engajamento s/ seguidores", f"{st['engagement_rate_followers_avg']}%".replace(".", ",")))
    t = Table([[Paragraph(f"<font size=16 color='#1F3B2D'><b>{_esc(v)}</b></font><br/><font size=7.5 color='#666666'>{_esc(k)}</font>", BODY)
                for k, v in kpis]], colWidths=[174 * mm / len(kpis)] * len(kpis))
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), AREIA), ("BOX", (0, 0), (-1, -1), 0, AREIA),
                           ("INNERGRID", (0, 0), (-1, -1), 4, colors.white), ("TOPPADDING", (0, 0), (-1, -1), 8),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (-1, -1), 8)]))
    el += [t, Spacer(1, 4)]
    if st.get("partial"):
        el.append(Paragraph("Análise parcial: " + _esc(st.get("partial_reason") or "sem métricas privadas."), SMALL))

    el += [Paragraph("Resumo estratégico", H2), Paragraph(_esc(d.get("resumo_estrategico")), BODY)]
    el += [Paragraph("Evolução do perfil", H2), Paragraph(_esc(d.get("evolucao_do_perfil")), BODY)]

    el.append(Paragraph("Desempenho por formato", H2))
    chart = _format_chart(st.get("by_format") or {})
    if chart:
        el.append(chart)
    el.append(Paragraph(_esc(d.get("comentario_desempenho_por_formato")), BODY))

    top = st.get("top5") or []
    if top:
        rows = [["#", "Data", "Formato", "Tema / legenda", METRIC_LABELS.get(st.get("basis"), "Valor")]]
        for i, p in enumerate(top, 1):
            rows.append([str(i), (p.get("published_at") or "")[:10], p.get("format", ""),
                         Paragraph(_esc(p.get("theme") or p.get("caption", "")[:90]), SMALL),
                         f"{(p.get('score') or 0):,.0f}".replace(",", ".")])
        tb = Table(rows, colWidths=[8 * mm, 22 * mm, 22 * mm, 92 * mm, 30 * mm], repeatRows=1)
        tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), FLORESTA), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, AREIA]),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (-1, 1), (-1, -1), "RIGHT")]))
        el += [Paragraph("Melhores publicações", H2), tb, Spacer(1, 4)]
    el.append(Paragraph(_esc(d.get("comentario_melhores_publicacoes")), BODY))

    for title, key in (("Principais aprendizados", "principais_aprendizados"), ("Oportunidades identificadas", "oportunidades"),
                       ("Recomendações", "recomendacoes"), ("Objetivos do próximo mês", "objetivos_proximo_mes")):
        el.append(KeepTogether([Paragraph(title, H2), *_bullets(d.get(key))]))
    if d.get("limitacoes_dos_dados"):
        el += [Spacer(1, 10), Paragraph("<b>Sobre os dados:</b> " + _esc(d["limitacoes_dos_dados"]), SMALL)]
    doc.build(el, onFirstPage=_decor, onLaterPages=_decor)
    return buf.getvalue()
