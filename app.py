"""
Sistema de Precificação de Pacotes Cirúrgicos — versão Streamlit.
Interface neutra (sem vínculo institucional), com fluxo guiado em 6 telas:
Iniciar Precificação, Revisão Assistencial, Simulação & Fechamento,
Histórico de Precificações (snapshots congelados + backup JSON),
Kits Padrão e Diárias & Salas.
"""
import copy
import inspect
import io
import pickle
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import precificacao_core as pc

COR_1, COR_2, COR_3, COR_4 = "#2f6fed", "#f08c2e", "#16a37f", "#8b5cf6"
DATA_DIR = Path(__file__).parent / "dados"

PAG_INICIAR = "🚀 1. Iniciar Precificação"
PAG_REVISAO = "🩺 2. Revisão Assistencial"
PAG_SIMULACAO = "🧮 3. Simulação & Fechamento"
PAG_HISTORICO = "🗂️ 4. Histórico de Precificações"
PAG_KITS = "🧰 5. Kits Padrão"
PAG_PARAMETROS = "⚙️ 6. Diárias & Salas"

MENU_OPCOES = [
    PAG_INICIAR,
    PAG_REVISAO,
    PAG_SIMULACAO,
    PAG_HISTORICO,
    PAG_KITS,
    PAG_PARAMETROS,
]

st.set_page_config(page_title="Precificação Cirúrgica", page_icon="🩺", layout="wide")
st.markdown(
    """<style>
    .block-container{padding-top:1.6rem;max-width:1600px}
    [data-testid="stMetricValue"]{font-size:1.3rem}
    [data-testid="stMetricLabel"] p{font-size:.8rem;opacity:.72}
    h3{font-size:1rem!important;margin-bottom:.25rem}
    </style>""",
    unsafe_allow_html=True,
)


# ======================================================================
# Utilitários (compatibilidade entre versões do Streamlit)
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


def _num_ou_zero(val) -> float:
    n = pd.to_numeric(val, errors="coerce")
    return 0.0 if pd.isna(n) else float(n)


@st.cache_data(show_spinner="Lendo planilha…")
def ler_excel(conteudo: bytes, aba: str | int = 0) -> pd.DataFrame:
    return pd.read_excel(io.BytesIO(conteudo), sheet_name=aba)


def ir_para(pagina: str):
    st.session_state["pending_nav"] = pagina
    st.rerun()


# ======================================================================
# Persistência Local (dados/*.pkl)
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
        try:
            with open(arq, "rb") as f:
                return pickle.load(f)
        except Exception:
            return default
    return default


def iniciar_estado():
    if "parametros" not in st.session_state:
        raw_p = carregar_objeto("parametros", None)
        st.session_state["parametros"] = pc.normalizar_parametros(raw_p)
    if "kits" not in st.session_state:
        raw_k = carregar_objeto("kits_padrao", None)
        st.session_state["kits"] = pc.normalizar_kits(raw_k)
    if "historico" not in st.session_state:
        hist = carregar_objeto("historico", [])
        st.session_state["historico"] = hist if isinstance(hist, list) else []
    if "estudo_ativo" not in st.session_state:
        st.session_state["estudo_ativo"] = carregar_objeto("estudo_ativo", None)

    if "pending_nav" in st.session_state:
        st.session_state["menu_nav"] = st.session_state.pop("pending_nav")
    if "menu_nav" not in st.session_state:
        st.session_state["menu_nav"] = PAG_INICIAR


def persistir_estudo_ativo(estudo: dict | None):
    st.session_state["estudo_ativo"] = estudo
    salvar_objeto("estudo_ativo", estudo)


def persistir_historico(historico: list[dict]):
    st.session_state["historico"] = historico
    salvar_objeto("historico", historico)


def persistir_parametros(parametros: dict):
    limpo = pc.normalizar_parametros(parametros)
    st.session_state["parametros"] = limpo
    salvar_objeto("parametros", limpo)


def persistir_kits(kits: dict):
    limpo = pc.normalizar_kits(kits)
    st.session_state["kits"] = limpo
    salvar_objeto("kits_padrao", limpo)


iniciar_estado()


