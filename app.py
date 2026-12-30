"""
Sistema de Precificação de Pacotes Cirúrgicos — versão Streamlit
Baseado na arquitetura e identidade visual do Dash-Custos.py.
"""
import inspect
import io
import pickle
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import precificacao_core as pc

COR_DIRETO, COR_RATEIO, COR_RATEADO, COR_GRUPO = "#2f6fed", "#f08c2e", "#16a37f", "#8b5cf6"
DATA_DIR = Path(__file__).parent / "dados"

st.set_page_config(page_title="Precificação Cirúrgica — Feso", page_icon="🩺", layout="wide")
st.markdown(
    """<style>
    .block-container{padding-top:1.8rem;max-width:1600px}
    [data-testid="stMetricValue"]{font-size:1.35rem}
    [data-testid="stMetricLabel"] p{font-size:.8rem;opacity:.7}
    h3{font-size:1rem!important;margin-bottom:.2rem}
    </style>""",
    unsafe_allow_html=True,
)


# ======================================================================
# Utilitários (mesmo padrão do Dash-Custos.py)
# ======================================================================
def mostrar(func, *args, **kw):
    if "width" not in inspect.signature(func).parameters:
        return func(*args, use_container_width=True, **kw)
    try:
        return func(*args, width="stretch", **kw)
    except (TypeError, st.errors.StreamlitAPIException):
        return func(*args, use_container_width=True, **kw)


def tabela(df, fmt=None, altura=None, **kw):
    obj = df.style.format(fmt) if fmt else df
    return mostrar(st.dataframe, obj, hide_index=True, height=altura or min(36 * (len(df) + 1) + 3, 380), **kw)


@st.cache_data(show_spinner="Lendo planilha…")
def ler_excel(conteudo: bytes, aba: str | int = 0) -> pd.DataFrame:
    return pd.read_excel(io.BytesIO(conteudo), sheet_name=aba)


# ======================================================================
# Estado e Persistência (dados/*.pkl)
# ======================================================================
def _arq(nome: str) -> Path:
    return DATA_DIR / f"{nome}.pkl"


def salvar_objeto(nome: str, obj):
    DATA_DIR.mkdir(exist_ok=True)
    with open(_arq(nome), "wb") as f:
        pickle.dump(obj, f)


def carregar_objeto(nome: str, default):
    arq = _arq(nome)
    if arq.exists():
        with open(arq, "rb") as f:
            return pickle.load(f)
    return default


def remover_objeto(nome: str):
    _arq(nome).unlink(missing_ok=True)


def iniciar_estado():
    defaults = {
        "df_bi": None,
        "parametros": pc.parametros_iniciais(),
        "df_kits": pc.kits_coletivo_iniciais(),
        "df_ajustes": pc.tabela_ajustes_vazia(),
        "df_extras": pc.itens_extras_vazio(),
        "pacotes_salvos": [],
    }
    for chave, valor_padrao in defaults.items():
        if chave not in st.session_state:
            st.session_state[chave] = carregar_objeto(chave, valor_padrao)


iniciar_estado()


# ======================================================================
# Gráficos Plotly (pt-BR)
# ======================================================================
def grafico_composicao(componentes: dict):
    itens = [(k, v) for k, v in componentes.items() if v > 0]
    if not itens:
        return None
    itens.sort(key=lambda x: x[1], reverse=True)
    nomes = [x[0] for x in itens]
    valores = [x[1] for x in itens]
    cores = [COR_DIRETO, COR_RATEIO, COR_RATEADO, COR_GRUPO] * 3

    fig = go.Figure(go.Bar(
        x=valores,
        y=nomes,
        orientation="h",
        marker_color=cores[: len(itens)],
        hovertemplate="<b>%{y}</b>: R$ %{x:,.2f}<extra></extra>",
    ))
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(
        height=max(200, len(itens) * 38 + 50),
        margin=dict(l=0, r=15, t=10, b=10),
        separators=",.",
        hoverlabel=dict(
            bgcolor="rgba(25, 28, 36, 0.95)",
            font_size=13,
            font_family="Segoe UI, sans-serif",
            font_color="#ffffff",
        ),
    )
    return fig


