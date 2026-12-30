"""
Núcleo de regras de negócio — Sistema de Precificação de Pacotes Cirúrgicos.
Estruturado de forma neutra (sem vínculo institucional), com suporte a
auditoria de base BI, snapshot congelado, versionamento e backup em JSON.
"""
import copy
import io
import json
import re
from datetime import datetime

import numpy as np
import pandas as pd

SCHEMA_VERSION = "2.0"
ESCOPO_TODOS = "Todas as cirurgias"

STATUS_RASCUNHO = "Rascunho"
STATUS_REVISAO = "Em Revisão Assistencial"
STATUS_FINALIZADO = "Finalizado"
STATUS_OPCOES = [STATUS_RASCUNHO, STATUS_REVISAO, STATUS_FINALIZADO]

CATEGORIAS_ITEM = ["A Classificar", "Material", "Medicamento", "OPME", "Outro"]
CATEGORIAS_EXTRAS = ["OPME", "Material", "Medicamento", "Outro"]
MODALIDADES = ["Convênio", "Particular", "Pacote Aberto", "Estudo Interno"]
PORTES_ANESTESICOS = ["Não informado", "01", "02", "03", "04", "05", "06", "07", "08"]

COLUNAS_BI_LIMPO = [
    "atendimento", "dt_atendimento", "especialidade", "cd_produto", "produto",
    "dt_movimentacao", "estoque", "setor_destino", "qt_consumido", "vl_unitario",
    "vl_total", "categoria_bi", "flag_setor_vazio", "flag_qt_zero", "flag_divergencia_vl",
]

COLUNAS_AJUSTES = [
    "cd_produto", "estoque", "categoria", "qtde_aprovada",
    "vl_unit_override", "justificativa", "revisado_em",
]

COLUNAS_EXTRAS = ["categoria", "codigo", "descricao", "qtde", "valor_unit", "obs"]

COLUNAS_KITS_META = ["kit", "escopo", "auto_incluir", "obs"]
COLUNAS_KITS_ITENS = ["kit", "codigo", "descricao", "qtde", "valor_unit"]


# ======================================================================
# Formatação pt-BR e utilitários
# ======================================================================
def agora_str() -> str:
    return datetime.now().strftime("%d/%m/%Y %H:%M")


def brl(v: float | int | None) -> str:
    if v is None or pd.isna(v):
        return "R$ 0,00"
    s = f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def num_br(v: float | int | None, casas: int = 2) -> str:
    if v is None or pd.isna(v):
        return "0"
    return f"{float(v):,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pct(parte: float, total: float) -> str:
    if not total:
        return "0,0%"
    return f"{(parte / total) * 100:.1f}%".replace(".", ",")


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


def _safe_float(val, default: float = 0.0) -> float:
    try:
        if val is None or pd.isna(val):
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


# ======================================================================
# Mapeamento e limpeza da base do BI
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
    ("categoria", "Categoria (Mat/Med/OPME)", False, ["categoria", "classe", "grupo", "tipo"]),
]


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


def tabela_bi_vazia() -> pd.DataFrame:
    return pd.DataFrame(columns=COLUNAS_BI_LIMPO)


def normalizar_bi(raw: pd.DataFrame, mapa: dict) -> tuple[pd.DataFrame, dict]:
    """Limpa rodapés de exportação, ignora dados pessoais e marca anomalias."""
    total_raw = len(raw)
    df = pd.DataFrame()
    for ch, _, _, _ in CAMPOS_BI:
        col = mapa.get(ch)
        df[ch] = raw[col] if col else np.nan

    cd_num = pd.to_numeric(df["cd_produto"], errors="coerce")
    mask_valido = cd_num.notna() & df["atendimento"].notna() & df["produto"].notna()
    descartadas = int((~mask_valido).sum())
    df = df[mask_valido].copy()

    if df.empty:
        meta = {"total_raw": total_raw, "linhas_validas": 0, "linhas_descartadas": descartadas, "tem_bi": False}
        return tabela_bi_vazia(), meta

    df["cd_produto"] = df["cd_produto"].apply(_limpar_codigo)
    df["atendimento"] = df["atendimento"].apply(_limpar_codigo)
    df["produto"] = df["produto"].astype(str).str.strip()

    df["estoque"] = df["estoque"].fillna("Não informado").astype(str).str.strip()
    df.loc[df["estoque"] == "", "estoque"] = "Não informado"

    sd = df["setor_destino"].fillna("").astype(str).str.strip()
    df["flag_setor_vazio"] = sd == ""
    df["setor_destino"] = sd.replace("", "Não informado no BI")

    df["especialidade"] = df["especialidade"].fillna("Não informado").astype(str).str.strip()
    df["categoria_bi"] = (
        df["categoria"].fillna("A Classificar").astype(str).str.strip()
        if mapa.get("categoria")
        else "A Classificar"
    )
    df.loc[df["categoria_bi"] == "", "categoria_bi"] = "A Classificar"
    df.drop(columns=["categoria"], inplace=True)

    df["dt_movimentacao"] = df["dt_movimentacao"].fillna("Sem competência").astype(str).str.strip()
    df["dt_atendimento"] = pd.to_datetime(df["dt_atendimento"], errors="coerce")

    for col in ("qt_consumido", "vl_unitario", "vl_total"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0).astype("float64")

    df["flag_qt_zero"] = df["qt_consumido"] <= 0
    if mapa.get("vl_unitario"):
        calc = df["qt_consumido"] * df["vl_unitario"]
        df["flag_divergencia_vl"] = (df["vl_total"] - calc).abs() > 0.01
    else:
        df["flag_divergencia_vl"] = False

    meta = {
        "total_raw": int(total_raw),
        "linhas_validas": int(len(df)),
        "linhas_descartadas": int(descartadas),
        "tem_bi": True,
    }
    return df[COLUNAS_BI_LIMPO].reset_index(drop=True), meta


def diagnostico_bi(df: pd.DataFrame) -> dict:
    """Retorna diagnóstico 100% serializável em JSON da base limpa."""
    if df is None or df.empty:
        return {
            "n_linhas": 0,
            "n_atendimentos": 0,
            "n_produtos": 0,
            "n_qt_zero": 0,
            "vl_qt_zero": 0.0,
            "n_divergencias": 0,
            "pct_divergencias": 0.0,
            "vl_total_bi": 0.0,
            "vl_qt_x_unit": 0.0,
            "n_setor_vazio": 0,
            "n_produtos_vu_anomalo": 0,
            "produtos_vu_anomalo": [],
            "conflitos_cd_desc": 0,
        }

    df_qt_zero = df[df["flag_qt_zero"].astype(bool)]
    df_div = df[df["flag_divergencia_vl"].astype(bool)]
    df_sd_vazio = df[df["flag_setor_vazio"].astype(bool)]

    pos_vu = df[df["vl_unitario"] > 0]
    if not pos_vu.empty:
        var_vu = (
            pos_vu.groupby(["cd_produto", "produto"], as_index=False)
            .agg(vu_min=("vl_unitario", "min"), vu_max=("vl_unitario", "max"), n_linhas=("vl_unitario", "count"))
        )
        var_vu["razao_max_min"] = np.where(var_vu["vu_min"] > 0, var_vu["vu_max"] / var_vu["vu_min"], np.nan)
        var_vu = var_vu[var_vu["razao_max_min"] > 1.5].sort_values("razao_max_min", ascending=False)
        anomalos = [
            {
                "cd_produto": str(r["cd_produto"]),
                "produto": str(r["produto"]),
                "vu_min": float(r["vu_min"]),
                "vu_max": float(r["vu_max"]),
                "n_linhas": int(r["n_linhas"]),
                "razao_max_min": float(r["razao_max_min"]),
            }
            for _, r in var_vu.iterrows()
        ]
    else:
        anomalos = []

    conflitos_cd = int((df.groupby("cd_produto")["produto"].nunique() > 1).sum())
    conflitos_desc = int((df.groupby("produto")["cd_produto"].nunique() > 1).sum())

    return {
        "n_linhas": int(len(df)),
        "n_atendimentos": int(df["atendimento"].nunique()),
        "n_produtos": int(df["cd_produto"].nunique()),
        "n_qt_zero": int(len(df_qt_zero)),
        "vl_qt_zero": float(df_qt_zero["vl_total"].sum()),
        "n_divergencias": int(len(df_div)),
        "pct_divergencias": float(len(df_div) / len(df) * 100.0) if len(df) else 0.0,
        "vl_total_bi": float(df["vl_total"].sum()),
        "vl_qt_x_unit": float((df["qt_consumido"] * df["vl_unitario"]).sum()),
        "n_setor_vazio": int(len(df_sd_vazio)),
        "n_produtos_vu_anomalo": int(len(anomalos)),
        "produtos_vu_anomalo": anomalos,
        "conflitos_cd_desc": conflitos_cd + conflitos_desc,
    }