# ======================================================================
# Componentes Visuais Reutilizáveis
# ======================================================================
def grafico_composicao(componentes: dict):
    itens = [(k, v) for k, v in componentes.items() if v > 0]
    if not itens:
        return None
    itens.sort(key=lambda x: x[1], reverse=True)
    nomes = [x[0] for x in itens]
    valores = [x[1] for x in itens]
    cores = [COR_1, COR_2, COR_3, COR_4] * 4

    fig = go.Figure(go.Bar(
        x=valores,
        y=nomes,
        orientation="h",
        marker_color=cores[: len(itens)],
        hovertemplate="<b>%{y}</b>: R$ %{x:,.2f}<extra></extra>",
    ))
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(
        height=max(210, len(itens) * 38 + 45),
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


def exibir_diagnostico_bi(diag: dict):
    if not diag or diag.get("n_linhas", 0) == 0:
        return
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

    anomalos = diag.get("produtos_vu_anomalo", [])
    if anomalos:
        with st.expander(f"⚠️ {len(anomalos)} produtos com VL Unitário variando mais de 1,5x no BI"):
            df_anom = pd.DataFrame(anomalos).rename(columns={
                "cd_produto": "Código",
                "produto": "Produto",
                "vu_min": "Unit. Mín",
                "vu_max": "Unit. Máx",
                "n_linhas": "Linhas",
                "razao_max_min": "Razão Máx/Mín",
            })
            tabela(
                df_anom,
                {"Unit. Mín": pc.brl, "Unit. Máx": pc.brl, "Razão Máx/Mín": lambda v: f"{v:.1f}x".replace(".", ",")},
            )


def cabecalho_estudo_ativo(estudo: dict):
    cad = estudo.get("cadastro", {})
    rotulo_status = f"🔒 {estudo['status']}" if estudo["status"] == pc.STATUS_FINALIZADO else f"📝 {estudo['status']}"
    st.caption(
        f"Estudo ativo: **{estudo['id']} · v{estudo['versao']}** | "
        f"**{cad.get('procedimento', 'Sem nome')}** | Sala: {cad.get('sala', '—')} | "
        f"Modalidade: {cad.get('modalidade', '—')} | Status: **{rotulo_status}**"
    )
    if estudo["status"] == pc.STATUS_FINALIZADO:
        st.warning(
            f"🔒 Esta versão (**{estudo['id']} v{estudo['versao']}**) está **Finalizada e congelada**. "
            "Os dados abaixo estão em modo leitura. Para alterar valores, crie uma nova versão no **Histórico**."
        )


def _seletor_upload_bi(key_prefix: str) -> tuple[pd.DataFrame | None, str | None, dict | None]:
    """Upload e mapeamento da base BI (colunas pessoais são ignoradas)."""
    arq = st.file_uploader(
        "Planilha de consumo do BI (.xlsx) — opcional para estudo manual",
        type=["xlsx"],
        key=f"{key_prefix}_uploader",
    )
    if arq is None:
        return None, None, None

    conteudo = arq.getvalue()
    xls = pd.ExcelFile(io.BytesIO(conteudo))
    aba_sel = st.selectbox("Aba com a base de dados do BI", xls.sheet_names, index=0, key=f"{key_prefix}_aba")
    raw = ler_excel(conteudo, aba_sel)

    auto = pc.auto_mapear(raw.columns, pc.CAMPOS_BI)
    faltando = [rot for ch, rot, obr, _ in pc.CAMPOS_BI if obr and not auto[ch]]
    opcoes = ["— não usar —"] + [str(c) for c in raw.columns]
    mapa = {}

    with st.expander("Mapeamento de colunas (colunas de paciente são ignoradas automaticamente)", expanded=bool(faltando)):
        c1, c2 = st.columns(2)
        for idx, (ch, rot, obr, _) in enumerate(pc.CAMPOS_BI):
            alvo = c1 if idx % 2 == 0 else c2
            padrao = opcoes.index(str(auto[ch])) if auto[ch] is not None else 0
            with alvo:
                esc = st.selectbox(
                    rot + (" *" if obr else ""),
                    opcoes,
                    index=padrao,
                    key=f"{key_prefix}_map_{ch}_{arq.name}_{aba_sel}",
                )
                mapa[ch] = None if esc == opcoes[0] else esc

    ainda = [rot for ch, rot, obr, _ in pc.CAMPOS_BI if obr and not mapa[ch]]
    if ainda:
        st.error("Faltam colunas obrigatórias: " + ", ".join(ainda))
        return None, None, None

    df_limpo, meta = pc.normalizar_bi(raw, mapa)
    diag = pc.diagnostico_bi(df_limpo)
    st.success(
        f"Prévia validada: **{meta['linhas_validas']}** linhas úteis "
        f"(**{meta['linhas_descartadas']}** linhas vazias ou rodapés descartados)."
    )
    exibir_diagnostico_bi(diag)
    return df_limpo, arq.name, meta


# ======================================================================
# PÁGINA 1 — Iniciar Precificação
# ======================================================================
def pagina_iniciar():
    st.title("🚀 Iniciar Precificação")
    st.caption("Cadastre o procedimento, importe opcionalmente a base do BI e selecione os Kits Padrão para abrir o estudo.")

    ativo = st.session_state["estudo_ativo"]
    if ativo is not None:
        with st.container(border=True):
            c_info, c_btn1, c_btn2 = st.columns([3.5, 1.3, 1.3])
            c_info.markdown(
                f"📌 Estudo em aberto: **{ativo['id']} v{ativo['versao']} — {ativo['cadastro'].get('procedimento', '')}** "
                f"({ativo['status']})"
            )
            if c_btn1.button("Continuar Revisão", key="btn_cont_rev"):
                ir_para(PAG_REVISAO)
            if c_btn2.button("Ir p/ Simulação", key="btn_cont_sim"):
                ir_para(PAG_SIMULACAO)

    params = st.session_state["parametros"]
    kits = st.session_state["kits"]
    salas_opcoes = params["salas"]["sala"].tolist() if not params["salas"].empty else ["Centro Cirúrgico Geral"]

    with st.container(border=True):
        st.markdown("### 1. Cadastro do Procedimento")
        c1, c2, c3 = st.columns([2.5, 1.2, 1.5])
        procedimento = c1.text_input("Nome do Procedimento *", placeholder="Ex.: Cateterismo Diagnóstico, Colecistectomia...")
        codigo_ref = c2.text_input("Código TUSS / SIGTAP", placeholder="Opcional")
        especialidade = c3.text_input("Especialidade", placeholder="Ex.: Cardiologia, Cirurgia Geral...")

        c4, c5, c6, c7 = st.columns([1.8, 1.2, 1.3, 1.2])
        sala_sel = c4.selectbox("Sala / Setor Cirúrgico *", options=salas_opcoes)
        porte_anest = c5.selectbox("Porte Anestésico", options=pc.PORTES_ANESTESICOS, index=0)
        modalidade = c6.selectbox("Modalidade", options=pc.MODALIDADES, index=0)
        data_ref = c7.date_input("Data de Referência", value=date.today(), format="DD/MM/YYYY")

        c8, c9 = st.columns(2)
        convenio_ref = c8.text_input("Convênio / Tabela de Referência (opcional)")
        responsavel = c9.text_input("Responsável pelo Estudo (opcional)")
        observacoes = st.text_area("Observações iniciais / premissas", height=70, placeholder="Ex.: Considerar 1 diária padrão; sem OPME...")

    with st.container(border=True):
        st.markdown("### 2. Importar Base de Consumo do BI (Mat/Med)")
        st.caption("Cada estudo armazena sua própria base limpa e isolada. Quando não houver base do BI, deixe vazio e siga com lançamento manual.")
        df_bi_limpo, arq_nome, meta_bi = _seletor_upload_bi("iniciar")

    with st.container(border=True):
        st.markdown("### 3. Puxar Kits Padrão (cópia congelada para este estudo)")
        kits_meta = kits["meta"]
        if kits_meta.empty:
            st.info("Nenhum kit cadastrado ainda. Você pode cadastrar em **5. Kits Padrão**.")
            kits_escolhidos, mults = [], {}
        else:
            st.caption(
                f"Kits com escopo **{pc.ESCOPO_TODOS}** ou **{sala_sel}** marcados como inclusão automática já vêm selecionados. "
                "Alterações futuras no cadastro global não mudam este estudo."
            )
            ordem = kits_meta.copy()
            ordem["compativel"] = ordem["escopo"].isin([pc.ESCOPO_TODOS, sala_sel])
            ordem = ordem.sort_values(["compativel", "auto_incluir", "kit"], ascending=[False, False, True])

            kits_escolhidos = []
            mults = {}
            for _, rk in ordem.iterrows():
                nome_k = str(rk["kit"])
                escopo_k = str(rk["escopo"])
                auto_k = bool(rk["auto_incluir"])
                comp = bool(rk["compativel"])
                vl_kit = pc.total_kit_global(kits, nome_k)
                n_itens = int((kits["itens"]["kit"] == nome_k).sum())

                ck_col, info_col, mult_col = st.columns([0.5, 3.5, 1.2])
                marcado_padrao = auto_k and comp
                incluir = ck_col.checkbox(
                    "Incluir",
                    value=marcado_padrao,
                    key=f"ini_kit_ck_{nome_k}_{sala_sel}",
                    label_visibility="collapsed",
                )
                badge = "🟢 compatível" if comp else "⚪ outro escopo"
                tag_auto = " · **Automático**" if auto_k else ""
                info_col.markdown(
                    f"**{nome_k}** ({n_itens} itens · {pc.brl(vl_kit)}/kit) — Escopo: `{escopo_k}` ({badge}){tag_auto}"
                )
                if incluir:
                    mult = mult_col.number_input(
                        "Qtde kits",
                        min_value=0.0,
                        value=1.0,
                        step=0.5,
                        key=f"ini_kit_mult_{nome_k}_{sala_sel}",
                        label_visibility="collapsed",
                    )
                    kits_escolhidos.append(nome_k)
                    mults[nome_k] = mult
                else:
                    mult_col.caption("—")

    c_a1, _ = st.columns([2, 1])
    if c_a1.button("🚀 Criar Estudo e Avançar", type="primary"):
        if not procedimento.strip():
            st.error("Informe o **Nome do Procedimento** antes de iniciar.")
        else:
            cadastro = {
                "procedimento": procedimento,
                "codigo_tuss_sigtap": codigo_ref,
                "especialidade": especialidade,
                "sala": sala_sel,
                "porte_anestesico": porte_anest,
                "modalidade": modalidade,
                "convenio_ref": convenio_ref,
                "responsavel": responsavel,
                "data_referencia": data_ref.isoformat(),
                "observacoes": observacoes,
            }
            novo = pc.criar_estudo(
                cadastro=cadastro,
                parametros=params,
                kits=kits,
                nomes_kits=kits_escolhidos,
                multiplicadores=mults,
                df_bi_limpo=df_bi_limpo,
                arquivo_bi_nome=arq_nome,
                meta_importacao=meta_bi,
                historico=st.session_state["historico"],
            )
            novo, hist = pc.salvar_no_historico(novo, st.session_state["historico"])
            persistir_historico(hist)
            persistir_estudo_ativo(novo)
            destino = PAG_REVISAO if df_bi_limpo is not None and not df_bi_limpo.empty else PAG_SIMULACAO
            ir_para(destino)


# ======================================================================
# PÁGINA 2 — Revisão Assistencial
# ======================================================================
def pagina_revisao():
    st.title("🩺 Revisão Assistencial")
    estudo = st.session_state["estudo_ativo"]
    if estudo is None:
        st.info("Nenhum estudo ativo no momento. Inicie uma nova precificação ou abra um registro do Histórico.")
        c1, c2 = st.columns(2)
        if c1.button("Ir para 1. Iniciar Precificação", type="primary"):
            ir_para(PAG_INICIAR)
        if c2.button("Ir para 4. Histórico"):
            ir_para(PAG_HISTORICO)
        return

    cabecalho_estudo_ativo(estudo)
    bloqueado = estudo["status"] == pc.STATUS_FINALIZADO
    est_key = f"{estudo['id']}_v{estudo['versao']}"

    t_bi, t_extras, t_kits = st.tabs([
        "📊 Itens do BI (Média vs. Ajuste)",
        "➕ Itens Extras / OPME",
        "🧰 Kits deste Estudo (Snapshot)",
    ])

    # ---------- Tab 1: Itens do BI ----------
    with t_bi:
        df_bi = estudo.get("df_bi_limpo", pc.tabela_bi_vazia())
        if df_bi.empty:
            st.info("Este estudo foi iniciado sem planilha do BI. Você pode continuar só com Itens Extras e Kits ou anexar uma base agora.")
            if not bloqueado:
                df_novo, arq_nome, meta_bi = _seletor_upload_bi(f"rev_anexar_{est_key}")
                if df_novo is not None and not df_novo.empty:
                    if st.button("📥 Vincular esta base BI ao estudo", type="primary", key=f"btn_vinc_bi_{est_key}"):
                        estudo["df_bi_limpo"] = df_novo
                        estudo["arquivo_bi_nome"] = arq_nome
                        estudo["meta_importacao"] = meta_bi
                        estudo["diagnostico_bi"] = pc.diagnostico_bi(df_novo)
                        estudo["status"] = pc.STATUS_REVISAO
                        estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                        persistir_historico(hist)
                        persistir_estudo_ativo(estudo)
                        st.rerun()
        else:
            todos_atend = sorted(df_bi["atendimento"].astype(str).unique())
            exc_atual = [a for a in estudo.get("atendimentos_excluidos", []) if a in todos_atend]

            c_f1, c_f2 = st.columns([2.5, 1.5])
            exc_sel = c_f1.multiselect(
                f"Excluir atendimentos fora do padrão (amostra total: {len(todos_atend)})",
                options=todos_atend,
                default=exc_atual,
                disabled=bloqueado,
                key=f"rev_exc_{est_key}",
            )
            ignorar_zero = c_f2.checkbox(
                "Ignorar linhas QT = 0 no custo unitário ponderado",
                value=bool(estudo.get("ignorar_qt_zero_preco", True)),
                disabled=bloqueado,
                key=f"rev_ign_{est_key}",
            )

            if not bloqueado and (exc_sel != exc_atual or ignorar_zero != bool(estudo.get("ignorar_qt_zero_preco", True))):
                estudo["atendimentos_excluidos"] = exc_sel
                estudo["ignorar_qt_zero_preco"] = ignorar_zero
                estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(estudo)

            df_est = pc.calcular_estatisticas_bi(
                df_bi,
                atendimentos_excluidos=estudo.get("atendimentos_excluidos", []),
                ignorar_qt_zero_preco=bool(estudo.get("ignorar_qt_zero_preco", True)),
            )
            if df_est.empty:
                st.warning("Todos os atendimentos foram excluídos da amostra. Remova pelo menos um da lista acima.")
            else:
                df_vis = pc.aplicar_ajustes_assistenciais(df_est, estudo.get("df_ajustes", pc.tabela_ajustes_vazia()))

                tot_bi = float(df_vis["custo_bi_medio"].sum())
                tot_apr = float(df_vis["custo_aprovado"].sum())
                n_aj = int((df_vis["origem"] == "Ajuste Assistencial").sum())
                n_sem_qt = int(df_vis["preco_sem_qt_pos"].sum())

                k1, k2, k3, k4 = st.columns(4)
                for col, (rot, val) in zip([k1, k2, k3, k4], [
                    ("Custo Médio BI (pond.)", pc.brl(tot_bi)),
                    ("Custo Aprovado (c/ ajustes)", pc.brl(tot_apr)),
                    ("Impacto dos Ajustes", pc.brl(tot_apr - tot_bi)),
                    ("Ajustados / Só QT=0", f"{n_aj} / {n_sem_qt}"),
                ]):
                    with col.container(border=True):
                        st.metric(rot, val)

                cf1, cf2 = st.columns([2, 2])
                busca = cf1.text_input("Buscar por código ou produto", placeholder="Ex.: AGULHA, 5863...", key=f"rev_busca_{est_key}")
                so_aj = cf2.checkbox("Mostrar apenas itens ajustados ou só QT=0", value=False, key=f"rev_so_aj_{est_key}")

                mascara = pd.Series(True, index=df_vis.index)
                if busca.strip():
                    b = busca.strip().lower()
                    mascara &= df_vis["cd_produto"].str.lower().str.contains(b) | df_vis["produto"].str.lower().str.contains(b)
                if so_aj:
                    mascara &= (df_vis["origem"] == "Ajuste Assistencial") | df_vis["preco_sem_qt_pos"]

                cols_ed = [
                    "cd_produto", "produto", "estoque", "categoria",
                    "n_atend_com_uso", "freq_uso_pct", "media_bi", "mediana_bi",
                    "qtde_aprovada", "vl_unit_ponderado", "vl_unit_override",
                    "custo_bi_medio", "custo_aprovado", "origem", "justificativa",
                ]
                df_in = df_vis.loc[mascara, cols_ed].copy()
                df_in["qtde_aprovada"] = pd.to_numeric(df_in["qtde_aprovada"], errors="coerce").astype("float64")
                df_in["vl_unit_override"] = pd.to_numeric(df_in["vl_unit_override"], errors="coerce").astype("float64")
                df_in["justificativa"] = df_in["justificativa"].fillna("").astype(str)

                col_cfg = {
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
                }

                if bloqueado:
                    tabela(
                        df_in.rename(columns={
                            "cd_produto": "Cód.", "produto": "Produto", "estoque": "Estoque",
                            "categoria": "Categoria", "n_atend_com_uso": "Atend. c/ Uso",
                            "freq_uso_pct": "% Uso", "media_bi": "Média BI", "mediana_bi": "Mediana BI",
                            "qtde_aprovada": "Qtd. Aprov.", "vl_unit_ponderado": "Unit. Pond.",
                            "vl_unit_override": "Unit. Override", "custo_bi_medio": "Total BI",
                            "custo_aprovado": "Total Aprov.", "origem": "Origem", "justificativa": "Justificativa",
                        }),
                        {
                            "Unit. Pond.": lambda v: f"R$ {v:.4f}".replace(".", ","),
                            "Unit. Override": lambda v: "—" if pd.isna(v) else f"R$ {v:.4f}".replace(".", ","),
                            "Total BI": pc.brl,
                            "Total Aprov.": pc.brl,
                        },
                        altura=460,
                    )
                else:
                    editado = mostrar(
                        st.data_editor,
                        df_in,
                        hide_index=True,
                        height=460,
                        key=f"editor_bi_{est_key}",
                        disabled=[
                            "cd_produto", "produto", "estoque", "n_atend_com_uso", "freq_uso_pct",
                            "media_bi", "mediana_bi", "vl_unit_ponderado", "custo_bi_medio", "custo_aprovado", "origem",
                        ],
                        column_config=col_cfg,
                    )

                    b1, b2 = st.columns([2, 1])
                    if b1.button("💾 Salvar Revisão Assistencial", type="primary", key=f"btn_save_rev_{est_key}"):
                        novos_aj = pc.mesclar_ajustes_editados(df_vis, editado, estudo.get("df_ajustes", pc.tabela_ajustes_vazia()))
                        estudo["df_ajustes"] = novos_aj
                        estudo["status"] = pc.STATUS_REVISAO
                        estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                        persistir_historico(hist)
                        persistir_estudo_ativo(estudo)
                        st.success("✅ Revisão assistencial salva!")
                        st.rerun()
                    if b2.button("Ir p/ Simulação →", key=f"btn_rev_to_sim_{est_key}"):
                        ir_para(PAG_SIMULACAO)

                with st.expander("🔍 Diagnóstico de qualidade da base do BI vinculada"):
                    exibir_diagnostico_bi(estudo.get("diagnostico_bi") or pc.diagnostico_bi(df_bi))

    # ---------- Tab 2: Itens Extras / OPME ----------
    with t_extras:
        st.caption("Inclua itens que não constam na base do BI (ex.: OPME, descartáveis especiais, medicamentos em falta no período).")
        df_ext = estudo.get("df_extras", pc.tabela_extras_vazia()).copy()
        for c in ("categoria", "codigo", "descricao", "obs"):
            df_ext[c] = df_ext[c].fillna("").astype(str)
        df_ext["qtde"] = pd.to_numeric(df_ext["qtde"], errors="coerce").fillna(0.0).astype("float64")
        df_ext["valor_unit"] = pd.to_numeric(df_ext["valor_unit"], errors="coerce").fillna(0.0).astype("float64")

        if bloqueado:
            if df_ext.empty:
                st.caption("Nenhum item extra cadastrado neste estudo.")
            else:
                df_ext["Subtotal"] = df_ext["qtde"] * df_ext["valor_unit"]
                tabela(df_ext, {"valor_unit": pc.brl, "Subtotal": pc.brl})
        else:
            ext_ed = mostrar(
                st.data_editor,
                df_ext[pc.COLUNAS_EXTRAS],
                num_rows="dynamic",
                hide_index=True,
                key=f"editor_extras_{est_key}",
                column_config={
                    "categoria": st.column_config.SelectboxColumn("Categoria", options=pc.CATEGORIAS_EXTRAS, default="OPME"),
                    "codigo": "Código",
                    "descricao": st.column_config.TextColumn("Descrição", width="large"),
                    "qtde": st.column_config.NumberColumn("Qtde", min_value=0.0, format="%.2f", default=1.0),
                    "valor_unit": st.column_config.NumberColumn("Valor Unit. (R$)", min_value=0.0, format="R$ %.2f", default=0.0),
                    "obs": "Observação / Justificativa",
                },
            )
            subtotal_ext = float((pd.to_numeric(ext_ed["qtde"], errors="coerce").fillna(0) * pd.to_numeric(ext_ed["valor_unit"], errors="coerce").fillna(0)).sum())
            st.caption(f"Total Itens Extras / OPME: **{pc.brl(subtotal_ext)}**")
            if st.button("💾 Salvar Itens Extras", type="primary", key=f"btn_save_ext_{est_key}"):
                limpo = ext_ed.copy()
                limpo["descricao"] = limpo["descricao"].fillna("").astype(str).str.strip()
                limpo = limpo[limpo["descricao"] != ""].reset_index(drop=True)
                limpo["categoria"] = limpo["categoria"].fillna("OPME").astype(str)
                limpo["codigo"] = limpo["codigo"].fillna("").astype(str)
                limpo["obs"] = limpo["obs"].fillna("").astype(str)
                limpo["qtde"] = pd.to_numeric(limpo["qtde"], errors="coerce").fillna(0.0).astype("float64")
                limpo["valor_unit"] = pd.to_numeric(limpo["valor_unit"], errors="coerce").fillna(0.0).astype("float64")
                estudo["df_extras"] = limpo[pc.COLUNAS_EXTRAS]
                estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(estudo)
                st.success("✅ Itens extras salvos!")
                st.rerun()

    # ---------- Tab 3: Kits Vinculados (Snapshot) ----------
    with t_kits:
        st.caption(
            "Estes kits são uma **cópia congelada** vinculada apenas a este estudo. "
            "Editar multiplicador ou itens aqui não altera o cadastro global em **5. Kits Padrão**."
        )
        kits_vinc = estudo.get("kits_vinculados", [])
        st.metric("Total Kits no Estudo", pc.brl(pc.total_kits_snapshot(kits_vinc)))

        if not bloqueado:
            kits_globais = st.session_state["kits"]
            nomes_globais = kits_globais["meta"]["kit"].tolist()
            c_add1, c_add2, c_add3 = st.columns([2.5, 1.3, 1.5])
            novo_kit_nome = c_add1.selectbox("Adicionar kit do cadastro global", options=[""] + nomes_globais, key=f"sel_add_kit_{est_key}")
            if c_add2.button("➕ Adicionar Kit", key=f"btn_add_kit_{est_key}") and novo_kit_nome:
                existentes = {k["kit"] for k in kits_vinc}
                if novo_kit_nome in existentes:
                    st.warning("Este kit já está vinculado ao estudo.")
                else:
                    kits_vinc.extend(pc.clonar_kits_para_estudo(kits_globais, [novo_kit_nome], {novo_kit_nome: 1.0}))
                    estudo["kits_vinculados"] = kits_vinc
                    estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                    persistir_historico(hist)
                    persistir_estudo_ativo(estudo)
                    st.rerun()

            if c_add3.button("🔄 Recarregar kits globais", key=f"btn_reload_kits_{est_key}") and kits_vinc:
                nomes = [k["kit"] for k in kits_vinc]
                mults = {k["kit"]: k.get("multiplicador", 1.0) for k in kits_vinc}
                estudo["kits_vinculados"] = pc.clonar_kits_para_estudo(kits_globais, nomes, mults)
                estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(estudo)
                st.success("Kits atualizados a partir do cadastro global!")
                st.rerun()

        if not kits_vinc:
            st.caption("Nenhum kit vinculado a este estudo.")
        else:
            for idx_k, k_snap in enumerate(kits_vinc):
                nome_k = k_snap["kit"]
                mult_k = float(k_snap.get("multiplicador", 1.0))
                df_k = pd.DataFrame(k_snap.get("itens", []), columns=["codigo", "descricao", "qtde", "valor_unit"])
                df_k["qtde"] = pd.to_numeric(df_k["qtde"], errors="coerce").fillna(0.0).astype("float64")
                df_k["valor_unit"] = pd.to_numeric(df_k["valor_unit"], errors="coerce").fillna(0.0).astype("float64")
                df_k["codigo"] = df_k["codigo"].fillna("").astype(str)
                df_k["descricao"] = df_k["descricao"].fillna("").astype(str)
                sub_k = float((df_k["qtde"] * df_k["valor_unit"]).sum() * mult_k)

                with st.expander(f"🧰 **{nome_k}** — Multiplicador: {mult_k:g}× | Subtotal: **{pc.brl(sub_k)}**", expanded=(len(kits_vinc) == 1)):
                    if bloqueado:
                        df_k["Subtotal (×mult)"] = df_k["qtde"] * df_k["valor_unit"] * mult_k
                        tabela(df_k, {"valor_unit": pc.brl, "Subtotal (×mult)": pc.brl})
                    else:
                        cm1, cm2 = st.columns([1.2, 1.2])
                        novo_mult = cm1.number_input("Multiplicador de kits", min_value=0.0, value=mult_k, step=0.5, key=f"kv_mult_{est_key}_{idx_k}")
                        if cm2.button("🗑️ Remover kit deste estudo", key=f"kv_del_{est_key}_{idx_k}"):
                            kits_vinc.pop(idx_k)
                            estudo["kits_vinculados"] = kits_vinc
                            estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                            persistir_historico(hist)
                            persistir_estudo_ativo(estudo)
                            st.rerun()

                        df_k_ed = mostrar(
                            st.data_editor,
                            df_k,
                            num_rows="dynamic",
                            hide_index=True,
                            key=f"kv_ed_{est_key}_{idx_k}",
                            column_config={
                                "codigo": "Código",
                                "descricao": st.column_config.TextColumn("Descrição", width="large"),
                                "qtde": st.column_config.NumberColumn("Qtde / Kit", min_value=0.0, format="%.2f"),
                                "valor_unit": st.column_config.NumberColumn("Valor Unit. (R$)", min_value=0.0, format="R$ %.2f"),
                            },
                        )
                        if st.button("💾 Salvar ajustes deste kit", key=f"kv_save_{est_key}_{idx_k}"):
                            limpo_k = df_k_ed.copy()
                            limpo_k["descricao"] = limpo_k["descricao"].fillna("").astype(str).str.strip()
                            limpo_k = limpo_k[limpo_k["descricao"] != ""]
                            k_snap["multiplicador"] = float(novo_mult)
                            k_snap["itens"] = [
                                {
                                    "codigo": str(r.get("codigo", "") or ""),
                                    "descricao": str(r["descricao"]),
                                    "qtde": _num_ou_zero(r.get("qtde")),
                                    "valor_unit": _num_ou_zero(r.get("valor_unit")),
                                }
                                for _, r in limpo_k.iterrows()
                            ]
                            estudo["kits_vinculados"] = kits_vinc
                            estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                            persistir_historico(hist)
                            persistir_estudo_ativo(estudo)
                            st.success(f"✅ Kit '{nome_k}' atualizado apenas neste estudo.")
                            st.rerun()


# ======================================================================
# PÁGINA 3 — Simulação & Fechamento
# ======================================================================
def _normalizar_lista_itens(df_ed: pd.DataFrame) -> list[dict]:
    itens = []
    for _, r in df_ed.iterrows():
        desc = str(r.get("descricao", "") or "").strip()
        if not desc:
            continue
        itens.append({
            "descricao": desc,
            "qtde": _num_ou_zero(r.get("qtde")),
            "valor_unit": _num_ou_zero(r.get("valor_unit")),
            "obs": str(r.get("obs", "") or "").strip(),
        })
    return itens


def pagina_simulacao():
    st.title("🧮 Simulação & Fechamento")
    estudo = st.session_state["estudo_ativo"]
    if estudo is None:
        st.info("Nenhum estudo ativo. Inicie uma precificação ou abra um registro salvo no Histórico.")
        c1, c2 = st.columns(2)
        if c1.button("Ir para 1. Iniciar Precificação", type="primary"):
            ir_para(PAG_INICIAR)
        if c2.button("Ir para 4. Histórico"):
            ir_para(PAG_HISTORICO)
        return

    cabecalho_estudo_ativo(estudo)
    bloqueado = estudo["status"] == pc.STATUS_FINALIZADO
    est_key = f"{estudo['id']}_v{estudo['versao']}"
    sim = estudo["simulacao"]

    esq, dir_ = st.columns([1.08, 1.12], gap="medium")

    with esq:
        with st.container(border=True):
            st.markdown("### 1. Tempo de Sala & Diárias (Snapshot)")
            ct1, ct2 = st.columns(2)
            tempo_min = ct1.number_input(
                "Tempo cirúrgico (minutos)",
                min_value=0.0,
                value=float(sim.get("tempo_min", 0.0)),
                step=1.0,
                disabled=bloqueado,
                key=f"sim_tempo_{est_key}",
            )
            vl_min = ct2.number_input(
                f"R$/minuto ({sim.get('sala_nome', 'Sala')})",
                min_value=0.0,
                value=float(sim.get("valor_minuto_aplicado", 0.0)),
                step=0.5,
                format="%.2f",
                disabled=bloqueado,
                key=f"sim_vlmin_{est_key}",
            )
            st.caption(f"Subtotal Tempo Cirúrgico: **{pc.brl(tempo_min * vl_min)}**")

            st.markdown("**Diárias previstas**")
            diarias_list = copy.deepcopy(sim.get("diarias_selecionadas", []))
            for idx_d, d in enumerate(diarias_list):
                cd1, cd2 = st.columns([1.8, 1.2])
                q_d = cd1.number_input(
                    f"Qtde — {d['tipo']}",
                    min_value=0.0,
                    value=float(d.get("qtde", 0.0)),
                    step=0.5,
                    disabled=bloqueado,
                    key=f"sim_dq_{est_key}_{idx_d}",
                )
                vu_d = cd2.number_input(
                    f"Valor unit. ({d['tipo']})",
                    min_value=0.0,
                    value=float(d.get("valor_diaria", 0.0)),
                    step=10.0,
                    format="%.2f",
                    disabled=bloqueado,
                    key=f"sim_dv_{est_key}_{idx_d}",
                )
                d["qtde"] = float(q_d)
                d["valor_diaria"] = float(vu_d)
            tot_diarias = sum(d["qtde"] * d["valor_diaria"] for d in diarias_list)
            st.caption(f"Subtotal Diárias: **{pc.brl(tot_diarias)}**")

        with st.container(border=True):
            st.markdown("### 2. Taxas / Equipamentos & Exames / SADT")
            st.caption("**Taxas de sala / equipamentos**")
            df_tx = pd.DataFrame(sim.get("taxas_itens", []), columns=["descricao", "qtde", "valor_unit", "obs"])
            df_tx["descricao"] = df_tx["descricao"].fillna("").astype(str)
            df_tx["obs"] = df_tx["obs"].fillna("").astype(str)
            df_tx["qtde"] = pd.to_numeric(df_tx["qtde"], errors="coerce").fillna(1.0).astype("float64")
            df_tx["valor_unit"] = pd.to_numeric(df_tx["valor_unit"], errors="coerce").fillna(0.0).astype("float64")

            if bloqueado:
                taxas_itens = sim.get("taxas_itens", [])
                if not df_tx.empty:
                    tabela(df_tx, {"valor_unit": pc.brl})
                else:
                    st.caption("Sem taxas adicionais.")
            else:
                df_tx_ed = mostrar(
                    st.data_editor,
                    df_tx,
                    num_rows="dynamic",
                    hide_index=True,
                    height=150,
                    key=f"sim_tx_{est_key}",
                    column_config={
                        "descricao": st.column_config.TextColumn("Descrição", width="medium"),
                        "qtde": st.column_config.NumberColumn("Qtde", min_value=0.0, default=1.0, format="%.2f"),
                        "valor_unit": st.column_config.NumberColumn("Valor Unit. (R$)", min_value=0.0, default=0.0, format="R$ %.2f"),
                        "obs": "Obs.",
                    },
                )
                taxas_itens = _normalizar_lista_itens(df_tx_ed)

            st.caption("**Exames / SADT**")
            df_ex = pd.DataFrame(sim.get("exames_itens", []), columns=["descricao", "qtde", "valor_unit", "obs"])
            df_ex["descricao"] = df_ex["descricao"].fillna("").astype(str)
            df_ex["obs"] = df_ex["obs"].fillna("").astype(str)
            df_ex["qtde"] = pd.to_numeric(df_ex["qtde"], errors="coerce").fillna(1.0).astype("float64")
            df_ex["valor_unit"] = pd.to_numeric(df_ex["valor_unit"], errors="coerce").fillna(0.0).astype("float64")

            if bloqueado:
                exames_itens = sim.get("exames_itens", [])
                if not df_ex.empty:
                    tabela(df_ex, {"valor_unit": pc.brl})
                else:
                    st.caption("Sem exames adicionais.")
            else:
                df_ex_ed = mostrar(
                    st.data_editor,
                    df_ex,
                    num_rows="dynamic",
                    hide_index=True,
                    height=150,
                    key=f"sim_ex_{est_key}",
                    column_config={
                        "descricao": st.column_config.TextColumn("Descrição", width="medium"),
                        "qtde": st.column_config.NumberColumn("Qtde", min_value=0.0, default=1.0, format="%.2f"),
                        "valor_unit": st.column_config.NumberColumn("Valor Unit. (R$)", min_value=0.0, default=0.0, format="R$ %.2f"),
                        "obs": "Obs.",
                    },
                )
                exames_itens = _normalizar_lista_itens(df_ex_ed)

        with st.container(border=True):
            st.markdown("### 3. Formação de Preço")
            margem_pct = st.slider(
                "Margem desejada sobre preço de venda (%)",
                0,
                80,
                int(round(float(sim.get("margem_pct", 0.50)) * 100)),
                1,
                disabled=bloqueado,
                key=f"sim_marg_{est_key}",
            ) / 100.0
            cp1, cp2 = st.columns(2)
            impostos_pct = cp1.number_input(
                "Impostos (%)",
                min_value=0.0,
                max_value=50.0,
                value=float(sim.get("impostos_pct", 0.0)) * 100.0,
                step=0.5,
                disabled=bloqueado,
                key=f"sim_imp_{est_key}",
            ) / 100.0
            glosa_pct = cp2.number_input(
                "Provisão de glosa (%)",
                min_value=0.0,
                max_value=50.0,
                value=float(sim.get("glosa_pct", 0.0)) * 100.0,
                step=0.5,
                disabled=bloqueado,
                key=f"sim_glo_{est_key}",
            ) / 100.0
            honorarios = st.number_input(
                "Honorários médicos repassados (fora da margem, R$)",
                min_value=0.0,
                value=float(sim.get("honorarios_repassados", 0.0)),
                step=100.0,
                format="%.2f",
                disabled=bloqueado,
                key=f"sim_hon_{est_key}",
            )

    estudo_calc = copy.deepcopy(estudo)
    if not bloqueado:
        estudo_calc["simulacao"].update({
            "tempo_min": float(tempo_min),
            "valor_minuto_aplicado": float(vl_min),
            "diarias_selecionadas": diarias_list,
            "taxas_itens": taxas_itens,
            "exames_itens": exames_itens,
            "margem_pct": float(margem_pct),
            "impostos_pct": float(impostos_pct),
            "glosa_pct": float(glosa_pct),
            "honorarios_repassados": float(honorarios),
        })

    with dir_:
        try:
            res = pc.montar_resumo_estudo(estudo_calc, ignorar_congelado=(not bloqueado))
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
                st.caption("Nenhum custo preenchido ainda.")

        with st.container(border=True):
            st.markdown("### Detalhamento Financeiro")
            t_res = pd.DataFrame([
                {"Componente": k, "Valor": v, "% do Custo": pc.pct(v, res["custo_total"])}
                for k, v in res["componentes"].items()
            ])
            tabela(t_res, {"Valor": pc.brl})

        if not bloqueado:
            c_s1, c_s2 = st.columns(2)
            if c_s1.button("💾 Salvar Progresso no Histórico", key=f"btn_save_prog_{est_key}"):
                est_salvo, hist = pc.salvar_no_historico(estudo_calc, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(est_salvo)
                st.success(f"✅ {est_salvo['id']} v{est_salvo['versao']} salvo no histórico ({est_salvo['status']}).")
                st.rerun()

            if c_s2.button("🔒 Finalizar e Congelar Precificação", type="primary", key=f"btn_freeze_{est_key}"):
                est_salvo, hist = pc.salvar_no_historico(estudo_calc, st.session_state["historico"], congelar=True)
                persistir_historico(hist)
                persistir_estudo_ativo(est_salvo)
                st.success(f"🔒 {est_salvo['id']} v{est_salvo['versao']} finalizado e congelado no Histórico!")
                st.rerun()
        else:
            if st.button("🧬 Criar Nova Versão Editável (v+1)", type="primary", key=f"btn_new_v_sim_{est_key}"):
                novo_v = pc.duplicar_como_nova_versao(estudo, st.session_state["historico"], atualizar_parametros=False)
                novo_v, hist = pc.salvar_no_historico(novo_v, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(novo_v)
                st.rerun()

        xls_bytes = pc.gerar_excel_orcamento(estudo_calc, res)
        nome_arq = f"{estudo_calc['id']}_v{estudo_calc['versao']}_{estudo_calc['cadastro'].get('procedimento', 'pacote').replace(' ', '_')}.xlsx"
        mostrar(
            st.download_button,
            label="📊 Exportar Memória de Cálculo (.xlsx)",
            data=xls_bytes,
            file_name=nome_arq,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )


# ======================================================================
# PÁGINA 4 — Histórico de Precificações & Backup JSON
# ======================================================================
def pagina_historico():
    st.title("🗂️ Histórico de Precificações")
    t_hist, t_bkp = st.tabs(["📋 Precificações Salvas", "💾 Backup & Restauração (JSON)"])

    with t_hist:
        historico = st.session_state["historico"]
        if not historico:
            st.info("Nenhuma precificação salva no histórico ainda. Inicie um estudo em **1. Iniciar Precificação**.")
        else:
            linhas = []
            for h in historico:
                cad = h.get("cadastro", {})
                res = pc.montar_resumo_estudo(h)
                linhas.append({
                    "ID": h.get("id"),
                    "Versão": f"v{h.get('versao', 1)}",
                    "versao_int": int(h.get("versao", 1)),
                    "Procedimento": cad.get("procedimento", ""),
                    "Especialidade": cad.get("especialidade", "") or "—",
                    "Sala": cad.get("sala", "") or "—",
                    "Modalidade": cad.get("modalidade", "") or "—",
                    "Status": h.get("status", pc.STATUS_RASCUNHO),
                    "Custo Total": res["custo_total"],
                    "Preço Sugerido": res["preco_pacote"],
                    "Margem": f"{res['margem_pct']*100:.1f}%".replace(".", ","),
                    "Atualizado em": h.get("atualizado_em", ""),
                })
            df_h = pd.DataFrame(linhas)

            f1, f2, f3, f4 = st.columns([2.2, 1.4, 1.3, 1.3])
            busca = f1.text_input("Buscar (ID, procedimento, especialidade)", placeholder="Ex.: PREC-0001, Cateterismo...")
            esps = sorted(df_h["Especialidade"].unique())
            sel_esp = f2.multiselect("Especialidade", options=esps)
            sel_st = f3.multiselect("Status", options=pc.STATUS_OPCOES)
            mods = sorted(df_h["Modalidade"].unique())
            sel_mod = f4.multiselect("Modalidade", options=mods)

            mask = pd.Series(True, index=df_h.index)
            if busca.strip():
                b = busca.strip().lower()
                mask &= (
                    df_h["ID"].astype(str).str.lower().str.contains(b)
                    | df_h["Procedimento"].astype(str).str.lower().str.contains(b)
                    | df_h["Especialidade"].astype(str).str.lower().str.contains(b)
                )
            if sel_esp:
                mask &= df_h["Especialidade"].isin(sel_esp)
            if sel_st:
                mask &= df_h["Status"].isin(sel_st)
            if sel_mod:
                mask &= df_h["Modalidade"].isin(sel_mod)

            df_filt = df_h[mask].sort_values(["ID", "versao_int"], ascending=[False, False]).reset_index(drop=True)
            vis = df_filt.drop(columns=["versao_int"])

            st.caption("Clique em uma linha para visualizar o snapshot e acessar as ações.")
            ev = mostrar(
                st.dataframe,
                vis.style.format({"Custo Total": pc.brl, "Preço Sugerido": pc.brl}),
                hide_index=True,
                height=min(36 * (len(vis) + 1) + 3, 360),
                on_select="rerun",
                selection_mode="single-row",
                key="tbl_historico",
            )

            linhas_sel = ev.get("selection", {}).get("rows", []) if ev else []
            if linhas_sel and linhas_sel[0] < len(df_filt):
                row_sel = df_filt.iloc[linhas_sel[0]]
                idx_h = pc.indice_no_historico(historico, row_sel["ID"], int(row_sel["versao_int"]))
                est_sel = historico[idx_h] if idx_h is not None else None

                if est_sel is not None:
                    res_sel = pc.montar_resumo_estudo(est_sel)
                    cad_sel = est_sel.get("cadastro", {})
                    st.markdown("---")
                    with st.container(border=True):
                        ch1, ch2 = st.columns([3, 1.5])
                        with ch1:
                            st.markdown(f"### {est_sel['id']} · v{est_sel['versao']} — {cad_sel.get('procedimento', '')}")
                            st.caption(
                                f"Status: **{est_sel['status']}** | Origem: {est_sel.get('origem_id') or 'Original'} | "
                                f"Sala: {cad_sel.get('sala', '—')} | Convênio/Ref.: {cad_sel.get('convenio_ref') or '—'} | "
                                f"Responsável: {cad_sel.get('responsavel') or '—'}"
                            )
                        with ch2:
                            mostrar(
                                st.download_button,
                                label="📊 Baixar .xlsx",
                                data=pc.gerar_excel_orcamento(est_sel, res_sel),
                                file_name=f"{est_sel['id']}_v{est_sel['versao']}.xlsx",
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            )

                        m1, m2, m3, m4 = st.columns(4)
                        m1.metric("Custo Total", pc.brl(res_sel["custo_total"]))
                        m2.metric("Preço Sugerido", pc.brl(res_sel["preco_pacote"]))
                        m3.metric("Lucro Esperado", pc.brl(res_sel["lucro_esperado"]))
                        m4.metric("Preço Final (+ Hon.)", pc.brl(res_sel["preco_final"]))

                        t_comp = pd.DataFrame([
                            {"Componente": k, "Valor": v, "% do Custo": pc.pct(v, res_sel["custo_total"])}
                            for k, v in res_sel["componentes"].items()
                        ])
                        tabela(t_comp, {"Valor": pc.brl})

                        st.markdown("#### Ações sobre este registro")
                        a1, a2, a3 = st.columns([1.2, 1.6, 1.8])
                        if a1.button("📂 Abrir no Fluxo", type="primary", key=f"h_open_{est_sel['id']}_{est_sel['versao']}"):
                            persistir_estudo_ativo(copy.deepcopy(est_sel))
                            ir_para(PAG_SIMULACAO)

                        atualizar_cad = a2.checkbox(
                            "Atualizar diárias/minuto/kits na nova versão",
                            value=False,
                            key=f"h_upd_par_{est_sel['id']}_{est_sel['versao']}",
                        )
                        if a2.button("🧬 Duplicar como Nova Versão (v+1)", key=f"h_newv_{est_sel['id']}_{est_sel['versao']}"):
                            nova_v = pc.duplicar_como_nova_versao(
                                est_sel,
                                historico,
                                atualizar_parametros=atualizar_cad,
                                parametros_atuais=st.session_state["parametros"],
                                kits_atuais=st.session_state["kits"],
                            )
                            nova_v, hist_upd = pc.salvar_no_historico(nova_v, historico)
                            persistir_historico(hist_upd)
                            persistir_estudo_ativo(nova_v)
                            ir_para(PAG_SIMULACAO)

                        novo_nome = a3.text_input(
                            "Nome do novo procedimento",
                            value=f"{cad_sel.get('procedimento', 'Procedimento')} (Cópia)",
                            key=f"h_dup_nome_{est_sel['id']}_{est_sel['versao']}",
                        )
                        if a3.button("📄 Duplicar p/ Novo Procedimento", key=f"h_dup_{est_sel['id']}_{est_sel['versao']}"):
                            novo_p = pc.duplicar_como_novo_procedimento(est_sel, historico, novo_nome=novo_nome)
                            novo_p, hist_upd = pc.salvar_no_historico(novo_p, historico)
                            persistir_historico(hist_upd)
                            persistir_estudo_ativo(novo_p)
                            ir_para(PAG_SIMULACAO)

                        with st.expander("Zona de exclusão"):
                            conf = st.checkbox(
                                f"Confirmo a exclusão permanente de {est_sel['id']} v{est_sel['versao']}",
                                key=f"h_conf_del_{est_sel['id']}_{est_sel['versao']}",
                            )
                            if st.button("🗑️ Excluir esta versão", disabled=not conf, key=f"h_del_{est_sel['id']}_{est_sel['versao']}"):
                                hist_upd = pc.excluir_estudo(historico, est_sel["id"], int(est_sel["versao"]))
                                persistir_historico(hist_upd)
                                ativo = st.session_state["estudo_ativo"]
                                if ativo and ativo.get("id") == est_sel["id"] and int(ativo.get("versao", 1)) == int(est_sel["versao"]):
                                    persistir_estudo_ativo(None)
                                st.success("Registro excluído.")
                                st.rerun()

    with t_bkp:
        st.markdown("### Backup Completo em JSON")
        st.info(
            "Quando o aplicativo roda em nuvem (como no Streamlit Community Cloud), arquivos salvos localmente "
            "podem ser apagados após reinicializações. Baixe o backup JSON periodicamente para guardar todos os "
            "**Kits Padrão**, **Diárias & Salas**, **Estudo Ativo** e **Histórico de Precificações**."
        )

        json_bytes = pc.exportar_backup_json(
            parametros=st.session_state["parametros"],
            kits=st.session_state["kits"],
            historico=st.session_state["historico"],
            estudo_ativo=st.session_state["estudo_ativo"],
        )
        nome_bkp = f"backup_precificacao_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
        st.download_button(
            label="⬇️ Baixar Backup Completo (.json)",
            data=json_bytes,
            file_name=nome_bkp,
            mime="application/json",
            type="primary",
        )

        st.markdown("---")
        st.markdown("### Restaurar Backup JSON")
        up_json = st.file_uploader("Selecione um arquivo de backup (.json)", type=["json"], key="up_backup_json")
        if up_json is not None:
            modo = st.radio(
                "Modo de restauração:",
                options=["mesclar", "substituir"],
                format_func=lambda m: (
                    "Mesclar (adiciona novos registros e preserva o que já existe)"
                    if m == "mesclar"
                    else "Substituir tudo (apaga a base atual e carrega o backup)"
                ),
            )
            if st.button("↩️ Restaurar Backup Agora", type="primary"):
                try:
                    p_out, k_out, h_out, a_out, stats = pc.importar_backup_json(
                        conteudo=up_json.getvalue(),
                        modo=modo,
                        parametros_atuais=st.session_state["parametros"],
                        kits_atuais=st.session_state["kits"],
                        historico_atual=st.session_state["historico"],
                        estudo_ativo_atual=st.session_state["estudo_ativo"],
                    )
                    persistir_parametros(p_out)
                    persistir_kits(k_out)
                    persistir_historico(h_out)
                    persistir_estudo_ativo(a_out)
                    st.success(
                        f"✅ Backup restaurado ({modo})! "
                        f"Diárias: {stats['diarias']} | Salas: {stats['salas']} | "
                        f"Kits: {stats['kits']} | Histórico total: {stats['historico_total']} "
                        f"({stats['historico_novos']} novos)."
                    )
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))


# ======================================================================
# PÁGINA 5 — Kits Padrão (Biblioteca Reutilizável)
# ======================================================================
def pagina_kits():
    st.title("🧰 Kits Padrão")
    st.caption(
        "Cadastre kits reutilizáveis (ex.: uso coletivo básico, kit por sala ou especialidade) para puxar em "
        "**1. Iniciar Precificação**. Alterações aqui não modificam estudos já salvos."
    )

    kits = st.session_state["kits"]
    params = st.session_state["parametros"]
    escopos = pc.escopos_disponiveis(params)

    with st.expander("➕ Criar novo kit", expanded=kits["meta"].empty):
        cn1, cn2, cn3 = st.columns([2, 1.5, 1])
        novo_nome = cn1.text_input("Nome do novo kit", placeholder="Ex.: Kit Anestesia Básica")
        novo_escopo = cn2.selectbox("Escopo", options=escopos, key="novo_kit_escopo")
        novo_auto = cn3.checkbox("Incluir automaticamente", value=False, key="novo_kit_auto")
        novo_obs = st.text_input("Observação", key="novo_kit_obs")
        if st.button("Criar Kit", type="primary"):
            nm = novo_nome.strip()
            if not nm:
                st.error("Informe um nome para o kit.")
            elif nm in set(kits["meta"]["kit"].tolist()):
                st.warning("Já existe um kit com esse nome.")
            else:
                nova_linha = pd.DataFrame([{"kit": nm, "escopo": novo_escopo, "auto_incluir": novo_auto, "obs": novo_obs}])
                kits["meta"] = pd.concat([kits["meta"], nova_linha], ignore_index=True)
                persistir_kits(kits)
                st.success(f"✅ Kit '{nm}' criado!")
                st.rerun()

    meta_df = kits["meta"]
    if meta_df.empty:
        return st.info("Nenhum kit cadastrado ainda.")

    resumo_rows = []
    for _, r in meta_df.iterrows():
        nk = str(r["kit"])
        resumo_rows.append({
            "Kit": nk,
            "Escopo": r["escopo"],
            "Automático": "Sim" if bool(r["auto_incluir"]) else "Não",
            "Itens": int((kits["itens"]["kit"] == nk).sum()),
            "Custo Unitário do Kit": pc.total_kit_global(kits, nk),
        })
    tabela(pd.DataFrame(resumo_rows), {"Custo Unitário do Kit": pc.brl})

    st.markdown("---")
    kit_sel = st.selectbox("Selecione o kit para editar", options=meta_df["kit"].tolist())
    rm = meta_df[meta_df["kit"] == kit_sel].iloc[0]

    with st.container(border=True):
        st.markdown(f"### Editando: {kit_sel}")
        cm1, cm2, cm3 = st.columns([1.8, 1.2, 2.0])
        escopos_ed = escopos if rm["escopo"] in escopos else escopos + [str(rm["escopo"])]
        ed_escopo = cm1.selectbox("Escopo", options=escopos_ed, index=escopos_ed.index(str(rm["escopo"])), key=f"kit_esc_{kit_sel}")
        ed_auto = cm2.checkbox("Incluir automaticamente em novas precificações", value=bool(rm["auto_incluir"]), key=f"kit_auto_{kit_sel}")
        ed_obs = cm3.text_input("Observação", value=str(rm["obs"]), key=f"kit_obs_{kit_sel}")

        sub_it = kits["itens"][kits["itens"]["kit"] == kit_sel][["codigo", "descricao", "qtde", "valor_unit"]].copy()
        sub_it["codigo"] = sub_it["codigo"].fillna("").astype(str)
        sub_it["descricao"] = sub_it["descricao"].fillna("").astype(str)
        sub_it["qtde"] = pd.to_numeric(sub_it["qtde"], errors="coerce").fillna(0.0).astype("float64")
        sub_it["valor_unit"] = pd.to_numeric(sub_it["valor_unit"], errors="coerce").fillna(0.0).astype("float64")

        it_ed = mostrar(
            st.data_editor,
            sub_it,
            num_rows="dynamic",
            hide_index=True,
            key=f"kit_it_ed_{kit_sel}",
            column_config={
                "codigo": "Código (opcional)",
                "descricao": st.column_config.TextColumn("Descrição do Item", width="large"),
                "qtde": st.column_config.NumberColumn("Qtde / Kit", min_value=0.0, format="%.2f", default=1.0),
                "valor_unit": st.column_config.NumberColumn("Valor Unit. (R$)", min_value=0.0, format="R$ %.2f", default=0.0),
            },
        )
        tot_ed = float((pd.to_numeric(it_ed["qtde"], errors="coerce").fillna(0) * pd.to_numeric(it_ed["valor_unit"], errors="coerce").fillna(0)).sum())
        st.caption(f"Total calculado do kit: **{pc.brl(tot_ed)}**")

        cb1, cb2 = st.columns([2, 1])
        if cb1.button("💾 Salvar Alterações do Kit", type="primary", key=f"btn_save_kit_{kit_sel}"):
            meta_df.loc[meta_df["kit"] == kit_sel, ["escopo", "auto_incluir", "obs"]] = [ed_escopo, bool(ed_auto), ed_obs]
            outros_itens = kits["itens"][kits["itens"]["kit"] != kit_sel].copy()
            novos = it_ed.copy()
            novos["descricao"] = novos["descricao"].fillna("").astype(str).str.strip()
            novos = novos[novos["descricao"] != ""]
            novos["kit"] = kit_sel
            novos["codigo"] = novos["codigo"].fillna("").astype(str)
            novos["qtde"] = pd.to_numeric(novos["qtde"], errors="coerce").fillna(0.0).astype("float64")
            novos["valor_unit"] = pd.to_numeric(novos["valor_unit"], errors="coerce").fillna(0.0).astype("float64")
            kits["meta"] = meta_df
            kits["itens"] = pd.concat([outros_itens, novos[pc.COLUNAS_KITS_ITENS]], ignore_index=True)
            persistir_kits(kits)
            st.success(f"✅ Kit '{kit_sel}' atualizado!")
            st.rerun()

        if cb2.button("🗑️ Excluir Kit", key=f"btn_del_kit_{kit_sel}"):
            kits["meta"] = meta_df[meta_df["kit"] != kit_sel].reset_index(drop=True)
            kits["itens"] = kits["itens"][kits["itens"]["kit"] != kit_sel].reset_index(drop=True)
            persistir_kits(kits)
            st.success(f"Kit '{kit_sel}' removido.")
            st.rerun()


# ======================================================================
# PÁGINA 6 — Diárias & Salas
# ======================================================================
def pagina_parametros():
    st.title("⚙️ Diárias & Salas")
    st.caption(
        "Tabela central de diárias e valor do minuto cirúrgico por sala. "
        "Alterações valem apenas para **novas precificações** (estudos já criados preservam o snapshot da data)."
    )

    params = st.session_state["parametros"]
    c1, c2 = st.columns(2, gap="medium")

    with c1:
        with st.container(border=True):
            st.markdown("### Tabela de Diárias")
            d_df = params["diarias"].copy()
            d_df["tipo"] = d_df["tipo"].fillna("").astype(str)
            d_df["valor_diaria"] = pd.to_numeric(d_df["valor_diaria"], errors="coerce").fillna(0.0).astype("float64")
            d_df["obs"] = d_df["obs"].fillna("").astype(str)

            ed_diarias = mostrar(
                st.data_editor,
                d_df,
                num_rows="dynamic",
                hide_index=True,
                key="ed_diarias_global",
                column_config={
                    "tipo": "Tipo de Leito / Diária",
                    "valor_diaria": st.column_config.NumberColumn("Valor (R$)", min_value=0.0, format="R$ %.2f", default=0.0),
                    "obs": "Observação / Fonte",
                },
            )
            if st.button("💾 Salvar Diárias", type="primary", key="btn_save_diarias"):
                params["diarias"] = ed_diarias
                persistir_parametros(params)
                st.success("✅ Tabela de diárias atualizada!")
                st.rerun()

    with c2:
        with st.container(border=True):
            st.markdown("### Valor do Minuto Cirúrgico por Sala")
            s_df = params["salas"].copy()
            s_df["sala"] = s_df["sala"].fillna("").astype(str)
            s_df["valor_minuto"] = pd.to_numeric(s_df["valor_minuto"], errors="coerce").fillna(0.0).astype("float64")
            s_df["obs"] = s_df["obs"].fillna("").astype(str)

            ed_salas = mostrar(
                st.data_editor,
                s_df,
                num_rows="dynamic",
                hide_index=True,
                key="ed_salas_global",
                column_config={
                    "sala": "Sala / Setor",
                    "valor_minuto": st.column_config.NumberColumn("R$ / Minuto", min_value=0.0, format="R$ %.2f", default=0.0),
                    "obs": "Observação / Fonte",
                },
            )
            if st.button("💾 Salvar Minuto Cirúrgico", type="primary", key="btn_save_salas"):
                params["salas"] = ed_salas
                persistir_parametros(params)
                st.success("✅ Valores de minuto cirúrgico atualizados!")
                st.rerun()


# ======================================================================
# Barra Lateral (100% neutra)
# ======================================================================
logo = Path(__file__).parent / "logo.png"
if logo.exists():
    mostrar(st.sidebar.image, str(logo))

st.sidebar.title("Precificação Cirúrgica")
menu = st.sidebar.radio("Fluxo e Cadastros", options=MENU_OPCOES, key="menu_nav")

st.sidebar.markdown("---")
ativo_sb = st.session_state["estudo_ativo"]
if ativo_sb:
    st.sidebar.caption(
        f"**Estudo aberto:** {ativo_sb['id']} v{ativo_sb['versao']}\n\n"
        f"{ativo_sb['cadastro'].get('procedimento', '')}\n\n"
        f"Status: *{ativo_sb['status']}*"
    )
else:
    st.sidebar.caption("Nenhum estudo aberto no momento.")

n_hist = len(st.session_state["historico"])
st.sidebar.caption(f"Histórico salvo: **{n_hist}** {'registro' if n_hist == 1 else 'registros'}")
st.sidebar.caption("💡 Use **Backup JSON** na aba Histórico ao executar em nuvem.")

if menu == PAG_INICIAR:
    pagina_iniciar()
elif menu == PAG_REVISAO:
    pagina_revisao()
elif menu == PAG_SIMULACAO:
    pagina_simulacao()
elif menu == PAG_HISTORICO:
    pagina_historico()
elif menu == PAG_KITS:
    pagina_kits()
else:
    pagina_parametros()
