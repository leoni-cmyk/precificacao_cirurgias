"""
Núcleo de regras de negócio — Precificação de Pacotes Cirúrgicos (HCTCO)
Espelha o padrão de organização do custos_core.py (Dash-Custos).
"""
import io
import re
from datetime import datetime

import numpy as np
import pandas as pd

# ======================================================================
# Formatação pt-BR (compatível com custos_core.py)
# ======================================================================
def brl(v: float | int | None) -> str:
    if v is None or pd.isna(v):
        return "R$ 0,00"
    s = f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def num_br(v: float | int | None, casas: int = 2) -> str:
    if v is None or pd.isna(v):
        return "0"
    s = f"{float(v):,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s


def pct(parte: float, total: float) -> str:
    if not total:
        return "0,0%"
    return f"{(parte / total) * 100:.1f}%".replace(".", ",")


# ======================================================================
# Mapeamento de colunas do BI (mesma assinatura de cc.auto_mapear)
# ======================================================================
CAMPOS_BI = [
    ("atendimento", "Atendimento", True, ["atendimento", "cd_atendimento", "cod_atendimento"]),
    ("dt_atendimento", "DT Atendimento", False, ["dt atendimento", "data atendimento", "dt_atendimento"]),
    ("especialidade", "Especialidade", False, ["especialidade"]),
    ("cd_produto", "CD Produto", True, ["cd produto", "cd_produto", "cod produto", "codigo", "código"]),
    ("produto", "Produto", True, ["produto", "descricao", "descrição", "item"]),
    ("dt_movimentacao", "DT Movimentação", False, ["dt movimentacao", "dt movimentação", "competencia", "periodo"]),
    ("estoque", "Estoque / Farmácia", True, ["estoque", "farmacia", "farmácia"]),
    ("setor_destino", "Setor Destino", False, ["setor destino", "setor_destino", "destino"]),
    ("qt_consumido", "QT Consumido", True, ["qt consumido", "qt_consumido", "quantidade", "qtd", "qtde"]),
    ("vl_unitario", "VL Unitário", False, ["vl unitario", "vl_unitario", "valor unitario", "custo unitario"]),
    ("vl_total", "VL Total", True, ["vl total", "vl_total", "valor total", "custo total"]),
    ("procedimento", "Procedimento / Pacote", False, ["procedimento", "cirurgia", "pacote"]),
    ("categoria", "Categoria (Mat/Med/OPME)", False, ["categoria", "classe", "grupo", "tipo"]),
]

CATEGORIAS_ITEM = ["A Classificar", "Material", "Medicamento", "OPME", "Outro"]


def _limpar_txt(s: str) -> str:
    s = str(s).strip().lower()
    for grupo, dest in [("áàãâ", "a"), ("éê", "e"), ("í", "i"), ("óôõ", "o"), ("ú", "u"), ("ç", "c")]:
        for ch in grupo:
            s = s.replace(ch, dest)
    return re.sub(r"\s+", " ", s)


def _limpar_codigo(val) -> str:
    if pd.isna(val):
        return ""
    s = str(val).strip()
    if re.fullmatch(r"\d+\.0+", s):
        return s.split(".")[0]
    return s


def auto_mapear(colunas, campos) -> dict:
    norm_cols = {_limpar_txt(c): c for c in colunas}
    mapa = {}
    for ch, _, _, aliases in campos:
        achado = None
        for al in aliases:
            al_n = _limpar_txt(al)
            if al_n in norm_cols:
                achado = norm_cols[al_n]
                break
        if achado is None:
            for al in aliases:
                al_n = _limpar_txt(al)
                for col_n, col_orig in norm_cols.items():
                    if al_n in col_n:
                        achado = col_orig
                        break
                if achado:
                    break
        mapa[ch] = achado
    return mapa