# ======================================================================
# PÁGINA 1 — Importar BI & Auditoria
# ======================================================================
def pagina_importacao():
    st.title("📥 Importar Base do BI & Auditoria")
    t1, t2 = st.tabs(["Upload de Arquivo (.xlsx)", "Arquivos Carregados & Diagnóstico"])

    with t1:
        arq = st.file_uploader("Exportação de consumo do BI (.xlsx)", type=["xlsx"], key="up_bi")
        if arq is not None:
            df_atual = st.session_state["df_bi"]
            if df_atual is not None and not df_atual.empty and "arquivo_origem" in df_atual.columns:
                if arq.name in df_atual["arquivo_origem"].unique():
                    st.warning(f"⚠️ O arquivo '{arq.name}' já está na base. Se continuar, os valores serão duplicados.")

            xls = pd.ExcelFile(io.BytesIO(arq.getvalue()))
            aba_sel = st.selectbox("Aba com a base do BI", xls.sheet_names, index=0)
            proc_padrao = st.text_input(
                "Nome padrão do procedimento (usado se o arquivo não tiver coluna de procedimento)",
                value="Cateterismo",
            )

            raw = ler_excel(arq.getvalue(), aba_sel)
            auto = pc.auto_mapear(raw.columns, pc.CAMPOS_BI)
            faltando = [rot for ch, rot, obr, _ in pc.CAMPOS_BI if obr and not auto[ch]]
            opcoes = ["— não usar —"] + [str(c) for c in raw.columns]
            mapa = {}

            with st.expander("Mapeamento de colunas (Paciente é ignorado por LGPD)", expanded=bool(faltando)):
                c1, c2 = st.columns(2)
                for idx, (ch, rot, obr, _) in enumerate(pc.CAMPOS_BI):
                    alvo = c1 if idx % 2 == 0 else c2
                    padrao = opcoes.index(str(auto[ch])) if auto[ch] is not None else 0
                    with alvo:
                        esc = st.selectbox(rot + (" *" if obr else ""), opcoes, index=padrao, key=f"map_bi_{ch}_{arq.name}")
                        mapa[ch] = None if esc == opcoes[0] else esc

            ainda = [rot for ch, rot, obr, _ in pc.CAMPOS_BI if obr and not mapa[ch]]
            if ainda:
                st.error("Faltam colunas obrigatórias: " + ", ".join(ainda))
            elif st.button("📥 Limpar e Adicionar à Base BI", type="primary"):
                df_novo, meta = pc.normalizar_bi(raw, mapa, procedimento_padrao=proc_padrao.strip() or "Sem Procedimento")
                df_novo["arquivo_origem"] = arq.name

                df_final = (
                    pd.concat([df_atual, df_novo], ignore_index=True)
                    if df_atual is not None and not df_atual.empty
                    else df_novo
                )
                st.session_state["df_bi"] = df_final
                salvar_objeto("df_bi", df_final)
                st.success(
                    f"✅ {meta['linhas_validas']} linhas válidas importadas "
                    f"({meta['linhas_descartadas']} linhas vazias/rodapé descartadas)."
                )

    with t2:
        df_bi = st.session_state["df_bi"]
        if df_bi is None or df_bi.empty:
            return st.info("Nenhuma base do BI carregada no momento.")

        diag = pc.diagnostico_bi(df_bi)
        st.markdown("#### Resumo de Qualidade da Base")
        cols = st.columns(5)
        metricas = [
            ("Atendimentos", str(diag["n_atendimentos"])),
            ("Produtos Únicos", str(diag["n_produtos"])),
            ("Linhas QT = 0", f"{diag['n_qt_zero']} ({pc.brl(diag['vl_qt_zero'])})"),
            ("Divergência QT×VL", f"{diag['n_divergencias']} ({diag['pct_divergencias']:.1f}%)".replace(".", ",")),
            ("Setor Destino Vazio", str(diag["n_setor_vazio"])),
        ]
        for col, (rot, val) in zip(cols, metricas):
            with col.container(border=True):
                st.metric(rot, val)

        if diag["n_produtos_vu_anomalo"] > 0:
            with st.expander(f"⚠️ {diag['n_produtos_vu_anomalo']} produtos com VL Unitário variando mais de 1,5x no BI"):
                t_anom = diag["df_vu_anomalo"].rename(columns={
                    "cd_produto": "Código",
                    "produto": "Produto",
                    "vu_min": "Unit. Mín",
                    "vu_max": "Unit. Máx",
                    "n_linhas": "Linhas",
                    "razao_max_min": "Razão Máx/Mín",
                })
                tabela(t_anom, {"Unit. Mín": pc.brl, "Unit. Máx": pc.brl, "Razão Máx/Mín": lambda v: f"{v:.1f}x".replace(".", ",")})

        st.markdown("#### 📂 Arquivos Importados")
        for arq_nome in df_bi["arquivo_origem"].unique():
            sub = df_bi[df_bi["arquivo_origem"] == arq_nome]
            with st.container(border=True):
                c_info, c_btn = st.columns([3, 1])
                c_info.markdown(f"📄 **{arq_nome}**")
                c_info.caption(
                    f"{len(sub):,} linhas válidas | {sub['atendimento'].nunique()} atendimentos | "
                    f"VL Total BI: {pc.brl(sub['vl_total'].sum())}"
                )
                if c_btn.button("🗑️ Excluir", key=f"del_bi_{arq_nome}"):
                    restante = df_bi[df_bi["arquivo_origem"] != arq_nome]
                    if restante.empty:
                        st.session_state["df_bi"] = None
                        remover_objeto("df_bi")
                    else:
                        st.session_state["df_bi"] = restante
                        salvar_objeto("df_bi", restante)
                    st.rerun()


