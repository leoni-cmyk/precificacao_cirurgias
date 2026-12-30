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
                    "custo_bi_medio", "custo_aprovado",