# ======================================================================
# Normalização e Diagnóstico de Qualidade do BI
# ======================================================================
def normalizar_bi(raw: pd.DataFrame, mapa: dict, procedimento_padrao: str = "Cateterismo") -> tuple[pd.DataFrame, dict]:
    """Limpa rodapés do BI, padroniza chaves (CD Produto) e marca anomalias."""
    total_raw = len(raw)
    df = pd.DataFrame()
    for ch, _, _, _ in CAMPOS_BI:
        col = mapa.get(ch)
        df[ch] = raw[col] if col else np.nan

    # Descarta linhas vazias e rodapés do tipo "Filtros aplicados: ..."
    cd_num = pd.to_numeric(df["cd_produto"], errors="coerce")
    mask_valido = cd_num.notna() & df["atendimento"].notna() & df["produto"].notna()
    descartadas = int((~mask_valido).sum())
    df = df[mask_valido].copy()

    df["cd_produto"] = df["cd_produto"].apply(_limpar_codigo)
    df["atendimento"] = df["atendimento"].apply(_limpar_codigo)
    df["produto"] = df["produto"].astype(str).str.strip()

    df["estoque"] = df["estoque"].fillna("Não informado").astype(str).str.strip()
    df.loc[df["estoque"] == "", "estoque"] = "Não informado"

    sd = df["setor_destino"].fillna("").astype(str).str.strip()
    df["flag_setor_vazio"] = sd == ""
    df["setor_destino"] = sd.replace("", "Não informado no BI")

    df["especialidade"] = df["especialidade"].fillna("Não informado").astype(str).str.strip()
    df["procedimento"] = (
        df["procedimento"].fillna(procedimento_padrao).astype(str).str.strip()
        if mapa.get("procedimento")
        else procedimento_padrao
    )
    df["categoria_bi"] = (
        df["categoria"].fillna("A Classificar").astype(str).str.strip()
        if mapa.get("categoria")
        else "A Classificar"
    )
    df.drop(columns=["categoria"], inplace=True)

    df["dt_movimentacao"] = df["dt_movimentacao"].fillna("Sem competência").astype(str).str.strip()
    df["dt_atendimento"] = pd.to_datetime(df["dt_atendimento"], errors="coerce")

    for col in ("qt_consumido", "vl_unitario", "vl_total"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    # Flags de auditoria (não apaga o registro, apenas sinaliza)
    df["flag_qt_zero"] = df["qt_consumido"] <= 0
    if mapa.get("vl_unitario"):
        calc = df["qt_consumido"] * df["vl_unitario"]
        df["flag_divergencia_vl"] = (df["vl_total"] - calc).abs() > 0.01
    else:
        df["flag_divergencia_vl"] = False

    meta = {
        "total_raw": total_raw,
        "linhas_validas": len(df),
        "linhas_descartadas": descartadas,
    }
    return df.reset_index(drop=True), meta


def diagnostico_bi(df: pd.DataFrame) -> dict:
    """Audita inconsistências financeiras e cadastrais da base consolidada."""
    if df is None or df.empty:
        return {}

    df_qt_zero = df[df["flag_qt_zero"]]
    df_div = df[df["flag_divergencia_vl"]]
    df_sd_vazio = df[df["flag_setor_vazio"]]

    # Produtos com VL Unitário variando mais de 1,5x entre linhas
    pos_vu = df[df["vl_unitario"] > 0]
    var_vu = (
        pos_vu.groupby(["cd_produto", "produto"], as_index=False)
        .agg(vu_min=("vl_unitario", "min"), vu_max=("vl_unitario", "max"), n_linhas=("vl_unitario", "count"))
    )
    var_vu["razao_max_min"] = np.where(var_vu["vu_min"] > 0, var_vu["vu_max"] / var_vu["vu_min"], np.nan)
    var_vu = var_vu[var_vu["razao_max_min"] > 1.5].sort_values("razao_max_min", ascending=False)

    conflitos_cd = int((df.groupby("cd_produto")["produto"].nunique() > 1).sum())
    conflitos_desc = int((df.groupby("produto")["cd_produto"].nunique() > 1).sum())

    return {
        "n_linhas": len(df),
        "n_atendimentos": int(df["atendimento"].nunique()),
        "n_produtos": int(df["cd_produto"].nunique()),
        "n_qt_zero": len(df_qt_zero),
        "vl_qt_zero": float(df_qt_zero["vl_total"].sum()),
        "n_divergencias": len(df_div),
        "pct_divergencias": (len(df_div) / len(df) * 100.0) if len(df) else 0.0,
        "vl_total_bi": float(df["vl_total"].sum()),
        "vl_qt_x_unit": float((df["qt_consumido"] * df["vl_unitario"]).sum()),
        "n_setor_vazio": len(df_sd_vazio),
        "n_produtos_vu_anomalo": len(var_vu),
        "df_vu_anomalo": var_vu.reset_index(drop=True),
        "conflitos_cd_desc": conflitos_cd + conflitos_desc,
    }


# ======================================================================
# Estatísticas do BI (Média/Mediana por Atendimento + Custo Ponderado)
# ======================================================================
def calcular_estatisticas_bi(
    df: pd.DataFrame,
    procedimento: str,
    atendimentos_sel: list[str] | None = None,
    ignorar_qt_zero_preco: bool = True,
) -> pd.DataFrame:
    """
    Agrega o consumo por (cd_produto, produto, estoque) considerando TODOS os
    N atendimentos do procedimento (preenchendo ausências com zero) e calcula o
    custo unitário pela média ponderada: SUM(VL Total) / SUM(QT Consumido).
    """
    base = df[df["procedimento"] == procedimento].copy()
    if atendimentos_sel:
        base = base[base["atendimento"].isin(atendimentos_sel)]
    if base.empty:
        return pd.DataFrame()

    todos_atend = sorted(base["atendimento"].unique())
    n_atend = len(todos_atend)

    preco_base = base[base["qt_consumido"] > 0] if ignorar_qt_zero_preco else base
    preco_prod = (
        preco_base.groupby("cd_produto", as_index=False)
        .agg(qt_tot_preco=("qt_consumido", "sum"), vl_tot_preco=("vl_total", "sum"))
    )
    preco_prod["vl_unit_ponderado"] = np.where(
        preco_prod["qt_tot_preco"] > 0,
        preco_prod["vl_tot_preco"] / preco_prod["qt_tot_preco"],
        0.0,
    )

    vu_simples = base.groupby("cd_produto")["vl_unitario"].mean().rename("vl_unit_simples_bi")
    cat_bi = base.groupby("cd_produto")["categoria_bi"].first().rename("categoria_bi")

    chaves = base[["cd_produto", "produto", "estoque"]].drop_duplicates().sort_values(["produto", "estoque"])
    cons = base.groupby(["cd_produto", "produto", "estoque", "atendimento"], as_index=False)["qt_consumido"].sum()
    pv = cons.pivot(index=["cd_produto", "produto", "estoque"], columns="atendimento", values="qt_consumido")
    pv = pv.reindex(index=pd.MultiIndex.from_frame(chaves), columns=todos_atend, fill_value=0.0).fillna(0.0)

    res = pd.DataFrame({
        "cd_produto": pv.index.get_level_values(0),
        "produto": pv.index.get_level_values(1),
        "estoque": pv.index.get_level_values(2),
        "n_atend_total": n_atend,
        "n_atend_com_uso": (pv > 0).sum(axis=1).values,
        "media_bi": pv.mean(axis=1).values,
        "mediana_bi": pv.median(axis=1).values,
        "min_bi": pv.min(axis=1).values,
        "max_bi": pv.max(axis=1).values,
    })
    res["freq_uso_pct"] = (res["n_atend_com_uso"] / n_atend * 100.0) if n_atend else 0.0

    res = res.merge(preco_prod[["cd_produto", "vl_unit_ponderado"]], on="cd_produto", how="left")
    res = res.merge(vu_simples, on="cd_produto", how="left")
    res = res.merge(cat_bi, on="cd_produto", how="left")

    res["preco_sem_qt_pos"] = res["vl_unit_ponderado"].isna() | (res["vl_unit_ponderado"] <= 0)
    res["vl_unit_ponderado"] = np.where(res["preco_sem_qt_pos"], res["vl_unit_simples_bi"], res["vl_unit_ponderado"])
    res["custo_bi_medio"] = res["media_bi"] * res["vl_unit_ponderado"]
    res["custo_bi_simples_ref"] = res["media_bi"] * res["vl_unit_simples_bi"]
    return res.reset_index(drop=True)


# ======================================================================
# Trilha Separada: Média BI vs. Ajuste Assistencial
# ======================================================================
COLUNAS_AJUSTES = [
    "procedimento", "cd_produto", "estoque", "categoria",
    "qtde_aprovada", "vl_unit_override", "justificativa", "revisado_em",
]


def tabela_ajustes_vazia() -> pd.DataFrame:
    return pd.DataFrame(columns=COLUNAS_AJUSTES)


def aplicar_ajustes_assistenciais(df_est: pd.DataFrame, df_ajustes: pd.DataFrame, procedimento: str) -> pd.DataFrame:
    """Mescla estatística imutável do BI com as sobrescritas assistenciais salvas."""
    if df_est.empty:
        return pd.DataFrame()

    aj = (
        df_ajustes[df_ajustes["procedimento"] == procedimento].copy()
        if df_ajustes is not None and not df_ajustes.empty
        else tabela_ajustes_vazia()
    )
    aj = aj.drop_duplicates(subset=["cd_produto", "estoque"], keep="last")

    df = df_est.merge(
        aj[["cd_produto", "estoque", "categoria", "qtde_aprovada", "vl_unit_override", "justificativa", "revisado_em"]],
        on=["cd_produto", "estoque"],
        how="left",
    )
    df["categoria"] = df["categoria"].fillna(df["categoria_bi"]).fillna("A Classificar")
    df["qtde_aprovada"] = pd.to_numeric(df["qtde_aprovada"], errors="coerce").fillna(df["media_bi"])
    df["vl_unit_override"] = pd.to_numeric(df["vl_unit_override"], errors="coerce")
    df["justificativa"] = df["justificativa"].fillna("").astype(str)

    df["vl_unit_efetivo"] = np.where(
        df["vl_unit_override"].notna(),
        df["vl_unit_override"],
        df["vl_unit_ponderado"],
    )
    alterou_qt = (df["qtde_aprovada"] - df["media_bi"]).abs() > 1e-4
    alterou_vl = df["vl_unit_override"].notna() & ((df["vl_unit_override"] - df["vl_unit_ponderado"]).abs() > 1e-4)
    df["origem"] = np.where(alterou_qt | alterou_vl, "Ajuste Assistencial", "BI (Média)")

    df["custo_aprovado"] = df["qtde_aprovada"] * df["vl_unit_efetivo"]
    df["delta_custo"] = df["custo_aprovado"] - df["custo_bi_medio"]
    return df.reset_index(drop=True)


def extrair_ajustes_para_salvar(df_editado: pd.DataFrame, df_ajustes_atual: pd.DataFrame, procedimento: str) -> pd.DataFrame:
    """Atualiza apenas os registros do procedimento atual, preservando os demais."""
    base = (
        df_ajustes_atual[df_ajustes_atual["procedimento"] != procedimento].copy()
        if df_ajustes_atual is not None and not df_ajustes_atual.empty
        else tabela_ajustes_vazia()
    )
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")

    novos = pd.DataFrame({
        "procedimento": procedimento,
        "cd_produto": df_editado["cd_produto"].astype(str),
        "estoque": df_editado["estoque"].astype(str),
        "categoria": df_editado["categoria"].fillna("A Classificar").astype(str),
        "qtde_aprovada": pd.to_numeric(df_editado["qtde_aprovada"], errors="coerce").fillna(0.0),
        "vl_unit_override": pd.to_numeric(df_editado["vl_unit_override"], errors="coerce"),
        "justificativa": df_editado["justificativa"].fillna("").astype(str).str.strip(),
        "revisado_em": agora,
    })
    return pd.concat([base, novos], ignore_index=True)


# ======================================================================
# Parâmetros Iniciais e Kits de Uso Coletivo (base: planilha teste.xlsx)
# ======================================================================
def parametros_iniciais() -> dict:
    return {
        "diarias": pd.DataFrame([
            {"tipo": "Apartamento", "valor_diaria": 1416.24, "obs": "Referência planilha Cateterismo"},
            {"tipo": "CTI", "valor_diaria": 2342.92, "obs": "Referência planilha Cateterismo"},
            {"tipo": "Enfermaria", "valor_diaria": 0.00, "obs": "A preencher (ou importar do Dash-Custos)"},
        ]),
        "salas": pd.DataFrame([
            {"sala": "Hemodinâmica", "valor_minuto": 14.11, "obs": "Referência planilha Cateterismo"},
            {"sala": "Centro Cirúrgico Geral", "valor_minuto": 0.00, "obs": "A preencher (ou importar do Dash-Custos)"},
        ]),
    }


def kits_coletivo_iniciais() -> pd.DataFrame:
    return pd.DataFrame([
        {"kit": "Uso Coletivo Padrão", "descricao": "LUVA DE PROCEDIMENTO PARA USO HOSPITALAR LATEX COM PO MEDIA", "qtde": 10.0, "valor_unit": 0.21},
        {"kit": "Uso Coletivo Padrão", "descricao": "MASCARA CIRURGICA DESCARTAVEL COM ELASTICO", "qtde": 10.0, "valor_unit": 0.09},
        {"kit": "Uso Coletivo Padrão", "descricao": "TOUCA BRANCA DESCARTAVEL", "qtde": 6.0, "valor_unit": 0.05},
        {"kit": "Uso Coletivo Padrão", "descricao": "SAPATILHA CIRURGICA BRANCA DESCARTAVEL", "qtde": 6.0, "valor_unit": 0.11},
        {"kit": "Uso Coletivo Padrão", "descricao": "ESPARADRAPO COMUM 10 X 4,5 (DESCARPACK / POLARFIX / NEVE / MISSNER / CREMER)", "qtde": 0.6, "valor_unit": 7.40},
    ])


def itens_extras_vazio() -> pd.DataFrame:
    return pd.DataFrame(columns=["procedimento", "categoria", "codigo", "descricao", "qtde", "valor_unit", "obs"])


# ======================================================================
# Motor de Cálculo do Pacote Cirúrgico e Exportação
# ======================================================================
def calcular_resumo_pacote(
    total_diarias: float,
    total_tempo_sala: float,
    total_taxas: float,
    total_materiais: float,
    total_medicamentos: float,
    total_opme: float,
    total_uso_coletivo: float,
    total_exames: float,
    total_a_classificar: float,
    margem_pct: float,
    impostos_pct: float = 0.0,
    glosa_pct: float = 0.0,
    honorarios_repassados: float = 0.0,
) -> dict:
    """
    Fórmula de margem bruta sobre venda:
        Preço Pacote = Custo Total / (1 - Margem - Impostos - Glosa)
    Honorários repassados (quando externos ao pacote) somam ao preço final.
    """
    componentes = {
        "Diárias": float(total_diarias),
        "Tempo Cirúrgico": float(total_tempo_sala),
        "Taxas / Equipamentos": float(total_taxas),
        "Materiais": float(total_materiais),
        "Medicamentos": float(total_medicamentos),
        "OPME": float(total_opme),
        "A Classificar (BI)": float(total_a_classificar),
        "Uso Coletivo (Kits)": float(total_uso_coletivo),
        "Exames / SADT": float(total_exames),
    }
    custo_total = sum(componentes.values())
    divisor = 1.0 - (margem_pct + impostos_pct + glosa_pct)
    if divisor <= 0:
        raise ValueError("A soma de Margem + Impostos + Provisão de Glosa deve ser menor que 100%.")

    preco_pacote = custo_total / divisor if custo_total > 0 else 0.0
    impostos_rs = preco_pacote * impostos_pct
    glosa_rs = preco_pacote * glosa_pct
    lucro_esperado = preco_pacote - custo_total - impostos_rs - glosa_rs
    markup_pct = ((preco_pacote / custo_total) - 1.0) * 100.0 if custo_total > 0 else 0.0

    return {
        "componentes": componentes,
        "custo_total": custo_total,
        "preco_pacote": preco_pacote,
        "impostos_rs": impostos_rs,
        "glosa_rs": glosa_rs,
        "lucro_esperado": lucro_esperado,
        "honorarios_repassados": float(honorarios_repassados),
        "preco_final": preco_pacote + float(honorarios_repassados),
        "markup_pct": markup_pct,
    }


def gerar_excel_orcamento(
    procedimento: str,
    resumo: dict,
    df_itens_bi: pd.DataFrame,
    df_extras: pd.DataFrame,
    df_kits: pd.DataFrame,
    meta_sim: dict,
) -> bytes:
    """Exporta memória de cálculo completa em .xlsx multi-aba."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_res = pd.DataFrame([
            {"Componente": k, "Valor (R$)": v, "% do Custo": (v / resumo["custo_total"] * 100.0) if resumo["custo_total"] else 0.0}
            for k, v in resumo["componentes"].items()
        ])
        df_res.to_excel(writer, sheet_name="Resumo", index=False)

        pd.DataFrame([meta_sim]).to_excel(writer, sheet_name="Parametros_Simulacao", index=False)
        if not df_itens_bi.empty:
            df_itens_bi.to_excel(writer, sheet_name="Itens_BI_e_Ajustes", index=False)
        if not df_extras.empty:
            df_extras.to_excel(writer, sheet_name="Itens_Extras", index=False)
        if not df_kits.empty:
            df_kits.to_excel(writer, sheet_name="Kits_Uso_Coletivo", index=False)
    return buf.getvalue()


def gerar_pdf_orcamento(*args, **kwargs):
    """Hook pronto para plugar o mesmo motor de PDF do custos_core.gerar_pdf_relatorio."""
    return None