# ======================================================================
# PÁGINA 2 — Revisão Assistencial (Média BI vs. Ajuste)
# ======================================================================
def pagina_revisao():
    st.title("🩺 Revisão Assistencial — Média BI vs. Ajuste")
    df_bi = st.session_state["df_bi"]
    if df_bi is None or df_bi.empty:
        return st.warning("Importe uma base na página 'Importar BI & Auditoria'.")

    procs = sorted(df_bi["procedimento"].unique())
    c1, c2, c3 = st.columns([2, 2, 2])
    with c1:
        proc_sel = st.selectbox("Procedimento", procs)
    with c2:
        atends_disp = sorted(df_bi[df_bi["procedimento"] == proc_sel]["atendimento"].unique())
        atends_sel = st.multiselect("Atendimentos da amostra (vazio = todos)", options=atends_disp)
    with c3:
        ignorar_zero = st.checkbox("Ignorar linhas QT = 0 no custo unitário ponderado", value=True)

    df_est = pc.calcular_estatisticas_bi(df_bi, proc_sel, atends_sel or None, ignorar_qt_zero_preco=ignorar_zero)
    df_vis = pc.aplicar_ajustes_assistenciais(df_est, st.session_state["df_ajustes"], proc_sel)

    # KPIs de impacto entre estatística pura e revisão assistencial
    tot_bi = float(df_vis["custo_bi_medio"].sum())
    tot_apr = float(df_vis["custo_aprovado"].sum())
    n_aj = int((df_vis["origem"] == "Ajuste Assistencial").sum())
    n_sem_qt = int(df_vis["preco_sem_qt_pos"].sum())

    k1, k2, k3, k4 = st.columns(4)
    for col, (rot, val) in zip([k1, k2, k3, k4], [
        ("Custo Médio BI (ponderado)", pc.brl(tot_bi)),
        ("Custo Aprovado (c/ ajustes)", pc.brl(tot_apr)),
        ("Impacto dos Ajustes", pc.brl(tot_apr - tot_bi)),
        ("Itens Ajustados / Só QT=0", f"{n_aj} / {n_sem_qt}"),
    ]):
        with col.container(border=True):
            st.metric(rot, val)

    st.caption("As colunas **Média BI**, **Mediana BI** e **Custo Unit. Ponderado** são somente leitura; edite apenas **Categoria**, **Qtd. Aprovada**, **Unit. Override** e **Justificativa**.")

    col_f1, col_f2 = st.columns([2, 2])
    busca = col_f1.text_input("Buscar item por código ou nome", placeholder="Ex.: HENETIX, 5863, AGULHA...")
    so_ajustados = col_f2.checkbox("Mostrar apenas itens com Ajuste Assistencial ou só QT=0", value=False)

    mascara = pd.Series(True, index=df_vis.index)
    if busca:
        b = busca.strip().lower()
        mascara &= df_vis["cd_produto"].str.lower().str.contains(b) | df_vis["produto"].str.lower().str.contains(b)
    if so_ajustados:
        mascara &= (df_vis["origem"] == "Ajuste Assistencial") | df_vis["preco_sem_qt_pos"]

    df_edit_in = df_vis[mascara][[
        "cd_produto", "produto", "estoque", "categoria",
        "n_atend_com_uso", "freq_uso_pct", "media_bi", "mediana_bi",
        "qtde_aprovada", "vl_unit_ponderado", "vl_unit_override",
        "custo_bi_medio", "custo_aprovado", "origem", "justificativa",
    ]].copy()

    editado = st.data_editor(
        df_edit_in,
        hide_index=True,
        use_container_width=True,
        height=460,
        key=f"editor_bi_{proc_sel}",
        disabled=[
            "cd_produto", "produto", "estoque", "n_atend_com_uso", "freq_uso_pct",
            "media_bi", "mediana_bi", "vl_unit_ponderado", "custo_bi_medio", "custo_aprovado", "origem",
        ],
        column_config={
            "cd_produto": "Cód.",
            "produto": st.column_config.TextColumn("Produto", width="large"),
            "estoque": "Farmácia / Estoque",
            "categoria": st.column_config.SelectboxColumn("Categoria", options=pc.CATEGORIAS_ITEM),
            "n_atend_com_uso": st.column_config.NumberColumn("Atend. c/ Uso", format="%d"),
            "freq_uso_pct": st.column_config.NumberColumn("% Uso", format="%.0f%%"),
            "media_bi": st.column_config.NumberColumn("Média BI", format="%.2f"),
            "mediana_bi": st.column_config.NumberColumn("Mediana BI", format="%.2f"),
            "qtde_aprovada": st.column_config.NumberColumn("Qtd. Aprovada", min_value=0.0, step=0.5, format="%.2f"),
            "vl_unit_ponderado": st.column_config.NumberColumn("Unit. BI (Pond.)", format="R$ %.4f"),
            "vl_unit_override": st.column_config.NumberColumn("Unit. Override", min_value=0.0, format="R$ %.4f"),
            "custo_bi_medio": st.column_config.NumberColumn("Total BI", format="R$ %.2f"),
            "custo_aprovado": st.column_config.NumberColumn("Total Aprov.", format="R$ %.2f"),
            "origem": "Origem",
            "justificativa": st.column_config.TextColumn("Justificativa", width="medium"),
        },
    )

    if st.button("💾 Salvar Revisão Assistencial (itens exibidos)", type="primary"):
        # Mantém edições também de itens não exibidos pelo filtro
        df_merge_save = df_vis.copy()
        for _, row in editado.iterrows():
            idx = df_merge_save.index[
                (df_merge_save["cd_produto"] == row["cd_produto"])
                & (df_merge_save["estoque"] == row["estoque"])
            ]
            if len(idx):
                for col_ed in ("categoria", "qtde_aprovada", "vl_unit_override", "justificativa"):
                    df_merge_save.loc[idx, col_ed] = row[col_ed]

        df_aj_final = pc.extrair_ajustes_para_salvar(df_merge_save, st.session_state["df_ajustes"], proc_sel)
        st.session_state["df_ajustes"] = df_aj_final
        salvar_objeto("df_ajustes", df_aj_final)
        st.success("✅ Ajustes assistenciais salvos com sucesso!")
        st.rerun()

    st.markdown("---")
    st.subheader("Itens Extras (fora do BI — ex.: OPME ou medicamentos ausentes)")
    extras_all = st.session_state["df_extras"]
    extras_proc = extras_all[extras_all["procedimento"] == proc_sel].copy()
    extras_ed = st.data_editor(
        extras_proc[["categoria", "codigo", "descricao", "qtde", "valor_unit", "obs"]],
        num_rows="dynamic",
        hide_index=True,
        use_container_width=True,
        key=f"editor_extras_{proc_sel}",
        column_config={
            "categoria": st.column_config.SelectboxColumn("Categoria", options=["OPME", "Material", "Medicamento", "Outro"]),
            "codigo": "Código",
            "descricao": "Descrição",
            "qtde": st.column_config.NumberColumn("Qtde", min_value=0.0, format="%.2f"),
            "valor_unit": st.column_config.NumberColumn("Valor Unit. (R$)", min_value=0.0, format="R$ %.2f"),
            "obs": "Observação / Justificativa",
        },
    )
    if st.button("💾 Salvar Itens Extras"):
        outros = extras_all[extras_all["procedimento"] != proc_sel].copy()
        extras_ed["procedimento"] = proc_sel
        extras_ed = extras_ed.dropna(subset=["descricao"])
        novo_extras = pd.concat([outros, extras_ed], ignore_index=True)
        st.session_state["df_extras"] = novo_extras
        salvar_objeto("df_extras", novo_extras)
        st.success("✅ Itens extras salvos!")