# ======================================================================
# Estatísticas do BI (Média/Mediana + Custo Unitário Ponderado)
# ======================================================================
def calcular_estatisticas_bi(
    df: pd.DataFrame,
    atendimentos_excluidos: list[str] | None = None,
    ignorar_qt_zero_preco: bool = True,
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    base = df.copy()
    if atendimentos_excluidos:
        exc = {str(x) for x in atendimentos_excluidos}
        base = base[~base["atendimento"].astype(str).isin(exc)]
    if base.empty:
        return pd.DataFrame()

    todos_atend = sorted(base["atendimento"].astype(str).unique())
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
    base["atendimento"] = base["atendimento"].astype(str)
    cons = base.groupby(["cd_produto", "produto", "estoque", "atendimento"], as_index=False)["qt_consumido"].sum()
    pv = cons.pivot(index=["cd_produto", "produto", "estoque"], columns="atendimento", values="qt_consumido")
    pv = pv.reindex(index=pd.MultiIndex.from_frame(chaves), columns=todos_atend, fill_value=0.0).fillna(0.0)

    res = pd.DataFrame({
        "cd_produto": pv.index.get_level_values(0).astype(str),
        "produto": pv.index.get_level_values(1).astype(str),
        "estoque": pv.index.get_level_values(2).astype(str),
        "n_atend_total": int(n_atend),
        "n_atend_com_uso": (pv > 0).sum(axis=1).values.astype(int),
        "media_bi": pv.mean(axis=1).values.astype("float64"),
        "mediana_bi": pv.median(axis=1).values.astype("float64"),
        "min_bi": pv.min(axis=1).values.astype("float64"),
        "max_bi": pv.max(axis=1).values.astype("float64"),
    })
    res["freq_uso_pct"] = ((res["n_atend_com_uso"] / n_atend * 100.0) if n_atend else 0.0).astype("float64")

    res = res.merge(preco_prod[["cd_produto", "vl_unit_ponderado"]], on="cd_produto", how="left")
    res = res.merge(vu_simples, on="cd_produto", how="left")
    res = res.merge(cat_bi, on="cd_produto", how="left")

    res["preco_sem_qt_pos"] = res["vl_unit_ponderado"].isna() | (res["vl_unit_ponderado"] <= 0)
    res["vl_unit_ponderado"] = np.where(
        res["preco_sem_qt_pos"],
        res["vl_unit_simples_bi"].fillna(0.0),
        res["vl_unit_ponderado"].fillna(0.0),
    ).astype("float64")
    res["vl_unit_simples_bi"] = res["vl_unit_simples_bi"].fillna(0.0).astype("float64")
    res["custo_bi_medio"] = (res["media_bi"] * res["vl_unit_ponderado"]).astype("float64")
    return res.reset_index(drop=True)


# ======================================================================
# Revisão Assistencial (isolada por estudo)
# ======================================================================
def tabela_ajustes_vazia() -> pd.DataFrame:
    df = pd.DataFrame(columns=COLUNAS_AJUSTES)
    df["qtde_aprovada"] = df["qtde_aprovada"].astype("float64")
    df["vl_unit_override"] = df["vl_unit_override"].astype("float64")
    return df


def tabela_extras_vazia() -> pd.DataFrame:
    df = pd.DataFrame(columns=COLUNAS_EXTRAS)
    df["qtde"] = df["qtde"].astype("float64")
    df["valor_unit"] = df["valor_unit"].astype("float64")
    return df


def aplicar_ajustes_assistenciais(df_est: pd.DataFrame, df_ajustes: pd.DataFrame) -> pd.DataFrame:
    if df_est is None or df_est.empty:
        return pd.DataFrame()

    if df_ajustes is not None and not df_ajustes.empty:
        aj = df_ajustes.copy()
        aj["cd_produto"] = aj["cd_produto"].astype(str)
        aj["estoque"] = aj["estoque"].astype(str)
        aj = aj.drop_duplicates(subset=["cd_produto", "estoque"], keep="last")
    else:
        aj = tabela_ajustes_vazia()

    df = df_est.merge(aj[COLUNAS_AJUSTES], on=["cd_produto", "estoque"], how="left")
    df["categoria"] = df["categoria"].fillna(df["categoria_bi"]).fillna("A Classificar").astype(str)
    df.loc[~df["categoria"].isin(CATEGORIAS_ITEM), "categoria"] = "A Classificar"

    df["qtde_aprovada"] = pd.to_numeric(df["qtde_aprovada"], errors="coerce").fillna(df["media_bi"]).astype("float64")
    df["vl_unit_override"] = pd.to_numeric(df["vl_unit_override"], errors="coerce").astype("float64")
    df["justificativa"] = df["justificativa"].fillna("").astype(str)
    df["revisado_em"] = df["revisado_em"].fillna("").astype(str)

    df["vl_unit_efetivo"] = np.where(
        df["vl_unit_override"].notna(),
        df["vl_unit_override"],
        df["vl_unit_ponderado"],
    ).astype("float64")

    alterou_qt = (df["qtde_aprovada"] - df["media_bi"]).abs() > 1e-4
    alterou_vl = df["vl_unit_override"].notna() & ((df["vl_unit_override"] - df["vl_unit_ponderado"]).abs() > 1e-4)
    df["origem"] = np.where(alterou_qt | alterou_vl, "Ajuste Assistencial", "BI (Média)")

    df["custo_aprovado"] = (df["qtde_aprovada"] * df["vl_unit_efetivo"]).astype("float64")
    df["delta_custo"] = (df["custo_aprovado"] - df["custo_bi_medio"]).astype("float64")
    return df.reset_index(drop=True)


def mesclar_ajustes_editados(df_vis: pd.DataFrame, df_editado: pd.DataFrame, df_ajustes_atual: pd.DataFrame) -> pd.DataFrame:
    """Atualiza apenas as linhas exibidas no editor, preservando edições anteriores dos demais itens."""
    base = df_ajustes_atual.copy() if df_ajustes_atual is not None and not df_ajustes_atual.empty else tabela_ajustes_vazia()
    agora = agora_str()

    mapa_novos = {}
    if not base.empty:
        for _, r in base.iterrows():
            chave = (str(r["cd_produto"]), str(r["estoque"]))
            mapa_novos[chave] = {
                "cd_produto": chave[0],
                "estoque": chave[1],
                "categoria": str(r.get("categoria", "A Classificar") or "A Classificar"),
                "qtde_aprovada": _safe_float(r.get("qtde_aprovada"), 0.0),
                "vl_unit_override": np.nan if pd.isna(r.get("vl_unit_override")) else float(r["vl_unit_override"]),
                "justificativa": str(r.get("justificativa", "") or "").strip(),
                "revisado_em": str(r.get("revisado_em", "") or ""),
            }

    vis_lookup = {(str(r["cd_produto"]), str(r["estoque"])): r for _, r in df_vis.iterrows()}

    for _, r in df_editado.iterrows():
        chave = (str(r["cd_produto"]), str(r["estoque"]))
        orig = vis_lookup.get(chave)
        cat = str(r.get("categoria", "A Classificar") or "A Classificar")
        qt = _safe_float(r.get("qtde_aprovada"), 0.0)
        vl_ov_raw = r.get("vl_unit_override")
        vl_ov = np.nan if (vl_ov_raw is None or pd.isna(vl_ov_raw)) else float(vl_ov_raw)
        just = str(r.get("justificativa", "") or "").strip()

        mudou_do_bi = True
        if orig is not None:
            mudou_qt = abs(qt - _safe_float(orig["media_bi"], 0.0)) > 1e-4
            mudou_vl = not np.isnan(vl_ov) and abs(vl_ov - _safe_float(orig["vl_unit_ponderado"], 0.0)) > 1e-4
            mudou_cat = cat != str(orig.get("categoria_bi", "A Classificar"))
            mudou_do_bi = mudou_qt or mudou_vl or mudou_cat or bool(just)

        if mudou_do_bi:
            mapa_novos[chave] = {
                "cd_produto": chave[0],
                "estoque": chave[1],
                "categoria": cat,
                "qtde_aprovada": qt,
                "vl_unit_override": vl_ov,
                "justificativa": just,
                "revisado_em": agora,
            }
        else:
            mapa_novos.pop(chave, None)

    if not mapa_novos:
        return tabela_ajustes_vazia()

    out = pd.DataFrame(list(mapa_novos.values()))[COLUNAS_AJUSTES]
    out["qtde_aprovada"] = pd.to_numeric(out["qtde_aprovada"], errors="coerce").fillna(0.0).astype("float64")
    out["vl_unit_override"] = pd.to_numeric(out["vl_unit_override"], errors="coerce").astype("float64")
    return out.reset_index(drop=True)


# ======================================================================
# Cadastros Base Globais: Diárias, Salas e Kits Padrão (100% neutros)
# ======================================================================
def parametros_iniciais() -> dict:
    return {
        "diarias": pd.DataFrame([
            {"tipo": "Apartamento", "valor_diaria": 1416.24, "obs": "Valor inicial editável — ajuste conforme custo da unidade"},
            {"tipo": "CTI", "valor_diaria": 2342.92, "obs": "Valor inicial editável — ajuste conforme custo da unidade"},
            {"tipo": "Enfermaria", "valor_diaria": 0.00, "obs": "Preencher conforme custo da unidade"},
        ]),
        "salas": pd.DataFrame([
            {"sala": "Hemodinâmica", "valor_minuto": 14.11, "obs": "Valor inicial editável — ajuste conforme custo da unidade"},
            {"sala": "Centro Cirúrgico Geral", "valor_minuto": 0.00, "obs": "Preencher conforme custo da unidade"},
        ]),
    }


def normalizar_parametros(params: dict | None) -> dict:
    base = parametros_iniciais()
    if not isinstance(params, dict):
        return base

    out = {}
    d = pd.DataFrame(params.get("diarias", base["diarias"]))
    for c in ("tipo", "valor_diaria", "obs"):
        if c not in d.columns:
            d[c] = "" if c != "valor_diaria" else 0.0
    d["tipo"] = d["tipo"].fillna("").astype(str).str.strip()
    d = d[d["tipo"] != ""].copy()
    d["valor_diaria"] = pd.to_numeric(d["valor_diaria"], errors="coerce").fillna(0.0).astype("float64")
    d["obs"] = d["obs"].fillna("").astype(str)
    out["diarias"] = d[["tipo", "valor_diaria", "obs"]].drop_duplicates(subset=["tipo"], keep="last").reset_index(drop=True)

    s = pd.DataFrame(params.get("salas", base["salas"]))
    for c in ("sala", "valor_minuto", "obs"):
        if c not in s.columns:
            s[c] = "" if c != "valor_minuto" else 0.0
    s["sala"] = s["sala"].fillna("").astype(str).str.strip()
    s = s[s["sala"] != ""].copy()
    s["valor_minuto"] = pd.to_numeric(s["valor_minuto"], errors="coerce").fillna(0.0).astype("float64")
    s["obs"] = s["obs"].fillna("").astype(str)
    out["salas"] = s[["sala", "valor_minuto", "obs"]].drop_duplicates(subset=["sala"], keep="last").reset_index(drop=True)
    return out


def kits_iniciais() -> dict:
    meta = pd.DataFrame([
        {
            "kit": "Kit Uso Coletivo Padrão",
            "escopo": ESCOPO_TODOS,
            "auto_incluir": True,
            "obs": "Itens descartáveis básicos de uso coletivo — edite ou substitua conforme padrão da unidade",
        },
    ])
    itens = pd.DataFrame([
        {"kit": "Kit Uso Coletivo Padrão", "codigo": "", "descricao": "LUVA DE PROCEDIMENTO LATEX MEDIA", "qtde": 10.0, "valor_unit": 0.21},
        {"kit": "Kit Uso Coletivo Padrão", "codigo": "", "descricao": "MASCARA CIRURGICA DESCARTAVEL COM ELASTICO", "qtde": 10.0, "valor_unit": 0.09},
        {"kit": "Kit Uso Coletivo Padrão", "codigo": "", "descricao": "TOUCA BRANCA DESCARTAVEL", "qtde": 6.0, "valor_unit": 0.05},
        {"kit": "Kit Uso Coletivo Padrão", "codigo": "", "descricao": "SAPATILHA CIRURGICA DESCARTAVEL", "qtde": 6.0, "valor_unit": 0.11},
        {"kit": "Kit Uso Coletivo Padrão", "codigo": "", "descricao": "ESPARADRAPO COMUM 10 X 4,5", "qtde": 0.6, "valor_unit": 7.40},
    ])
    return {"meta": meta, "itens": itens}


def normalizar_kits(kits: dict | None) -> dict:
    if not isinstance(kits, dict):
        return kits_iniciais()

    meta = pd.DataFrame(kits.get("meta", pd.DataFrame(columns=COLUNAS_KITS_META)))
    for c in COLUNAS_KITS_META:
        if c not in meta.columns:
            meta[c] = False if c == "auto_incluir" else (ESCOPO_TODOS if c == "escopo" else "")
    meta["kit"] = meta["kit"].fillna("").astype(str).str.strip()
    meta = meta[meta["kit"] != ""].copy()
    meta["escopo"] = meta["escopo"].fillna(ESCOPO_TODOS).astype(str).str.strip()
    meta.loc[meta["escopo"] == "", "escopo"] = ESCOPO_TODOS
    meta["auto_incluir"] = meta["auto_incluir"].fillna(False).astype(bool)
    meta["obs"] = meta["obs"].fillna("").astype(str)
    meta = meta[COLUNAS_KITS_META].drop_duplicates(subset=["kit"], keep="last").reset_index(drop=True)

    itens = pd.DataFrame(kits.get("itens", pd.DataFrame(columns=COLUNAS_KITS_ITENS)))
    for c in COLUNAS_KITS_ITENS:
        if c not in itens.columns:
            itens[c] = 0.0 if c in ("qtde", "valor_unit") else ""
    itens["kit"] = itens["kit"].fillna("").astype(str).str.strip()
    itens["codigo"] = itens["codigo"].fillna("").astype(str).str.strip()
    itens["descricao"] = itens["descricao"].fillna("").astype(str).str.strip()
    itens = itens[(itens["kit"] != "") & (itens["descricao"] != "")].copy()
    itens["qtde"] = pd.to_numeric(itens["qtde"], errors="coerce").fillna(0.0).astype("float64")
    itens["valor_unit"] = pd.to_numeric(itens["valor_unit"], errors="coerce").fillna(0.0).astype("float64")
    itens = itens[COLUNAS_KITS_ITENS].reset_index(drop=True)

    return {"meta": meta, "itens": itens}


def escopos_disponiveis(parametros: dict) -> list[str]:
    salas = parametros["salas"]["sala"].tolist() if not parametros["salas"].empty else []
    return [ESCOPO_TODOS] + [s for s in salas if s != ESCOPO_TODOS]


def total_kit_global(kits: dict, nome_kit: str) -> float:
    it = kits["itens"]
    sub = it[it["kit"] == nome_kit]
    if sub.empty:
        return 0.0
    return float((sub["qtde"] * sub["valor_unit"]).sum())


def clonar_kits_para_estudo(kits: dict, nomes_selecionados: list[str], multiplicadores: dict | None = None) -> list[dict]:
    """Cria cópia congelada (snapshot) dos kits selecionados para isolar o estudo de mudanças futuras."""
    multiplicadores = multiplicadores or {}
    meta_df = kits["meta"]
    itens_df = kits["itens"]
    snapshots = []

    for nome in nomes_selecionados:
        row_m = meta_df[meta_df["kit"] == nome]
        if row_m.empty:
            continue
        escopo = str(row_m["escopo"].iloc[0])
        mult = max(0.0, _safe_float(multiplicadores.get(nome), 1.0))
        sub_it = itens_df[itens_df["kit"] == nome]
        itens_list = [
            {
                "codigo": str(r["codigo"]),
                "descricao": str(r["descricao"]),
                "qtde": float(r["qtde"]),
                "valor_unit": float(r["valor_unit"]),
            }
            for _, r in sub_it.iterrows()
        ]
        snapshots.append({
            "kit": str(nome),
            "escopo": escopo,
            "multiplicador": mult,
            "itens": itens_list,
        })
    return snapshots


def total_kits_snapshot(kits_vinculados: list[dict] | None) -> float:
    if not kits_vinculados:
        return 0.0
    total = 0.0
    for k in kits_vinculados:
        mult = _safe_float(k.get("multiplicador"), 1.0)
        for it in k.get("itens", []):
            total += mult * _safe_float(it.get("qtde"), 0.0) * _safe_float(it.get("valor_unit"), 0.0)
    return float(total)


def dataframe_itens_kits_estudo(kits_vinculados: list[dict] | None) -> pd.DataFrame:
    linhas = []
    for k in kits_vinculados or []:
        mult = _safe_float(k.get("multiplicador"), 1.0)
        for it in k.get("itens", []):
            q = _safe_float(it.get("qtde"), 0.0)
            vu = _safe_float(it.get("valor_unit"), 0.0)
            linhas.append({
                "kit": str(k.get("kit", "")),
                "escopo": str(k.get("escopo", ESCOPO_TODOS)),
                "multiplicador": mult,
                "codigo": str(it.get("codigo", "")),
                "descricao": str(it.get("descricao", "")),
                "qtde": q,
                "valor_unit": vu,
                "subtotal": mult * q * vu,
            })
    cols = ["kit", "escopo", "multiplicador", "codigo", "descricao", "qtde", "valor_unit", "subtotal"]
    return pd.DataFrame(linhas, columns=cols)


# ======================================================================
# Gestão de Estudos, Snapshots e Versionamento
# ======================================================================
def proximo_id(historico: list[dict]) -> str:
    maior = 0
    for est in historico or []:
        m = re.match(r"PREC-(\d+)$", str(est.get("id", "")))
        if m:
            maior = max(maior, int(m.group(1)))
    return f"PREC-{maior + 1:04d}"


def _montar_diarias_snapshot(parametros: dict) -> list[dict]:
    diarias = []
    df_d = parametros.get("diarias", pd.DataFrame())
    for _, r in df_d.iterrows():
        diarias.append({
            "tipo": str(r["tipo"]),
            "qtde": 0.0,
            "valor_diaria": float(r["valor_diaria"]),
        })
    return diarias


def _buscar_valor_minuto(parametros: dict, sala: str) -> float:
    df_s = parametros.get("salas", pd.DataFrame())
    if df_s.empty:
        return 0.0
    match = df_s[df_s["sala"] == sala]
    if not match.empty:
        return float(match["valor_minuto"].iloc[0])
    return 0.0


def criar_estudo(
    cadastro: dict,
    parametros: dict,
    kits: dict,
    nomes_kits: list[str],
    multiplicadores: dict | None = None,
    df_bi_limpo: pd.DataFrame | None = None,
    arquivo_bi_nome: str | None = None,
    meta_importacao: dict | None = None,
    historico: list[dict] | None = None,
) -> dict:
    df_bi = df_bi_limpo.copy() if df_bi_limpo is not None and not df_bi_limpo.empty else tabela_bi_vazia()
    tem_bi = not df_bi.empty
    agora = agora_str()
    sala_nome = str(cadastro.get("sala", "")).strip()

    return {
        "id": proximo_id(historico or []),
        "versao": 1,
        "origem_id": None,
        "status": STATUS_REVISAO if tem_bi else STATUS_RASCUNHO,
        "criado_em": agora,
        "atualizado_em": agora,
        "cadastro": {
            "procedimento": str(cadastro.get("procedimento", "")).strip(),
            "codigo_tuss_sigtap": str(cadastro.get("codigo_tuss_sigtap", "")).strip(),
            "especialidade": str(cadastro.get("especialidade", "")).strip(),
            "sala": sala_nome,
            "porte_anestesico": str(cadastro.get("porte_anestesico", "Não informado")).strip(),
            "modalidade": str(cadastro.get("modalidade", MODALIDADES[0])).strip(),
            "convenio_ref": str(cadastro.get("convenio_ref", "")).strip(),
            "responsavel": str(cadastro.get("responsavel", "")).strip(),
            "data_referencia": str(cadastro.get("data_referencia", datetime.now().strftime("%Y-%m-%d"))),
            "observacoes": str(cadastro.get("observacoes", "")).strip(),
        },
        "arquivo_bi_nome": arquivo_bi_nome if tem_bi else None,
        "meta_importacao": dict(meta_importacao) if meta_importacao else {
            "total_raw": 0, "linhas_validas": 0, "linhas_descartadas": 0, "tem_bi": tem_bi
        },
        "diagnostico_bi": diagnostico_bi(df_bi),
        "atendimentos_excluidos": [],
        "ignorar_qt_zero_preco": True,
        "df_bi_limpo": df_bi,
        "df_ajustes": tabela_ajustes_vazia(),
        "df_extras": tabela_extras_vazia(),
        "kits_vinculados": clonar_kits_para_estudo(kits, nomes_kits, multiplicadores),
        "simulacao": {
            "tempo_min": 0.0,
            "sala_nome": sala_nome,
            "valor_minuto_aplicado": _buscar_valor_minuto(parametros, sala_nome),
            "diarias_selecionadas": _montar_diarias_snapshot(parametros),
            "taxas_itens": [],
            "exames_itens": [],
            "margem_pct": 0.50,
            "impostos_pct": 0.0,
            "glosa_pct": 0.0,
            "honorarios_repassados": 0.0,
            "resumo_congelado": None,
        },
    }


def indice_no_historico(historico: list[dict], estudo_id: str, versao: int) -> int | None:
    for idx, item in enumerate(historico):
        if item.get("id") == estudo_id and int(item.get("versao", 1)) == int(versao):
            return idx
    return None


def salvar_no_historico(
    estudo: dict,
    historico: list[dict],
    novo_status: str | None = None,
    congelar: bool = False,
) -> tuple[dict, list[dict]]:
    """
    Salva snapshot do estudo no histórico. Versões 'Finalizado' são imutáveis:
    tentar sobrescrevê-las gera ValueError para forçar criação de nova versão (v+1).
    """
    hist = list(historico)
    est = copy.deepcopy(estudo)
    idx = indice_no_historico(hist, est["id"], est["versao"])

    if idx is not None and hist[idx].get("status") == STATUS_FINALIZADO:
        raise ValueError(
            f"O registro {est['id']} v{est['versao']} está Finalizado (congelado). "
            "Crie uma nova versão no Histórico para alterar valores."
        )

    if novo_status in STATUS_OPCOES:
        est["status"] = novo_status
    if congelar:
        est["status"] = STATUS_FINALIZADO

    est["atualizado_em"] = agora_str()
    est["diagnostico_bi"] = diagnostico_bi(est.get("df_bi_limpo"))
    est["simulacao"]["resumo_congelado"] = montar_resumo_estudo(est, ignorar_congelado=True)

    if idx is not None:
        hist[idx] = copy.deepcopy(est)
    else:
        hist.append(copy.deepcopy(est))
    return est, hist


def duplicar_como_nova_versao(
    estudo_origem: dict,
    historico: list[dict],
    atualizar_parametros: bool = False,
    parametros_atuais: dict | None = None,
    kits_atuais: dict | None = None,
) -> dict:
    est_id = estudo_origem["id"]
    versoes = [int(h.get("versao", 1)) for h in historico if h.get("id") == est_id]
    nova_versao = (max(versoes) if versoes else int(estudo_origem.get("versao", 1))) + 1
    agora = agora_str()

    novo = copy.deepcopy(estudo_origem)
    novo["versao"] = nova_versao
    novo["origem_id"] = f"{est_id} v{estudo_origem.get('versao', 1)}"
    novo["status"] = STATUS_REVISAO if not novo["df_bi_limpo"].empty else STATUS_RASCUNHO
    novo["criado_em"] = agora
    novo["atualizado_em"] = agora
    novo["simulacao"]["resumo_congelado"] = None

    if atualizar_parametros and parametros_atuais is not None:
        sala = novo["cadastro"].get("sala", "")
        novo["simulacao"]["sala_nome"] = sala
        novo["simulacao"]["valor_minuto_aplicado"] = _buscar_valor_minuto(parametros_atuais, sala)
        qt_antigas = {d["tipo"]: _safe_float(d.get("qtde"), 0.0) for d in novo["simulacao"].get("diarias_selecionadas", [])}
        novas_diarias = []
        for _, r in parametros_atuais["diarias"].iterrows():
            tipo = str(r["tipo"])
            novas_diarias.append({
                "tipo": tipo,
                "qtde": qt_antigas.get(tipo, 0.0),
                "valor_diaria": float(r["valor_diaria"]),
            })
        novo["simulacao"]["diarias_selecionadas"] = novas_diarias

    if atualizar_parametros and kits_atuais is not None:
        nomes = [k["kit"] for k in novo.get("kits_vinculados", [])]
        mults = {k["kit"]: _safe_float(k.get("multiplicador"), 1.0) for k in novo.get("kits_vinculados", [])}
        novo["kits_vinculados"] = clonar_kits_para_estudo(kits_atuais, nomes, mults)

    return novo


def duplicar_como_novo_procedimento(estudo_origem: dict, historico: list[dict], novo_nome: str | None = None) -> dict:
    agora = agora_str()
    novo = copy.deepcopy(estudo_origem)
    novo["id"] = proximo_id(historico)
    novo["versao"] = 1
    novo["origem_id"] = f"{estudo_origem['id']} v{estudo_origem.get('versao', 1)}"
    novo["status"] = STATUS_REVISAO if not novo["df_bi_limpo"].empty else STATUS_RASCUNHO
    novo["criado_em"] = agora
    novo["atualizado_em"] = agora
    novo["simulacao"]["resumo_congelado"] = None
    if novo_nome and novo_nome.strip():
        novo["cadastro"]["procedimento"] = novo_nome.strip()
    else:
        novo["cadastro"]["procedimento"] = f"{estudo_origem['cadastro'].get('procedimento', 'Procedimento')} (Cópia)"
    return novo


def excluir_estudo(historico: list[dict], estudo_id: str, versao: int) -> list[dict]:
    return [h for h in historico if not (h.get("id") == estudo_id and int(h.get("versao", 1)) == int(versao))]


# ======================================================================
# Motor Financeiro de Precificação
# ======================================================================
def calcular_resumo_pacote(
    total_diarias: float,
    total_tempo_sala: float,
    total_taxas: float,
    total_materiais: float,
    total_medicamentos: float,
    total_opme: float,
    total_kits: float,
    total_exames: float,
    total_a_classificar: float,
    margem_pct: float,
    impostos_pct: float = 0.0,
    glosa_pct: float = 0.0,
    honorarios_repassados: float = 0.0,
) -> dict:
    """
    Fórmula de margem bruta sobre preço de venda:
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
        "Kits Padrão": float(total_kits),
        "Exames / SADT": float(total_exames),
    }
    custo_total = float(sum(componentes.values()))
    divisor = 1.0 - (margem_pct + impostos_pct + glosa_pct)
    if divisor <= 0:
        raise ValueError("A soma de Margem + Impostos + Provisão de Glosa deve ser menor que 100%.")

    preco_pacote = (custo_total / divisor) if custo_total > 0 else 0.0
    impostos_rs = preco_pacote * impostos_pct
    glosa_rs = preco_pacote * glosa_pct
    lucro_esperado = preco_pacote - custo_total - impostos_rs - glosa_rs
    markup_pct = ((preco_pacote / custo_total) - 1.0) * 100.0 if custo_total > 0 else 0.0

    return {
        "componentes": componentes,
        "custo_total": custo_total,
        "preco_pacote": float(preco_pacote),
        "impostos_rs": float(impostos_rs),
        "glosa_rs": float(glosa_rs),
        "lucro_esperado": float(lucro_esperado),
        "honorarios_repassados": float(honorarios_repassados),
        "preco_final": float(preco_pacote + honorarios_repassados),
        "markup_pct": float(markup_pct),
        "margem_pct": float(margem_pct),
        "impostos_pct": float(impostos_pct),
        "glosa_pct": float(glosa_pct),
    }


def _somar_lista_itens(itens: list[dict] | None) -> float:
    return float(sum(_safe_float(x.get("qtde"), 0.0) * _safe_float(x.get("valor_unit"), 0.0) for x in (itens or [])))


def montar_itens_revisados_estudo(estudo: dict) -> pd.DataFrame:
    df_bi = estudo.get("df_bi_limpo")
    if df_bi is None or df_bi.empty:
        return pd.DataFrame()
    df_est = calcular_estatisticas_bi(
        df_bi,
        atendimentos_excluidos=estudo.get("atendimentos_excluidos", []),
        ignorar_qt_zero_preco=bool(estudo.get("ignorar_qt_zero_preco", True)),
    )
    return aplicar_ajustes_assistenciais(df_est, estudo.get("df_ajustes", tabela_ajustes_vazia()))


def montar_resumo_estudo(estudo: dict, ignorar_congelado: bool = False) -> dict:
    sim = estudo.get("simulacao", {})
    if not ignorar_congelado and estudo.get("status") == STATUS_FINALIZADO and sim.get("resumo_congelado"):
        return copy.deepcopy(sim["resumo_congelado"])

    df_itens_bi = montar_itens_revisados_estudo(estudo)
    df_extras = estudo.get("df_extras", tabela_extras_vazia()).copy()
    if not df_extras.empty:
        df_extras["total"] = (
            pd.to_numeric(df_extras["qtde"], errors="coerce").fillna(0.0)
            * pd.to_numeric(df_extras["valor_unit"], errors="coerce").fillna(0.0)
        )

    def soma_cat(cat: str) -> float:
        s_bi = float(df_itens_bi.loc[df_itens_bi["categoria"] == cat, "custo_aprovado"].sum()) if not df_itens_bi.empty else 0.0
        s_ex = float(df_extras.loc[df_extras["categoria"] == cat, "total"].sum()) if not df_extras.empty else 0.0
        return s_bi + s_ex

    tot_diarias = float(
        sum(_safe_float(d.get("qtde"), 0.0) * _safe_float(d.get("valor_diaria"), 0.0) for d in sim.get("diarias_selecionadas", []))
    )
    tot_tempo = _safe_float(sim.get("tempo_min"), 0.0) * _safe_float(sim.get("valor_minuto_aplicado"), 0.0)
    tot_taxas = _somar_lista_itens(sim.get("taxas_itens"))
    tot_exames = _somar_lista_itens(sim.get("exames_itens"))
    tot_kits = total_kits_snapshot(estudo.get("kits_vinculados", []))

    return calcular_resumo_pacote(
        total_diarias=tot_diarias,
        total_tempo_sala=tot_tempo,
        total_taxas=tot_taxas,
        total_materiais=soma_cat("Material"),
        total_medicamentos=soma_cat("Medicamento"),
        total_opme=soma_cat("OPME"),
        total_kits=tot_kits,
        total_exames=tot_exames,
        total_a_classificar=soma_cat("A Classificar") + soma_cat("Outro"),
        margem_pct=_safe_float(sim.get("margem_pct"), 0.50),
        impostos_pct=_safe_float(sim.get("impostos_pct"), 0.0),
        glosa_pct=_safe_float(sim.get("glosa_pct"), 0.0),
        honorarios_repassados=_safe_float(sim.get("honorarios_repassados"), 0.0),
    )


# ======================================================================
# Backup e Restauração em JSON (100% sem perda)
# ======================================================================
def _df_para_json_records(df: pd.DataFrame | None) -> list[dict]:
    if df is None or df.empty:
        return []
    out = []
    for rec in df.to_dict(orient="records"):
        limpo = {}
        for k, v in rec.items():
            if v is None:
                limpo[k] = None
            elif isinstance(v, (pd.Timestamp, datetime)):
                limpo[k] = None if pd.isna(v) else v.isoformat()
            elif isinstance(v, (np.floating, float)):
                limpo[k] = None if np.isnan(v) or np.isinf(v) else float(v)
            elif isinstance(v, (np.integer,)):
                limpo[k] = int(v)
            elif isinstance(v, (np.bool_,)):
                limpo[k] = bool(v)
            elif pd.isna(v):
                limpo[k] = None
            else:
                limpo[k] = v
        out.append(limpo)
    return out


def _records_para_df_bi(records: list[dict] | None) -> pd.DataFrame:
    if not records:
        return tabela_bi_vazia()
    df = pd.DataFrame(records)
    for c in COLUNAS_BI_LIMPO:
        if c not in df.columns:
            df[c] = False if c.startswith("flag_") else (0.0 if c in ("qt_consumido", "vl_unitario", "vl_total") else None)
    df["dt_atendimento"] = pd.to_datetime(df["dt_atendimento"], errors="coerce")
    for c in ("qt_consumido", "vl_unitario", "vl_total"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0).astype("float64")
    for c in ("flag_setor_vazio", "flag_qt_zero", "flag_divergencia_vl"):
        df[c] = df[c].fillna(False).astype(bool)
    for c in ("atendimento", "especialidade", "cd_produto", "produto", "dt_movimentacao", "estoque", "setor_destino", "categoria_bi"):
        df[c] = df[c].fillna("").astype(str)
    return df[COLUNAS_BI_LIMPO].reset_index(drop=True)


def _records_para_df_ajustes(records: list[dict] | None) -> pd.DataFrame:
    if not records:
        return tabela_ajustes_vazia()
    df = pd.DataFrame(records)
    for c in COLUNAS_AJUSTES:
        if c not in df.columns:
            df[c] = np.nan if c in ("qtde_aprovada", "vl_unit_override") else ""
    df["cd_produto"] = df["cd_produto"].fillna("").astype(str)
    df["estoque"] = df["estoque"].fillna("").astype(str)
    df["categoria"] = df["categoria"].fillna("A Classificar").astype(str)
    df["qtde_aprovada"] = pd.to_numeric(df["qtde_aprovada"], errors="coerce").fillna(0.0).astype("float64")
    df["vl_unit_override"] = pd.to_numeric(df["vl_unit_override"], errors="coerce").astype("float64")
    df["justificativa"] = df["justificativa"].fillna("").astype(str)
    df["revisado_em"] = df["revisado_em"].fillna("").astype(str)
    return df[COLUNAS_AJUSTES].reset_index(drop=True)


def _records_para_df_extras(records: list[dict] | None) -> pd.DataFrame:
    if not records:
        return tabela_extras_vazia()
    df = pd.DataFrame(records)
    for c in COLUNAS_EXTRAS:
        if c not in df.columns:
            df[c] = 0.0 if c in ("qtde", "valor_unit") else ""
    for c in ("categoria", "codigo", "descricao", "obs"):
        df[c] = df[c].fillna("").astype(str)
    df["qtde"] = pd.to_numeric(df["qtde"], errors="coerce").fillna(0.0).astype("float64")
    df["valor_unit"] = pd.to_numeric(df["valor_unit"], errors="coerce").fillna(0.0).astype("float64")
    return df[COLUNAS_EXTRAS].reset_index(drop=True)


def _serializar_estudo(est: dict | None) -> dict | None:
    if est is None:
        return None
    s = copy.deepcopy(est)
    s["df_bi_limpo"] = _df_para_json_records(est.get("df_bi_limpo"))
    s["df_ajustes"] = _df_para_json_records(est.get("df_ajustes"))
    s["df_extras"] = _df_para_json_records(est.get("df_extras"))
    return s


def _deserializar_estudo(raw: dict | None) -> dict | None:
    if raw is None or not isinstance(raw, dict):
        return None
    est = copy.deepcopy(raw)
    est["df_bi_limpo"] = _records_para_df_bi(raw.get("df_bi_limpo"))
    est["df_ajustes"] = _records_para_df_ajustes(raw.get("df_ajustes"))
    est["df_extras"] = _records_para_df_extras(raw.get("df_extras"))
    est["versao"] = int(est.get("versao", 1))
    est.setdefault("atendimentos_excluidos", [])
    est.setdefault("ignorar_qt_zero_preco", True)
    est.setdefault("kits_vinculados", [])
    est.setdefault("diagnostico_bi", diagnostico_bi(est["df_bi_limpo"]))
    return est


def exportar_backup_json(parametros: dict, kits: dict, historico: list[dict], estudo_ativo: dict | None = None) -> bytes:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "exportado_em": datetime.now().isoformat(timespec="seconds"),
        "parametros": {
            "diarias": _df_para_json_records(parametros.get("diarias")),
            "salas": _df_para_json_records(parametros.get("salas")),
        },
        "kits": {
            "meta": _df_para_json_records(kits.get("meta")),
            "itens": _df_para_json_records(kits.get("itens")),
        },
        "historico": [_serializar_estudo(h) for h in (historico or [])],
        "estudo_ativo": _serializar_estudo(estudo_ativo),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def importar_backup_json(
    conteudo: bytes,
    modo: str,
    parametros_atuais: dict,
    kits_atuais: dict,
    historico_atual: list[dict],
    estudo_ativo_atual: dict | None,
) -> tuple[dict, dict, list[dict], dict | None, dict]:
    """
    Restaura backup JSON.
    modo='substituir' troca toda a base; modo='mesclar' preserva registros existentes.
    """
    try:
        payload = json.loads(conteudo.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise ValueError(f"Arquivo JSON inválido: {err}") from err

    for chave in ("parametros", "kits", "historico"):
        if chave not in payload:
            raise ValueError(f"Backup incompleto: campo obrigatório '{chave}' ausente.")

    params_imp = normalizar_parametros(payload.get("parametros"))
    kits_imp = normalizar_kits(payload.get("kits"))
    hist_imp = [e for e in (_deserializar_estudo(h) for h in payload.get("historico", [])) if e is not None]
    ativo_imp = _deserializar_estudo(payload.get("estudo_ativo"))

    if modo == "substituir":
        stats = {
            "diarias": len(params_imp["diarias"]),
            "salas": len(params_imp["salas"]),
            "kits": len(kits_imp["meta"]),
            "historico_total": len(hist_imp),
            "historico_novos": len(hist_imp),
        }
        return params_imp, kits_imp, hist_imp, ativo_imp, stats

    # Mesclar sem sobrescrever registros já existentes
    d_comb = pd.concat([parametros_atuais["diarias"], params_imp["diarias"]], ignore_index=True).drop_duplicates(subset=["tipo"], keep="first")
    s_comb = pd.concat([parametros_atuais["salas"], params_imp["salas"]], ignore_index=True).drop_duplicates(subset=["sala"], keep="first")
    params_out = {"diarias": d_comb.reset_index(drop=True), "salas": s_comb.reset_index(drop=True)}

    km_exist = set(kits_atuais["meta"]["kit"].tolist())
    novos_kits_meta = kits_imp["meta"][~kits_imp["meta"]["kit"].isin(km_exist)]
    novos_kits_itens = kits_imp["itens"][~kits_imp["itens"]["kit"].isin(km_exist)]
    kits_out = {
        "meta": pd.concat([kits_atuais["meta"], novos_kits_meta], ignore_index=True),
        "itens": pd.concat([kits_atuais["itens"], novos_kits_itens], ignore_index=True),
    }

    chaves_exist = {(h.get("id"), int(h.get("versao", 1))) for h in historico_atual}
    hist_out = list(historico_atual)
    novos_hist = 0
    for est in hist_imp:
        chave = (est.get("id"), int(est.get("versao", 1)))
        if chave not in chaves_exist:
            hist_out.append(est)
            chaves_exist.add(chave)
            novos_hist += 1

    ativo_out = estudo_ativo_atual if estudo_ativo_atual is not None else ativo_imp
    stats = {
        "diarias": len(params_out["diarias"]),
        "salas": len(params_out["salas"]),
        "kits": len(kits_out["meta"]),
        "historico_total": len(hist_out),
        "historico_novos": novos_hist,
    }
    return params_out, kits_out, hist_out, ativo_out, stats


# ======================================================================
# Exportação da Memória de Cálculo (.xlsx)
# ======================================================================
def gerar_excel_orcamento(estudo: dict, resumo: dict | None = None) -> bytes:
    res = resumo or montar_resumo_estudo(estudo)
    cad = estudo.get("cadastro", {})
    sim = estudo.get("simulacao", {})

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_cad = pd.DataFrame([{
            "ID": estudo.get("id"),
            "Versão": f"v{estudo.get('versao', 1)}",
            "Status": estudo.get("status"),
            "Origem": estudo.get("origem_id") or "—",
            "Criado em": estudo.get("criado_em"),
            "Atualizado em": estudo.get("atualizado_em"),
            "Procedimento": cad.get("procedimento"),
            "Código TUSS/SIGTAP": cad.get("codigo_tuss_sigtap"),
            "Especialidade": cad.get("especialidade"),
            "Sala": cad.get("sala"),
            "Porte Anestésico": cad.get("porte_anestesico"),
            "Modalidade": cad.get("modalidade"),
            "Convênio / Referência": cad.get("convenio_ref"),
            "Responsável": cad.get("responsavel"),
            "Data Referência": cad.get("data_referencia"),
            "Observações": cad.get("observacoes"),
            "Arquivo BI": estudo.get("arquivo_bi_nome") or "Sem arquivo BI",
        }])
        df_cad.to_excel(writer, sheet_name="Cadastro", index=False)

        linhas_res = [
            {
                "Componente": k,
                "Valor (R$)": v,
                "% do Custo": (v / res["custo_total"] * 100.0) if res["custo_total"] else 0.0,
            }
            for k, v in res["componentes"].items()
        ]
        linhas_res.extend([
            {"Componente": "CUSTO TOTAL", "Valor (R$)": res["custo_total"], "% do Custo": 100.0 if res["custo_total"] else 0.0},
            {"Componente": f"Impostos ({res['impostos_pct']*100:.1f}%)", "Valor (R$)": res["impostos_rs"], "% do Custo": None},
            {"Componente": f"Provisão de Glosa ({res['glosa_pct']*100:.1f}%)", "Valor (R$)": res["glosa_rs"], "% do Custo": None},
            {"Componente": f"Lucro Esperado (Margem {res['margem_pct']*100:.1f}%)", "Valor (R$)": res["lucro_esperado"], "% do Custo": None},
            {"Componente": "PREÇO SUGERIDO (PACOTE)", "Valor (R$)": res["preco_pacote"], "% do Custo": None},
            {"Componente": "Honorários Repassados (fora margem)", "Valor (R$)": res["honorarios_repassados"], "% do Custo": None},
            {"Componente": "PREÇO FINAL", "Valor (R$)": res["preco_final"], "% do Custo": None},
        ])
        pd.DataFrame(linhas_res).to_excel(writer, sheet_name="Resumo_Financeiro", index=False)

        df_itens_bi = montar_itens_revisados_estudo(estudo)
        if not df_itens_bi.empty:
            df_itens_bi.to_excel(writer, sheet_name="Itens_BI_e_Ajustes", index=False)

        df_extras = estudo.get("df_extras", tabela_extras_vazia())
        if not df_extras.empty:
            df_extras.to_excel(writer, sheet_name="Itens_Extras", index=False)

        df_kits_snap = dataframe_itens_kits_estudo(estudo.get("kits_vinculados"))
        if not df_kits_snap.empty:
            df_kits_snap.to_excel(writer, sheet_name="Kits_Snapshot", index=False)

        linhas_par = [
            {
                "Grupo": "Tempo Cirúrgico",
                "Descrição": f"Sala: {sim.get('sala_nome', '')}",
                "Qtde": _safe_float(sim.get("tempo_min"), 0.0),
                "Valor Unit. (R$)": _safe_float(sim.get("valor_minuto_aplicado"), 0.0),
                "Subtotal (R$)": _safe_float(sim.get("tempo_min"), 0.0) * _safe_float(sim.get("valor_minuto_aplicado"), 0.0),
            }
        ]
        for d in sim.get("diarias_selecionadas", []):
            q = _safe_float(d.get("qtde"), 0.0)
            vu = _safe_float(d.get("valor_diaria"), 0.0)
            linhas_par.append({"Grupo": "Diária", "Descrição": d.get("tipo", ""), "Qtde": q, "Valor Unit. (R$)": vu, "Subtotal (R$)": q * vu})
        for tx in sim.get("taxas_itens", []):
            q = _safe_float(tx.get("qtde"), 0.0)
            vu = _safe_float(tx.get("valor_unit"), 0.0)
            linhas_par.append({"Grupo": "Taxa / Equipamento", "Descrição": tx.get("descricao", ""), "Qtde": q, "Valor Unit. (R$)": vu, "Subtotal (R$)": q * vu})
        for ex in sim.get("exames_itens", []):
            q = _safe_float(ex.get("qtde"), 0.0)
            vu = _safe_float(ex.get("valor_unit"), 0.0)
            linhas_par.append({"Grupo": "Exame / SADT", "Descrição": ex.get("descricao", ""), "Qtde": q, "Valor Unit. (R$)": vu, "Subtotal (R$)": q * vu})
        pd.DataFrame(linhas_par).to_excel(writer, sheet_name="Diarias_Taxas_Exames", index=False)

    return buf.getvalue()
# ======================================================================
# Exportação do Relatório de Fechamento (.pdf) via ReportLab
# ======================================================================
def _nome_arquivo_pdf(estudo: dict) -> str:
    cad = estudo.get("cadastro", {})
    cod = re.sub(r"[^A-Za-z0-9_-]", "", str(estudo.get("id", "PREC")))
    ver = f"v{estudo.get('versao', 1)}"
    nome = _limpar_txt(cad.get("procedimento", "pacote"))
    slug = re.sub(r"[^a-z0-9]+", "_", nome).strip("_")[:40] or "pacote"
    return f"{cod}_{ver}_{slug}.pdf"


def gerar_pdf_fechamento(estudo: dict, resumo: dict | None = None) -> tuple[bytes, str]:
    from pathlib import Path
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    res = resumo or montar_resumo_estudo(estudo)
    cad = estudo.get("cadastro", {})
    sim = estudo.get("simulacao", {})

    primaria = colors.HexColor("#0F4C81")
    destaque = colors.HexColor("#0D7377")
    fundo = colors.HexColor("#F1F5F9")
    fundo_ok = colors.HexColor("#ECFDF5")
    borda = colors.HexColor("#CBD5E1")
    texto_cor = colors.HexColor("#0F172A")
    muted = colors.HexColor("#475569")

    def txt(v, fb="—"):
        if v is None or str(v).strip() == "":
            return fb
        return escape(str(v).strip())

    class _Canvas(canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for st_page in self._pages:
                self.__dict__.update(st_page)
                w, _ = A4
                self.saveState()
                self.setStrokeColor(borda)
                self.setLineWidth(0.5)
                self.line(15 * mm, 13 * mm, w - 15 * mm, 13 * mm)
                self.setFont("Helvetica", 7.5)
                self.setFillColor(muted)
                self.drawString(15 * mm, 9 * mm, f"Precificação Cirúrgica  |  Emitido em {agora_str()}")
                self.drawRightString(w - 15 * mm, 9 * mm, f"Página {self._pageNumber} de {total}")
                self.restoreState()
                super().showPage()
            super().save()

    buf = io.BytesIO()
    largura = A4[0] - 30 * mm
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
    )
    styles = getSampleStyleSheet()
    s_h = ParagraphStyle("h", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=13.5, textColor=colors.white, leading=16)
    s_sub = ParagraphStyle("sub", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#DBEAFE"), leading=11)
    s_sec = ParagraphStyle("sec", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=10, textColor=primaria, spaceBefore=9, spaceAfter=4)
    s_lbl = ParagraphStyle("lbl", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7, textColor=muted, leading=9)
    s_val = ParagraphStyle("val", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=texto_cor, leading=11)
    s_kl = ParagraphStyle("kl", parent=s_lbl, alignment=1)
    s_kv = ParagraphStyle("kv", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=10.5, textColor=primaria, leading=13, alignment=1)
    s_kd = ParagraphStyle("kd", parent=s_kv, textColor=destaque, fontSize=11.5)
    s_th = ParagraphStyle("th", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.5, textColor=colors.white, leading=9.5)
    s_tc = ParagraphStyle("tc", parent=styles["Normal"], fontName="Helvetica", fontSize=7.6, textColor=texto_cor, leading=9.8)
    s_tr = ParagraphStyle("tr", parent=s_tc, alignment=2)

    story = []
    hdr = Table([[
        [
            Paragraph(f"Fechamento de Pacote — {txt(estudo.get('id'))} v{txt(estudo.get('versao'), '1')}", s_h),
            Paragraph(f"Procedimento: {txt(cad.get('procedimento'))}", s_sub),
        ],
        [
            Paragraph("STATUS", ParagraphStyle("stl", parent=s_sub, alignment=2, fontSize=7)),
            Paragraph(txt(estudo.get("status"), "Rascunho").upper(), ParagraphStyle("stv", parent=s_h, alignment=2, fontSize=10.5)),
            Paragraph(txt(estudo.get("atualizado_em")), ParagraphStyle("std", parent=s_sub, alignment=2, fontSize=7.5)),
        ],
    ]], colWidths=[largura * 0.72, largura * 0.28])
    hdr.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), primaria),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(hdr)
    story.append(Spacer(1, 5))

    def cel(r, v):
        return [Paragraph(r.upper(), s_lbl), Paragraph(txt(v), s_val)]

    info = Table([
        [cel("Procedimento", cad.get("procedimento")), cel("TUSS / SIGTAP", cad.get("codigo_tuss_sigtap")), cel("Especialidade", cad.get("especialidade"))],
        [cel("Sala / Setor", cad.get("sala")), cel("Porte Anestésico", cad.get("porte_anestesico")), cel("Modalidade", cad.get("modalidade"))],
        [cel("Convênio / Ref.", cad.get("convenio_ref")), cel("Data Referência", cad.get("data_referencia")), cel("Responsável", cad.get("responsavel"))],
    ], colWidths=[largura * 0.44, largura * 0.28, largura * 0.28])
    info.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, borda),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(info)

    story.append(Paragraph("1. Resumo Financeiro", s_sec))
    kpis = Table([[
        [Paragraph("CUSTO TOTAL", s_kl), Paragraph(brl(res["custo_total"]), s_kv)],
        [Paragraph("MARGEM", s_kl), Paragraph(f"{res['margem_pct']*100:.1f}%".replace(".", ","), s_kv)],
        [Paragraph("LUCRO ESPERADO", s_kl), Paragraph(brl(res["lucro_esperado"]), s_kv)],
        [Paragraph("PREÇO PACOTE", s_kl), Paragraph(brl(res["preco_pacote"]), s_kd)],
    ]], colWidths=[largura / 4.0] * 4)
    kpis.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (2, 0), fundo),
        ("BACKGROUND", (3, 0), (3, 0), fundo_ok),
        ("BOX", (0, 0), (-1, -1), 0.6, borda),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, borda),
        ("LINEABOVE", (3, 0), (3, 0), 2.0, destaque),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(kpis)

    story.append(Paragraph("2. Composição de Custos", s_sec))
    linhas_c = [[Paragraph("Componente", s_th), Paragraph("% Custo", ParagraphStyle("thr", parent=s_th, alignment=2)), Paragraph("Valor (R$)", ParagraphStyle("thr", parent=s_th, alignment=2))]]
    for k, v in res["componentes"].items():
        linhas_c.append([Paragraph(txt(k), s_tc), Paragraph(pct(v, res["custo_total"]), s_tr), Paragraph(brl(v), s_tr)])
    linhas_c.append([Paragraph("<b>CUSTO TOTAL</b>", s_tc), Paragraph("100,0%", s_tr), Paragraph(f"<b>{brl(res['custo_total'])}</b>", s_tr)])
    linhas_c.append([Paragraph(f"Impostos ({res['impostos_pct']*100:.1f}%) + Glosa ({res['glosa_pct']*100:.1f}%)", s_tc), Paragraph("—", s_tr), Paragraph(brl(res["impostos_rs"] + res["glosa_rs"]), s_tr)])
    linhas_c.append([Paragraph("Honorários Repassados (fora margem)", s_tc), Paragraph("—", s_tr), Paragraph(brl(res["honorarios_repassados"]), s_tr)])
    linhas_c.append([Paragraph("<b>PREÇO FINAL</b>", s_tc), Paragraph("—", s_tr), Paragraph(f"<b>{brl(res['preco_final'])}</b>", s_tr)])
    tc = Table(linhas_c, colWidths=[largura * 0.58, largura * 0.16, largura * 0.26], repeatRows=1)
    tc.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), primaria),
        ("GRID", (0, 0), (-1, -1), 0.4, borda),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, fundo]),
        ("BACKGROUND", (0, -1), (-1, -1), fundo_ok),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    story.append(tc)

    df_ext = estudo.get("df_extras", tabela_extras_vazia())
    if df_ext is not None and not df_ext.empty:
        story.append(Paragraph("3. Itens Extras / OPME", s_sec))
        linhas_e = [[Paragraph("Categoria", s_th), Paragraph("Descrição", s_th), Paragraph("Qtde", ParagraphStyle("thr", parent=s_th, alignment=2)), Paragraph("Subtotal", ParagraphStyle("thr", parent=s_th, alignment=2))]]
        for _, r in df_ext.iterrows():
            q = _safe_float(r.get("qtde"), 0.0)
            vu = _safe_float(r.get("valor_unit"), 0.0)
            linhas_e.append([Paragraph(txt(r.get("categoria")), s_tc), Paragraph(txt(r.get("descricao")), s_tc), Paragraph(num_br(q, 2), s_tr), Paragraph(brl(q * vu), s_tr)])
        te = Table(linhas_e, colWidths=[largura * 0.18, largura * 0.48, largura * 0.12, largura * 0.22], repeatRows=1)
        te.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), destaque),
            ("GRID", (0, 0), (-1, -1), 0.4, borda),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, fundo]),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        story.append(te)

    obs = cad.get("observacoes") or sim.get("observacoes_fechamento")
    story.append(Paragraph("4. Observações", s_sec))
    obs_tbl = Table([[Paragraph(txt(obs, "Sem observações registradas."), s_val)]], colWidths=[largura])
    obs_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.4, borda),
        ("BACKGROUND", (0, 0), (-1, -1), fundo),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(obs_tbl)
    story.append(Spacer(1, 18))

    ass = Table([
        ["", "", ""],
        [Paragraph("Responsável pelo Estudo", ParagraphStyle("a1", parent=s_lbl, alignment=1)), "", Paragraph("Aprovação / Diretoria", ParagraphStyle("a2", parent=s_lbl, alignment=1))],
    ], colWidths=[largura * 0.44, largura * 0.12, largura * 0.44])
    ass.setStyle(TableStyle([
        ("LINEABOVE", (0, 1), (0, 1), 0.6, muted),
        ("LINEABOVE", (2, 1), (2, 1), 0.6, muted),
        ("TOPPADDING", (0, 1), (-1, 1), 4),
    ]))
    story.append(ass)

    doc.build(story, canvasmaker=_Canvas)
    pdf_bytes = buf.getvalue()
    nome_arq = _nome_arquivo_pdf(estudo)

    try:
        import config as cfg
        if getattr(cfg, "SAVE_PDF_TO_DISK", False):
            out_dir = Path(getattr(cfg, "PDF_OUTPUT_DIR", "data/pdfs"))
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / nome_arq).write_bytes(pdf_bytes)
    except Exception:
        pass

    return pdf_bytes, nome_arq
