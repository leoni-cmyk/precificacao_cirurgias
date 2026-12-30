from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
import re
import unicodedata

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from config import COR_DESTAQUE, COR_PRIMARIA, NOME_INSTITUICAO, PDF_OUTPUT_DIR, SAVE_PDF_TO_DISK


def brl(valor) -> str:
    try:
        v = float(valor or 0.0)
    except (TypeError, ValueError):
        v = 0.0
    texto = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {texto}"


def pct(valor) -> str:
    try:
        v = float(valor or 0.0)
    except (TypeError, ValueError):
        v = 0.0
    return f"{v:.2f}%".replace(".", ",")


def _txt(val, fallback: str = "—") -> str:
    if val is None or str(val).strip() == "":
        return fallback
    return escape(str(val).strip())


def gerar_nome_arquivo_pdf(estudo: dict) -> str:
    codigo = re.sub(r"[^A-Za-z0-9_-]", "", str(estudo.get("codigo", "PREC")))
    versao = re.sub(r"[^A-Za-z0-9_-]", "", str(estudo.get("versao", "v1")))
    nome_raw = str(estudo.get("nome_procedimento", "procedimento"))
    nome_norm = unicodedata.normalize("NFKD", nome_raw).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9]+", "_", nome_norm).strip("_").lower()[:40] or "estudo"
    return f"{codigo}_{versao}_{slug}.pdf"


class NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(total)
            super().showPage()
        super().save()

    def _draw_footer(self, page_count: int):
        width, _ = A4
        self.saveState()
        self.setStrokeColor(colors.HexColor("#CBD5E1"))
        self.setLineWidth(0.5)
        self.line(16 * mm, 13 * mm, width - 16 * mm, 13 * mm)
        self.setFont("Helvetica", 7.5)
        self.setFillColor(colors.HexColor("#64748B"))
        emitido = datetime.now().strftime("%d/%m/%Y %H:%M")
        self.drawString(16 * mm, 9 * mm, f"Sistema de Precificação Hospitalar  |  Emitido em {emitido}")
        self.drawRightString(width - 16 * mm, 9 * mm, f"Página {self._pageNumber} de {page_count}")
        self.restoreState()