# ======================================================================
# PÁGINA 3 — Parâmetros & Kits de Uso Coletivo
# ======================================================================
def pagina_parametros():
    st.title("⚙️ Parâmetros & Kits de Uso Coletivo")
    st.caption("Valores editáveis enquanto não são puxados automaticamente do Dash-Custos.")

    params = st.session_state["parametros"]
    c1, c2 = st.columns(2)

    with c1:
        with st.container(border=True):
            st.markdown("### Tabela de Diárias")
            ed_diarias = st.data_editor(
                params["diarias"],
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                key="ed_diarias",
                column_config={
                    "tipo": "Tipo de Leito / Diária",
                    "valor_diaria": st.column_config.NumberColumn("Valor (R$)", min_value=0.0, format="R$ %.2f"),
                    "obs": "Observação / Fonte",
                },
            )
            if st.button("💾 Salvar Diárias", type="primary"):
                params["diarias"] = ed_diarias.dropna(subset=["tipo"]).reset_index(drop=True)
                salvar_objeto("parametros", params)
                st.success("✅ Diárias atualizadas!")

    with c2:
        with st.container(border=True):
            st.markdown("### Valor do Minuto Cirúrgico por Sala")
            ed_salas = st.data_editor(
                params["salas"],
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                key="ed_salas",
                column_config={
                    "sala": "Sala / Setor",
                    "valor_minuto": st.column_config.NumberColumn("R$ / Minuto", min_value=0.0, format="R$ %.2f"),
                    "obs": "Observação / Fonte",
                },
            )
            if st.button("💾 Salvar Minuto Cirúrgico", type="primary"):
                params["salas"] = ed_salas.dropna(subset=["sala"]).reset_index(drop=True)
                salvar_objeto("parametros", params)
                st.success("✅ Valores por minuto atualizados!")

    with st.container(border=True):
        st.markdown("### Kits de Uso Coletivo (Mat/Med não rastreados por atendimento)")
        ed_kits = st.data_editor(
            st.session_state["df_kits"],
            num_rows="dynamic",
            hide_index=True,
            use_container_width=True,
            key="ed_kits",
            column_config={
                "kit": "Nome do Kit",
                "descricao": "Descrição do Item",
                "qtde": st.column_config.NumberColumn("Qtde / Uso", min_value=0.0, format="%.2f"),
                "valor_unit": st.column_config.NumberColumn("Valor Unit. (R$)", min_value=0.0, format="R$ %.2f"),
            },
        )
        if st.button("💾 Salvar Kits de Uso Coletivo", type="primary"):
            limpo = ed_kits.dropna(subset=["kit", "descricao"]).reset_index(drop=True)
            st.session_state["df_kits"] = limpo
            salvar_objeto("df_kits", limpo)
            st.success("✅ Kits atualizados!")