def gerar_pdf_fechamento(
    estudo: dict,
    simulacao: dict,
    itens_extras: list[dict] | None = None,
    cenarios: list[dict] | None = None,
    nome_hospital: str = NOME_INSTITUICAO,
) -> tuple[bytes, str]:
    """
    Gera o PDF de fechamento em memoria e retorna (pdf_bytes, nome_arquivo).
    Se SAVE_PDF_TO_DISK=True no config.py, grava tambem uma copia em data/pdfs/.
    """
    itens_extras = itens_extras or []
    cenarios = cenarios or []
    buffer = BytesIO()

    PRIMARIA = colors.HexColor(COR_PRIMARIA)
    DESTAQUE = colors.HexColor(COR_DESTAQUE)
    FUNDO_CARD = colors.HexColor("#F1F5F9")
    FUNDO_OK = colors.HexColor("#ECFDF5")
    BORDA = colors.HexColor("#CBD5E1")
    TEXTO = colors.HexColor("#0F172A")
    MUTED = colors.HexColor("#475569")

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=f"Fechamento {estudo.get('codigo', '')} {estudo.get('versao', '')}".strip(),
        author=estudo.get("responsavel") or nome_hospital,
    )

    styles = getSampleStyleSheet()
    s_inst = ParagraphStyle("inst", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, textColor=colors.HexColor("#E0F2FE"), leading=11)
    s_titulo = ParagraphStyle("titulo", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=14, textColor=colors.white, leading=17)
    s_sub = ParagraphStyle("sub", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#DBEAFE"), leading=11)
    s_sec = ParagraphStyle("sec", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=10, textColor=PRIMARIA, spaceBefore=10, spaceAfter=4)
    s_label = ParagraphStyle("label", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7, textColor=MUTED, leading=9)
    s_val = ParagraphStyle("val", parent=styles["Normal"], fontName="Helvetica", fontSize=8.8, textColor=TEXTO, leading=11.5)
    s_kpi_lbl = ParagraphStyle("kpi_lbl", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.2, textColor=MUTED, leading=9, alignment=1)
    s_kpi_val = ParagraphStyle("kpi_val", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=11, textColor=PRIMARIA, leading=14, alignment=1)
    s_kpi_dest = ParagraphStyle("kpi_dest", parent=s_kpi_val, textColor=DESTAQUE, fontSize=12)
    s_tbl_h = ParagraphStyle("tbl_h", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.6, textColor=colors.white, leading=9.5)
    s_tbl_c = ParagraphStyle("tbl_c", parent=styles["Normal"], fontName="Helvetica", fontSize=7.8, textColor=TEXTO, leading=10)
    s_tbl_r = ParagraphStyle("tbl_r", parent=s_tbl_c, alignment=2)
    s_obs = ParagraphStyle("obs", parent=styles["Normal"], fontName="Helvetica", fontSize=8.2, textColor=TEXTO, leading=11.5)

    largura_util = A4[0] - 32 * mm
    story = []

    # 1. Banner de cabeçalho
    codigo_ver = f"{_txt(estudo.get('codigo'))} {_txt(estudo.get('versao'), '')}".strip()
    status_txt = _txt(estudo.get("status"), "Finalizado").upper()
    finalizado_em = _txt(estudo.get("finalizado_em"), datetime.now().strftime("%d/%m/%Y %H:%M"))

    header_tbl = Table(
        [[
            [
                Paragraph(_txt(nome_hospital), s_inst),
                Spacer(1, 2),
                Paragraph(f"Relatório de Precificação — {codigo_ver}", s_titulo),
                Paragraph(f"Procedimento: {_txt(estudo.get('nome_procedimento'))}", s_sub),
            ],
            [
                Paragraph("STATUS DO ESTUDO", ParagraphStyle("st_l", parent=s_inst, alignment=2, fontSize=7)),
                Paragraph(status_txt, ParagraphStyle("st_v", parent=s_titulo, alignment=2, fontSize=11)),
                Paragraph(finalizado_em, ParagraphStyle("st_d", parent=s_sub, alignment=2, fontSize=7.5)),
            ],
        ]],
        colWidths=[largura_util * 0.72, largura_util * 0.28],
    )
    header_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PRIMARIA),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.append(header_tbl)
    story.append(Spacer(1, 6))

    # 2. Identificação do procedimento
    story.append(Paragraph("1. Identificação do Procedimento", s_sec))

    def cel(rotulo: str, valor):
        return [Paragraph(rotulo.upper(), s_label), Paragraph(_txt(valor), s_val)]

    dados_grid = [
        [cel("Procedimento", estudo.get("nome_procedimento")), cel("Código TUSS / SIGTAP", estudo.get("codigo_tuss")), cel("Especialidade", estudo.get("especialidade"))],
        [cel("Sala / Setor Cirúrgico", estudo.get("sala_setor")), cel("Porte Anestésico", estudo.get("porte_anestesico")), cel("Modalidade", estudo.get("modalidade"))],
        [cel("Convênio / Tabela Ref.", estudo.get("convenio")), cel("Data de Referência", estudo.get("data_referencia")), cel("Responsável", estudo.get("responsavel"))],
    ]
    t_info = Table(dados_grid, colWidths=[largura_util * 0.44, largura_util * 0.28, largura_util * 0.28])
    t_info.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, BORDA),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_info)

    # 3. KPIs de fechamento
    story.append(Paragraph("2. Resumo Financeiro e Preço Fechado", s_sec))
    kpis = [[
        [Paragraph("CUSTO TOTAL NO PACOTE", s_kpi_lbl), Paragraph(brl(simulacao.get("custo_total_pacote")), s_kpi_val)],
        [Paragraph("MARGEM APLICADA", s_kpi_lbl), Paragraph(pct(simulacao.get("margem_pct")), s_kpi_val)],
        [Paragraph("LUCRO BRUTO EST.", s_kpi_lbl), Paragraph(brl(simulacao.get("lucro_estimado")), s_kpi_val)],
        [Paragraph("PREÇO SUGERIDO", s_kpi_lbl), Paragraph(brl(simulacao.get("preco_sugerido")), s_kpi_dest)],
    ]]
    t_kpi = Table(kpis, colWidths=[largura_util / 4.0] * 4)
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (2, 0), FUNDO_CARD),
        ("BACKGROUND", (3, 0), (3, 0), FUNDO_OK),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDA),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, BORDA),
        ("LINEABOVE", (3, 0), (3, 0), 2.0, DESTAQUE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(t_kpi)
    story.append(Spacer(1, 6))

    # 4. Composição de custos
    story.append(Paragraph("3. Composição de Custos e Parâmetros da Simulação", s_sec))
    linhas_comp = [
        [Paragraph("Componente de Custo", s_tbl_h), Paragraph("Parâmetro / Base", s_tbl_h), Paragraph("Valor (R$)", ParagraphStyle("th_r", parent=s_tbl_h, alignment=2))],
        [Paragraph("Base BI + Kits Padrão (Mat/Med)", s_tbl_c), Paragraph(_txt(simulacao.get("resumo_base"), "Consumo padrão revisado"), s_tbl_c), Paragraph(brl(simulacao.get("custo_base_kits")), s_tbl_r)],
        [Paragraph("Itens Extras no Pacote (Mat/Med, Taxas)", s_tbl_c), Paragraph("Adicionados na Revisão Hospitalar", s_tbl_c), Paragraph(brl(simulacao.get("custo_extras_pacote")), s_tbl_r)],
        [Paragraph("OPME incluída no Pacote", s_tbl_c), Paragraph("Compõe o valor fechado", s_tbl_c), Paragraph(brl(simulacao.get("custo_opme_pacote")), s_tbl_r)],
        [Paragraph("Tempo de Sala / Taxa Operacional", s_tbl_c), Paragraph(f"{_txt(simulacao.get('tempo_sala_min'), '0')} min", s_tbl_c), Paragraph(brl(simulacao.get("custo_sala")), s_tbl_r)],
        [Paragraph("Diárias / Apartamento", s_tbl_c), Paragraph(f"{_txt(simulacao.get('qtde_diarias'), '0')} diária(s)", s_tbl_c), Paragraph(brl(simulacao.get("custo_diarias")), s_tbl_r)],
        [Paragraph("Impostos / Glosa / Taxas Comerciais", s_tbl_c), Paragraph(pct(simulacao.get("impostos_pct")), s_tbl_c), Paragraph(brl(simulacao.get("valor_impostos")), s_tbl_r)],
        [Paragraph("<b>TOTAL DE CUSTO DO PACOTE</b>", s_tbl_c), Paragraph("", s_tbl_c), Paragraph(f"<b>{brl(simulacao.get('custo_total_pacote'))}</b>", s_tbl_r)],
    ]

    tem_opme_fora = float(simulacao.get("custo_opme_fora_pacote") or 0) > 0
    if tem_opme_fora:
        linhas_comp.append([
            Paragraph("<i>Informativo — OPME fora do pacote</i>", s_tbl_c),
            Paragraph("Faturamento / repasse à parte", s_tbl_c),
            Paragraph(brl(simulacao.get("custo_opme_fora_pacote")), s_tbl_r),
        ])

    t_comp = Table(linhas_comp, colWidths=[largura_util * 0.44, largura_util * 0.34, largura_util * 0.22], repeatRows=1)
    comp_style = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARIA),
        ("GRID", (0, 0), (-1, -1), 0.4, BORDA),
        ("ROWBACKGROUNDS", (0, 1), (-1, 6), [colors.white, FUNDO_CARD]),
        ("BACKGROUND", (0, 7), (-1, 7), colors.HexColor("#E2E8F0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    if tem_opme_fora:
        comp_style.append(("BACKGROUND", (0, 8), (-1, 8), colors.HexColor("#FFFBEB")))
    t_comp.setStyle(TableStyle(comp_style))
    story.append(t_comp)

    # 5. Itens Extras e OPME (opcional)
    if itens_extras:
        story.append(Paragraph("4. Detalhamento — Itens Extras e OPME", s_sec))
        linhas_it = [[
            Paragraph("Categoria", s_tbl_h),
            Paragraph("Descrição / Código", s_tbl_h),
            Paragraph("No Pacote?", ParagraphStyle("th_c", parent=s_tbl_h, alignment=1)),
            Paragraph("Qtd", ParagraphStyle("th_r", parent=s_tbl_h, alignment=2)),
            Paragraph("Unit. (R$)", ParagraphStyle("th_r", parent=s_tbl_h, alignment=2)),
            Paragraph("Subtotal (R$)", ParagraphStyle("th_r", parent=s_tbl_h, alignment=2)),
        ]]
        for it in itens_extras:
            qtd = float(it.get("quantidade") or 0)
            unit = float(it.get("custo_unitario") or 0)
            sub = float(it.get("subtotal", qtd * unit))
            no_pac = "Sim" if it.get("incluir_no_pacote", True) else "Não"
            desc = _txt(it.get("descricao"))
            if it.get("codigo"):
                desc = f"{desc} ({_txt(it.get('codigo'))})"
            linhas_it.append([
                Paragraph(_txt(it.get("categoria")), s_tbl_c),
                Paragraph(desc, s_tbl_c),
                Paragraph(no_pac, ParagraphStyle("tc", parent=s_tbl_c, alignment=1)),
                Paragraph(f"{qtd:g}".replace(".", ","), s_tbl_r),
                Paragraph(brl(unit), s_tbl_r),
                Paragraph(brl(sub), s_tbl_r),
            ])
        t_it = Table(
            linhas_it,
            colWidths=[largura_util * 0.19, largura_util * 0.35, largura_util * 0.10, largura_util * 0.08, largura_util * 0.14, largura_util * 0.14],
            repeatRows=1,
        )
        t_it.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), DESTAQUE),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDA),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, FUNDO_CARD]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        story.append(t_it)

    # 6. Comparativo de cenários (opcional)
    if cenarios:
        prox_num = 5 if itens_extras else 4
        story.append(Paragraph(f"{prox_num}. Comparativo de Cenários", s_sec))
        linhas_cen = [[
            Paragraph("Cenário", s_tbl_h),
            Paragraph("Margem", ParagraphStyle("th_r", parent=s_tbl_h, alignment=2)),
            Paragraph("Preço Sugerido", ParagraphStyle("th_r", parent=s_tbl_h, alignment=2)),
            Paragraph("Lucro Estimado", ParagraphStyle("th_r", parent=s_tbl_h, alignment=2)),
        ]]
        for c in cenarios:
            linhas_cen.append([
                Paragraph(_txt(c.get("nome")), s_tbl_c),
                Paragraph(pct(c.get("margem_pct")), s_tbl_r),
                Paragraph(brl(c.get("preco_sugerido")), s_tbl_r),
                Paragraph(brl(c.get("lucro_estimado")), s_tbl_r),
            ])
        t_cen = Table(linhas_cen, colWidths=[largura_util * 0.34, largura_util * 0.18, largura_util * 0.24, largura_util * 0.24], repeatRows=1)
        t_cen.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PRIMARIA),
            ("GRID", (0, 0), (-1, -1), 0.4, BORDA),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, FUNDO_CARD]),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        story.append(t_cen)

    # 7. Observações e assinaturas
    obs_num = 4 + (1 if itens_extras else 0) + (1 if cenarios else 0)
    obs = estudo.get("observacoes") or simulacao.get("observacoes_fechamento")
    story.append(Paragraph(f"{obs_num}. Observações e Premissas Registradas", s_sec))
    obs_box = Table([[Paragraph(_txt(obs, "Nenhuma observação adicional registrada."), s_obs)]], colWidths=[largura_util])
    obs_box.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.4, BORDA),
        ("BACKGROUND", (0, 0), (-1, -1), FUNDO_CARD),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(obs_box)
    story.append(Spacer(1, 18))

    ass_tbl = Table(
        [
            [Paragraph("", s_label), Paragraph("", s_label), Paragraph("", s_label)],
            [
                Paragraph("Responsável pelo Estudo", ParagraphStyle("as", parent=s_label, alignment=1)),
                Paragraph("", s_label),
                Paragraph("Aprovação / Diretoria", ParagraphStyle("as", parent=s_label, alignment=1)),
            ],
        ],
        colWidths=[largura_util * 0.44, largura_util * 0.12, largura_util * 0.44],
    )
    ass_tbl.setStyle(TableStyle([
        ("LINEABOVE", (0, 1), (0, 1), 0.6, MUTED),
        ("LINEABOVE", (2, 1), (2, 1), 0.6, MUTED),
        ("TOPPADDING", (0, 1), (-1, 1), 4),
    ]))
    story.append(ass_tbl)

    doc.build(story, canvasmaker=NumberedCanvas)
    pdf_bytes = buffer.getvalue()
    nome_arquivo = gerar_nome_arquivo_pdf(estudo)

    if SAVE_PDF_TO_DISK:
        destino = Path(PDF_OUTPUT_DIR)
        destino.mkdir(parents=True, exist_ok=True)
        (destino / nome_arquivo).write_bytes(pdf_bytes)

    return pdf_bytes, nome_arquivo