# ======================================================================
# PÁGINA 4 — Simulador de Pacote & Margem
# ======================================================================
def pagina_simulador():
    st.title("🧮 Simulador de Pacote & Margem")
    df_bi = st.session_state["df_bi"]
    params = st.session_state["parametros"]
    df_kits = st.session_state["df_kits"]

    procs = sorted(df_bi["procedimento"].unique()) if df_bi is not None and not df_bi.empty else ["Cateterismo (sem BI)"]
    proc_sel = st.selectbox("Procedimento / Pacote", procs)

    # Carrega itens do BI (se houver) + revisão + extras
    if df_bi is not None and not df_bi.empty and proc_sel in df_bi["procedimento"].unique():
        df_est = pc.calcular_estatisticas_bi(df_bi, proc_sel)
        df_itens_bi = pc.aplicar_ajustes_assistenciais(df_est, st.session_state["df_ajustes"], proc_sel)
    else:
        df_itens_bi = pd.DataFrame()

    df_extras_proc = st.session_state["df_extras"]
    df_extras_proc = df_extras_proc[df_extras_proc["procedimento"] == proc_sel].copy()
    if not df_extras_proc.empty:
        df_extras_proc["total"] = (
            pd.to_numeric(df_extras_proc["qtde"], errors="coerce").fillna(0.0)
            * pd.to_numeric(df_extras_proc["valor_unit"], errors="coerce").fillna(0.0)
        )

    esq, dir_ = st.columns([1.05, 1.15], gap="medium")

    with esq:
        with st.container(border=True):
            st.markdown("### 1. Tempo de Sala & Diárias")
            salas_df = params["salas"]
            sala_sel = st.selectbox("Sala Cirúrgica", salas_df["sala"].tolist())
            vl_min = float(salas_df.loc[salas_df["sala"] == sala_sel, "valor_minuto"].iloc[0])
            tempo_min = st.number_input("Tempo cirúrgico (minutos)", min_value=0.0, value=73.0, step=1.0)
            total_tempo = tempo_min * vl_min
            st.caption(f"Taxa da sala: {pc.brl(vl_min)}/min → Total tempo: **{pc.brl(total_tempo)}**")

            st.markdown("**Diárias previstas**")
            total_diarias = 0.0
            for idx, r in params["diarias"].iterrows():
                padrao = 1.0 if str(r["tipo"]).lower() == "apartamento" else 0.0
                q = st.number_input(
                    f"{r['tipo']} ({pc.brl(r['valor_diaria'])}/diária)",
                    min_value=0.0,
                    value=padrao,
                    step=0.5,
                    key=f"sim_diaria_{idx}",
                )
                total_diarias += q * float(r["valor_diaria"])

        with st.container(border=True):
            st.markdown("### 2. Kits, Taxas & Exames")
            kits_disp = sorted(df_kits["kit"].unique()) if not df_kits.empty else []
            kits_sel = st.multiselect("Kits de Uso Coletivo incluídos", options=kits_disp, default=kits_disp)
            df_kits_sel = df_kits[df_kits["kit"].isin(kits_sel)].copy()
            total_uso_coletivo = float(
                (pd.to_numeric(df_kits_sel["qtde"], errors="coerce").fillna(0)
                 * pd.to_numeric(df_kits_sel["valor_unit"], errors="coerce").fillna(0)).sum()
            ) if not df_kits_sel.empty else 0.0
            st.caption(f"Total Kits de Uso Coletivo: **{pc.brl(total_uso_coletivo)}**")

            c_t1, c_t2 = st.columns(2)
            total_taxas = c_t1.number_input("Taxas / Equipamentos (R$)", min_value=0.0, value=0.0, step=50.0)
            total_exames = c_t2.number_input("Exames / SADT (R$)", min_value=0.0, value=0.0, step=50.0)

        with st.container(border=True):
            st.markdown("### 3. Formação de Preço")
            margem_pct = st.slider("Margem desejada sobre venda (%)", 0, 80, 50, 1) / 100.0
            c_p1, c_p2 = st.columns(2)
            impostos_pct = c_p1.number_input("Impostos (%)", min_value=0.0, max_value=50.0, value=0.0, step=0.5) / 100.0
            glosa_pct = c_p2.number_input("Provisão de glosa (%)", min_value=0.0, max_value=50.0, value=0.0, step=0.5) / 100.0
            honorarios = st.number_input("Honorários médicos repassados (fora da margem, R$)", min_value=0.0, value=0.0, step=100.0)

    # Totais de Mat/Med/OPME (BI revisado + extras manuais)
    def soma_cat(cat: str) -> float:
        s_bi = float(df_itens_bi.loc[df_itens_bi["categoria"] == cat, "custo_aprovado"].sum()) if not df_itens_bi.empty else 0.0
        s_ex = float(df_extras_proc.loc[df_extras_proc["categoria"] == cat, "total"].sum()) if not df_extras_proc.empty else 0.0
        return s_bi + s_ex

    tot_mat = soma_cat("Material")
    tot_med = soma_cat("Medicamento")
    tot_opme = soma_cat("OPME")
    tot_outros_class = soma_cat("A Classificar") + soma_cat("Outro")

    with dir_:
        try:
            res = pc.calcular_resumo_pacote(
                total_diarias=total_diarias,
                total_tempo_sala=total_tempo,
                total_taxas=total_taxas,
                total_materiais=tot_mat,
                total_medicamentos=tot_med,
                total_opme=tot_opme,
                total_uso_coletivo=total_uso_coletivo,
                total_exames=total_exames,
                total_a_classificar=tot_outros_class,
                margem_pct=margem_pct,
                impostos_pct=impostos_pct,
                glosa_pct=glosa_pct,
                honorarios_repassados=honorarios,
            )
        except ValueError as err:
            return st.error(str(err))

        k1, k2, k3 = st.columns(3)
        for col, (rot, val) in zip([k1, k2, k3], [
            ("Custo Total do Pacote", pc.brl(res["custo_total"])),
            ("Preço Sugerido (Pacote)", pc.brl(res["preco_pacote"])),
            ("Lucro Esperado", pc.brl(res["lucro_esperado"])),
        ]):
            with col.container(border=True):
                st.metric(rot, val)

        k4, k5, k6 = st.columns(3)
        for col, (rot, val) in zip([k4, k5, k6], [
            ("Markup Equivalente", f"{res['markup_pct']:.1f}%".replace(".", ",")),
            ("Impostos + Glosa", pc.brl(res["impostos_rs"] + res["glosa_rs"])),
            ("Preço Final (+ Honorários)", pc.brl(res["preco_final"])),
        ]):
            with col.container(border=True):
                st.metric(rot, val)

        with st.container(border=True):
            st.markdown("### Composição do Custo")
            fig = grafico_composicao(res["componentes"])
            if fig:
                mostrar(st.plotly_chart, fig)
            else:
                st.caption("Nenhum custo informado ainda.")

        with st.container(border=True):
            st.markdown("### Detalhamento Financeiro")
            t_res = pd.DataFrame([
                {"Componente": k, "Valor": v, "% do Custo": pc.pct(v, res["custo_total"])}
                for k, v in res["componentes"].items()
            ])
            tabela(t_res, {"Valor": pc.brl})

        meta_sim = {
            "procedimento": proc_sel,
            "sala": sala_sel,
            "tempo_min": tempo_min,
            "valor_minuto": vl_min,
            "margem_pct": margem_pct * 100.0,
            "impostos_pct": impostos_pct * 100.0,
            "glosa_pct": glosa_pct * 100.0,
            "custo_total": res["custo_total"],
            "preco_pacote": res["preco_pacote"],
            "lucro_esperado": res["lucro_esperado"],
            "honorarios_repassados": honorarios,
            "preco_final": res["preco_final"],
        }
        xls_bytes = pc.gerar_excel_orcamento(proc_sel, res, df_itens_bi, df_extras_proc, df_kits_sel, meta_sim)
        st.download_button(
            label="📊 Exportar Memória de Cálculo (.xlsx)",
            data=xls_bytes,
            file_name=f"Precificacao_{proc_sel.replace(' ', '_')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            use_container_width=True,
        )


# ======================================================================
# Navegação Lateral (mesmo padrão do Dash-Custos.py)
# ======================================================================
logo = Path(__file__).parent / "logo_feso.png"
if logo.exists():
    mostrar(st.sidebar.image, str(logo))
st.sidebar.title("Precificação Cirúrgica")
menu = st.sidebar.radio(
    "Selecione a página:",
    [
        "📥 Importar BI & Auditoria",
        "🩺 Revisão Assistencial",
        "⚙️ Parâmetros & Kits",
        "🧮 Simulador de Pacote",
    ],
)

if menu == "📥 Importar BI & Auditoria":
    pagina_importacao()
elif menu == "🩺 Revisão Assistencial":
    pagina_revisao()
elif menu == "⚙️ Parâmetros & Kits":
    pagina_parametros()
else:
    pagina_simulador()
