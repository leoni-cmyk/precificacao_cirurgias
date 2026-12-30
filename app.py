"""
Sistema de Precificação de Pacotes Cirúrgicos — versão Streamlit.
"""
import copy
import inspect
import io
import os
import pickle
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config as cfg
import precificacao_core as pc

COR_1, COR_2, COR_3, COR_4 = "#2f6fed", "#f08c2e", "#16a37f", "#8b5cf6"
DATA_DIR = Path(__file__).parent / "dados"

PAG_INICIAR = f"{cfg.ICON_INICIAR} 1. Iniciar Precificação"
PAG_REVISAO = f"{cfg.ICON_REVISAO} 2. Revisão Assistencial"
PAG_SIMULACAO = f"{cfg.ICON_SIMULACAO} 3. Simulação & Fechamento"
PAG_HISTORICO = f"{cfg.ICON_HISTORICO} 4. Histórico de Precificações"
PAG_KITS = f"{cfg.ICON_KITS} 5. Kits Padrão"
PAG_PARAMETROS = f"{cfg.ICON_PARAMETROS} 6. Diárias & Salas"

MENU_OPCOES = [
    PAG_INICIAR,
    PAG_REVISAO,
    PAG_SIMULACAO,
    PAG_HISTORICO,
    PAG_KITS,
    PAG_PARAMETROS,
]


# [PONTO 1 — TOPO] Resolve o logo e configura a aba do navegador
def _resolver_logo_ui() -> str | None:
    caminho = Path(__file__).parent / getattr(cfg, "LOGO_PATH", "assets/logo.png")
    return str(caminho) if caminho.exists() else None


_logo_ui = _resolver_logo_ui()
st.set_page_config(
    page_title=cfg.NOME_INSTITUICAO,
    page_icon=_logo_ui or cfg.ICON_APP,
    layout="wide",
)

st.markdown(
    """<style>
    .block-container{padding-top:1.6rem;max-width:1600px}
    [data-testid="stMetricValue"]{font-size:1.3rem}
    [data-testid="stMetricLabel"] p{font-size:.8rem;opacity:.72}
    h3{font-size:1rem!important;margin-bottom:.25rem}
    </style>""",
    unsafe_allow_html=True,
)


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


@st.cache_data(show_spinner="Gerando PDF de fechamento…")
def _pdf_cacheado(estudo_id: str, versao: int, atualizado_em: str, payload_pickle: bytes) -> tuple[bytes, str]:
    est = pickle.loads(payload_pickle)
    return pc.gerar_pdf_fechamento(est)


def ir_para(pagina: str):
    st.session_state["pending_nav"] = pagina
    st.rerun()


def _arq(nome: str) -> Path:
    return DATA_DIR / f"{nome}.pkl"


def salvar_objeto(nome: str, obj):
    DATA_DIR.mkdir(exist_ok=True)
    destino = _arq(nome)
    tmp = destino.with_suffix(f".pkl.tmp.{os.getpid()}")
    with open(tmp, "wb") as f:
        pickle.dump(obj, f)
    os.replace(tmp, destino)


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
        st.session_state["parametros"] = pc.normalizar_parametros(carregar_objeto("parametros", None))
    if "kits" not in st.session_state:
        st.session_state["kits"] = pc.normalizar_kits(carregar_objeto("kits_padrao", None))
    if "historico" not in st.session_state:
        hist = carregar_objeto("historico", [])
        st.session_state["historico"] = hist if isinstance(hist, list) else []
    if "estudo_ativo" not in st.session_state:
        st.session_state["estudo_ativo"] = carregar_objeto("estudo_ativo", None)
    st.session_state.setdefault("form_reset_id", 0)
    st.session_state.setdefault("kits_reload_seq", 0)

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


def iniciar_nova_precificacao():
    persistir_estudo_ativo(None)
    st.session_state["form_reset_id"] = st.session_state.get("form_reset_id", 0) + 1


iniciar_estado()


def grafico_composicao(componentes: dict):
    itens = [(k, v) for k, v in componentes.items() if v > 0]
    if not itens:
        return None
    itens.sort(key=lambda x: x[1], reverse=True)
    fig = go.Figure(go.Bar(
        x=[x[1] for x in itens],
        y=[x[0] for x in itens],
        orientation="h",
        marker_color=cfg.COR_PRIMARIA,
        hovertemplate="<b>%{y}</b>: R$ %{x:,.2f}<extra></extra>",
    ))
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(height=max(210, len(itens) * 38 + 45), margin=dict(l=0, r=15, t=10, b=10), separators=",.")
    return fig


def cabecalho_estudo_ativo(estudo: dict):
    cad = estudo.get("cadastro", {})
    finalizado = estudo.get("status") == pc.STATUS_FINALIZADO
    st.caption(
        f"Estudo ativo: **{estudo['id']} · v{estudo['versao']}** | "
        f"**{cad.get('procedimento', 'Sem nome')}** | Sala: {cad.get('sala', '—')} | "
        f"Status: **{estudo['status']}**"
    )
    if finalizado:
        st.warning(
            f"Esta versão (**{estudo['id']} v{estudo['versao']}**) está **Finalizada e congelada** (modo leitura). "
            "Para alterar valores, crie uma nova versão no **Histórico** ou inicie uma **Nova Precificação**."
        )


def _seletor_upload_bi(key_prefix: str, obrigatorio: bool = False):
    arq = st.file_uploader(
        "Planilha de consumo do BI (.xlsx)" + ("" if obrigatorio else " — opcional para estudo manual"),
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
    with st.expander("Mapeamento de colunas", expanded=bool(faltando)):
        c1, c2 = st.columns(2)
        for idx, (ch, rot, obr, _) in enumerate(pc.CAMPOS_BI):
            alvo = c1 if idx % 2 == 0 else c2
            padrao = opcoes.index(str(auto[ch])) if auto[ch] is not None else 0
            with alvo:
                esc = st.selectbox(rot + (" *" if obr else ""), opcoes, index=padrao, key=f"{key_prefix}_map_{ch}_{arq.name}_{aba_sel}")
                mapa[ch] = None if esc == opcoes[0] else esc
    if any(obr and not mapa[ch] for ch, _, obr, _ in pc.CAMPOS_BI):
        st.error("Faltam colunas obrigatórias.")
        return None, None, None
    df_limpo, meta = pc.normalizar_bi(raw, mapa)
    st.success(f"Prévia validada: **{meta['linhas_validas']}** linhas úteis.")
    return df_limpo, arq.name, meta


def pagina_iniciar():
    st.title(f"{cfg.ICON_INICIAR} Iniciar Precificação")
    st.caption("Cadastre o procedimento, importe opcionalmente a base do BI e selecione os Kits Padrão.")

    ativo = st.session_state["estudo_ativo"]
    if ativo is not None:
        finalizado = ativo.get("status") == pc.STATUS_FINALIZADO
        with st.container(border=True):
            if finalizado:
                c_info, c_btn1, c_btn2, c_btn3 = st.columns([3.8, 1.5, 1.6, 1.6], vertical_alignment="center")
                c_info.success(f"Último estudo finalizado: **{ativo['id']} v{ativo['versao']} — {ativo['cadastro'].get('procedimento', '')}**")
                if c_btn1.button("Ver Simulação / PDF", icon=cfg.ICON_SIMULACAO, key="btn_fin_sim"):
                    ir_para(PAG_SIMULACAO)
                if c_btn2.button("Nova Versão (v+1)", key="btn_fin_nv"):
                    novo_v = pc.duplicar_como_nova_versao(ativo, st.session_state["historico"], atualizar_parametros=False)
                    novo_v, hist = pc.salvar_no_historico(novo_v, st.session_state["historico"])
                    persistir_historico(hist)
                    persistir_estudo_ativo(novo_v)
                    ir_para(PAG_REVISAO)
                if c_btn3.button("Nova Precificação", type="primary", icon=cfg.ICON_NOVO, key="btn_fin_nova"):
                    iniciar_nova_precificacao()
                    st.rerun()
            else:
                c_info, c_btn1, c_btn2, c_btn3 = st.columns([3.6, 1.5, 1.5, 1.6], vertical_alignment="center")
                c_info.markdown(f"Estudo em aberto: **{ativo['id']} v{ativo['versao']} — {ativo['cadastro'].get('procedimento', '')}** ({ativo['status']})")
                if c_btn1.button("Continuar Revisão", key="btn_cont_rev"):
                    ir_para(PAG_REVISAO)
                if c_btn2.button("Ir p/ Simulação", key="btn_cont_sim"):
                    ir_para(PAG_SIMULACAO)
                if c_btn3.button("Nova Precificação", icon=cfg.ICON_NOVO, key="btn_ab_nova"):
                    iniciar_nova_precificacao()
                    st.rerun()

    rid = st.session_state["form_reset_id"]
    params = st.session_state["parametros"]
    kits = st.session_state["kits"]
    salas_opcoes = params["salas"]["sala"].tolist() if not params["salas"].empty else ["Centro Cirúrgico Geral"]

    with st.container(border=True):
        st.markdown("### 1. Cadastro do Procedimento")
        c1, c2, c3 = st.columns([2.5, 1.2, 1.5])
        procedimento = c1.text_input("Nome do Procedimento *", placeholder="Ex.: Cateterismo Diagnóstico...", key=f"ini_proc_{rid}")
        codigo_ref = c2.text_input("Código TUSS / SIGTAP", placeholder="Opcional", key=f"ini_tuss_{rid}")
        especialidade = c3.text_input("Especialidade", placeholder="Ex.: Cardiologia...", key=f"ini_esp_{rid}")

        c4, c5, c6, c7 = st.columns([1.8, 1.2, 1.3, 1.2])
        sala_sel = c4.selectbox("Sala / Setor Cirúrgico *", options=salas_opcoes, key=f"ini_sala_{rid}")
        porte_anest = c5.selectbox("Porte Anestésico", options=pc.PORTES_ANESTESICOS, index=0, key=f"ini_porte_{rid}")
        modalidade = c6.selectbox("Modalidade", options=pc.MODALIDADES, index=0, key=f"ini_mod_{rid}")
        data_ref = c7.date_input("Data de Referência", value=date.today(), format="DD/MM/YYYY", key=f"ini_data_{rid}")

        c8, c9 = st.columns(2)
        convenio_ref = c8.text_input("Convênio / Tabela de Referência (opcional)", key=f"ini_conv_{rid}")
        responsavel = c9.text_input("Responsável pelo Estudo (opcional)", key=f"ini_resp_{rid}")
        observacoes = st.text_area("Observações iniciais / premissas", height=70, key=f"ini_obs_{rid}")

    with st.container(border=True):
        st.markdown("### 2. Importar Base de Consumo do BI (Mat/Med)")
        df_bi_limpo, arq_nome, meta_bi = _seletor_upload_bi(f"iniciar_{rid}")

    with st.container(border=True):
        st.markdown("### 3. Puxar Kits Padrão")
        kits_meta = kits["meta"]
        kits_escolhidos, mults = [], {}
        if kits_meta.empty:
            st.info("Nenhum kit cadastrado ainda.")
        else:
            for _, rk in kits_meta.iterrows():
                nome_k = str(rk["kit"])
                auto_k = bool(rk["auto_incluir"]) and str(rk["escopo"]) in (pc.ESCOPO_TODOS, sala_sel)
                ck_col, info_col, mult_col = st.columns([0.5, 3.5, 1.2])
                incluir = ck_col.checkbox("Incluir", value=auto_k, key=f"ini_kit_{rid}_{nome_k}_{sala_sel}", label_visibility="collapsed")
                info_col.markdown(f"**{nome_k}** ({pc.brl(pc.total_kit_global(kits, nome_k))}/kit)")
                if incluir:
                    mults[nome_k] = mult_col.number_input("Qtde kits", min_value=0.0, value=1.0, step=0.5, key=f"ini_km_{rid}_{nome_k}_{sala_sel}", label_visibility="collapsed")
                    kits_escolhidos.append(nome_k)

    if st.button("Criar Estudo e Avançar", type="primary", icon=cfg.ICON_NOVO):
        if not procedimento.strip():
            st.error("Informe o **Nome do Procedimento** antes de iniciar.")
        else:
            novo = pc.criar_estudo(
                cadastro={
                    "procedimento": procedimento, "codigo_tuss_sigtap": codigo_ref,
                    "especialidade": especialidade, "sala": sala_sel, "porte_anestesico": porte_anest,
                    "modalidade": modalidade, "convenio_ref": convenio_ref, "responsavel": responsavel,
                    "data_referencia": data_ref.isoformat(), "observacoes": observacoes,
                },
                parametros=params, kits=kits, nomes_kits=kits_escolhidos, multiplicadores=mults,
                df_bi_limpo=df_bi_limpo, arquivo_bi_nome=arq_nome, meta_importacao=meta_bi,
                historico=st.session_state["historico"],
            )
            novo, hist = pc.salvar_no_historico(novo, st.session_state["historico"])
            persistir_historico(hist)
            persistir_estudo_ativo(novo)
            ir_para(PAG_REVISAO if df_bi_limpo is not None and not df_bi_limpo.empty else PAG_SIMULACAO)


def pagina_revisao():
    st.title(f"{cfg.ICON_REVISAO} Revisão Assistencial")
    estudo = st.session_state["estudo_ativo"]
    if estudo is None:
        st.info("Nenhum estudo ativo. Inicie uma nova precificação ou abra um registro no Histórico.")
        return
    cabecalho_estudo_ativo(estudo)
    bloqueado = estudo["status"] == pc.STATUS_FINALIZADO
    est_key = f"{estudo['id']}_v{estudo['versao']}"

    t_bi, t_extras, t_kits = st.tabs(["Itens do BI (Média vs. Ajuste)", "Itens Extras / OPME", "Kits deste Estudo"])

    with t_bi:
        df_bi = estudo.get("df_bi_limpo", pc.tabela_bi_vazia())
        if df_bi.empty:
            st.info("Estudo sem planilha do BI. Você pode anexar uma planilha agora ou lançar itens em **Itens Extras / OPME**.")
            if not bloqueado:
                df_novo_bi, arq_novo, meta_novo = _seletor_upload_bi(f"anexo_bi_{est_key}", obrigatorio=True)
                if df_novo_bi is not None and not df_novo_bi.empty:
                    if st.button("Anexar BI ao Estudo", type="primary", key=f"btn_anexar_bi_{est_key}"):
                        estudo["df_bi_limpo"] = df_novo_bi
                        estudo["arquivo_bi_nome"] = arq_novo
                        estudo["meta_importacao"] = meta_novo
                        estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"], novo_status=pc.STATUS_REVISAO)
                        persistir_historico(hist)
                        persistir_estudo_ativo(estudo)
                        st.success("Base do BI anexada!")
                        st.rerun()
        else:
            diag = pc.diagnostico_bi(df_bi)
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Atendimentos", diag["n_atendimentos"])
            m2.metric("Produtos", diag["n_produtos"])
            m3.metric("Linhas QT <= 0", diag["n_qt_zero"])
            m4.metric("Divergências VL", f"{diag['n_divergencias']} ({diag['pct_divergencias']:.1f}%)")

            with st.expander("Diagnóstico da Base BI"):
                st.write(f"Arquivo: **{estudo.get('arquivo_bi_nome') or '—'}** | Total BI: **{pc.brl(diag['vl_total_bi'])}** | Conflitos CD/Desc: **{diag['conflitos_cd_desc']}**")
                if diag["produtos_vu_anomalo"]:
                    tabela(pd.DataFrame(diag["produtos_vu_anomalo"]), {"vu_min": pc.brl, "vu_max": pc.brl})

            atend_disp = sorted(df_bi["atendimento"].astype(str).unique())
            exc_atual = [str(x) for x in estudo.get("atendimentos_excluidos", []) if str(x) in atend_disp]
            ign_qt_zero = bool(estudo.get("ignorar_qt_zero_preco", True))

            if not bloqueado:
                c_exc, c_ign, c_btn = st.columns([2.4, 1.3, 1.0])
                exc_sel = c_exc.multiselect("Excluir atendimentos fora do padrão", options=atend_disp, default=exc_atual, key=f"exc_at_{est_key}")
                ign_sel = c_ign.checkbox("Ignorar QT <= 0 no preço", value=ign_qt_zero, key=f"ign_qt_{est_key}")
                if c_btn.button("Aplicar Filtros BI", key=f"btn_filt_bi_{est_key}"):
                    estudo["atendimentos_excluidos"] = exc_sel
                    estudo["ignorar_qt_zero_preco"] = ign_sel
                    estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                    persistir_historico(hist)
                    persistir_estudo_ativo(estudo)
                    st.rerun()
            else:
                if exc_atual:
                    st.caption(f"Atendimentos excluídos: {', '.join(exc_atual)}")

            df_est = pc.calcular_estatisticas_bi(df_bi, estudo.get("atendimentos_excluidos", []), bool(estudo.get("ignorar_qt_zero_preco", True)))
            df_vis = pc.aplicar_ajustes_assistenciais(df_est, estudo.get("df_ajustes", pc.tabela_ajustes_vazia()))

            f_col1, f_col2 = st.columns([2.2, 1.2])
            busca = f_col1.text_input("Buscar produto ou código", key=f"busca_bi_{est_key}")
            cat_filtro = f_col2.selectbox("Filtrar categoria", ["Todas"] + pc.CATEGORIAS_ITEM, key=f"cat_bi_{est_key}")

            mask = pd.Series(True, index=df_vis.index)
            if busca.strip():
                b = busca.strip().lower()
                mask &= df_vis["produto"].str.lower().str.contains(b, na=False) | df_vis["cd_produto"].str.lower().str.contains(b, na=False)
            if cat_filtro != "Todas":
                mask &= df_vis["categoria"] == cat_filtro
            df_filt = df_vis[mask].copy()

            cols_ed = ["cd_produto", "produto", "estoque", "categoria", "media_bi", "qtde_aprovada", "vl_unit_ponderado", "vl_unit_override", "custo_aprovado", "justificativa"]
            if bloqueado:
                tabela(df_filt[cols_ed], {"vl_unit_ponderado": pc.brl, "vl_unit_override": pc.brl, "custo_aprovado": pc.brl})
            else:
                editado = mostrar(
                    st.data_editor,
                    df_filt[cols_ed],
                    hide_index=True,
                    key=f"ed_bi_{est_key}_{cat_filtro}",
                    disabled=["cd_produto", "produto", "estoque", "media_bi", "vl_unit_ponderado", "custo_aprovado"],
                    column_config={
                        "categoria": st.column_config.SelectboxColumn("Categoria", options=pc.CATEGORIAS_ITEM, required=True),
                        "qtde_aprovada": st.column_config.NumberColumn("Qtde Aprovada", min_value=0.0, format="%.2f"),
                        "vl_unit_override": st.column_config.NumberColumn("VL Unit. Override", min_value=0.0, format="R$ %.2f"),
                    },
                )
                if st.button("Salvar Revisão Assistencial", type="primary", key=f"sv_bi_{est_key}"):
                    estudo["df_ajustes"] = pc.mesclar_ajustes_editados(df_filt, editado, estudo.get("df_ajustes", pc.tabela_ajustes_vazia()))
                    estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"], novo_status=pc.STATUS_REVISAO)
                    persistir_historico(hist)
                    persistir_estudo_ativo(estudo)
                    st.success("Revisão salva!")
                    st.rerun()

    with t_extras:
        st.caption("Itens extras e OPME adicionados nesta revisão. Use **No pacote?** para indicar se compõem o pacote fechado.")
        df_ext = estudo.get("df_extras", pc.tabela_extras_vazia()).copy()
        if "incluir_no_pacote" not in df_ext.columns:
            df_ext["incluir_no_pacote"] = True
        cols_ext = pc.COLUNAS_EXTRAS + ["incluir_no_pacote"]
        for c in ("categoria", "codigo", "descricao", "obs"):
            df_ext[c] = df_ext[c].fillna("").astype(str) if c in df_ext.columns else ""
        df_ext["qtde"] = pd.to_numeric(df_ext.get("qtde", 0.0), errors="coerce").fillna(0.0)
        df_ext["valor_unit"] = pd.to_numeric(df_ext.get("valor_unit", 0.0), errors="coerce").fillna(0.0)
        df_ext["incluir_no_pacote"] = df_ext["incluir_no_pacote"].fillna(True).astype(bool)

        if bloqueado:
            tabela(df_ext[cols_ext], {"valor_unit": pc.brl})
        else:
            ext_ed = mostrar(
                st.data_editor, df_ext[cols_ext], num_rows="dynamic", hide_index=True, key=f"ed_ext_{est_key}",
                column_config={
                    "categoria": st.column_config.SelectboxColumn("Categoria", options=pc.CATEGORIAS_EXTRAS, default="OPME"),
                    "qtde": st.column_config.NumberColumn("Qtde", min_value=0.0, format="%.2f", default=1.0),
                    "valor_unit": st.column_config.NumberColumn("Valor Unit. (R$)", min_value=0.0, format="R$ %.2f", default=0.0),
                    "incluir_no_pacote": st.column_config.CheckboxColumn("No pacote?", default=True),
                },
            )
            if st.button("Salvar Itens Extras / OPME", type="primary", key=f"sv_ext_{est_key}"):
                limpo = ext_ed.copy()
                limpo["descricao"] = limpo["descricao"].fillna("").astype(str).str.strip()
                limpo = limpo[limpo["descricao"] != ""].reset_index(drop=True)
                if "incluir_no_pacote" not in limpo.columns:
                    limpo["incluir_no_pacote"] = True
                limpo["incluir_no_pacote"] = limpo["incluir_no_pacote"].fillna(True).astype(bool)
                estudo["df_extras"] = limpo
                estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(estudo)
                st.success("Itens extras / OPME salvos!")
                st.rerun()

    with t_kits:
        kits_vinc = copy.deepcopy(estudo.get("kits_vinculados", []))
        kits_glob = st.session_state["kits"]
        rseq = st.session_state["kits_reload_seq"]

        if bloqueado:
            df_snap = pc.dataframe_itens_kits_estudo(kits_vinc)
            if df_snap.empty:
                st.info("Nenhum kit vinculado a este estudo.")
            else:
                tabela(df_snap, {"valor_unit": pc.brl, "subtotal": pc.brl})
        else:
            nomes_disp = kits_glob["meta"]["kit"].tolist()
            c_add, c_rec = st.columns([3, 1.4])
            kit_add = c_add.selectbox("Adicionar kit do cadastro global", [""] + nomes_disp, key=f"kit_add_{est_key}_{rseq}")
            if c_add.button("Vincular Kit", key=f"btn_kit_add_{est_key}_{rseq}") and kit_add:
                existentes = {k["kit"] for k in kits_vinc}
                if kit_add not in existentes:
                    kits_vinc.extend(pc.clonar_kits_para_estudo(kits_glob, [kit_add]))
                    estudo["kits_vinculados"] = kits_vinc
                    estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                    persistir_historico(hist)
                    persistir_estudo_ativo(estudo)
                    st.rerun()

            confirm_reload = c_rec.checkbox("Confirmar recarga", key=f"conf_rec_{est_key}_{rseq}")
            if c_rec.button("Recarregar Kits Globais", key=f"btn_rec_{est_key}_{rseq}"):
                if not confirm_reload:
                    st.warning("Marque **Confirmar recarga** para sobrescrever os itens/multiplicadores deste estudo com o cadastro global.")
                else:
                    nomes_atuais = [k["kit"] for k in kits_vinc]
                    mults_atuais = {k["kit"]: float(k.get("multiplicador", 1.0)) for k in kits_vinc}
                    estudo["kits_vinculados"] = pc.clonar_kits_para_estudo(kits_glob, nomes_atuais, mults_atuais)
                    st.session_state["kits_reload_seq"] += 1
                    estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                    persistir_historico(hist)
                    persistir_estudo_ativo(estudo)
                    st.success("Kits recarregados do cadastro global (ajustes locais anteriores substituídos).")
                    st.rerun()

            if not kits_vinc:
                st.info("Nenhum kit vinculado a este estudo.")
            else:
                novos_kits = []
                for idx_k, k in enumerate(kits_vinc):
                    nome_k = str(k.get("kit", ""))
                    with st.container(border=True):
                        h1, h2, h3 = st.columns([3.0, 1.2, 1.0])
                        h1.markdown(f"**{nome_k}** (escopo: {k.get('escopo', pc.ESCOPO_TODOS)})")
                        mult_k = h2.number_input("Multiplicador", min_value=0.0, step=0.5, value=float(k.get("multiplicador", 1.0)), key=f"km_{est_key}_{rseq}_{idx_k}_{nome_k}")
                        remover_k = h3.checkbox("Remover kit", key=f"krm_{est_key}_{rseq}_{idx_k}_{nome_k}")
                        if remover_k:
                            continue
                        df_it = pd.DataFrame(k.get("itens", []), columns=["codigo", "descricao", "qtde", "valor_unit"])
                        ed_it = mostrar(
                            st.data_editor, df_it, num_rows="dynamic", hide_index=True,
                            key=f"kit_ed_{est_key}_{rseq}_{idx_k}_{nome_k}",
                        )
                        itens_limpos = []
                        for _, r in ed_it.iterrows():
                            desc = str(r.get("descricao", "") or "").strip()
                            if desc:
                                itens_limpos.append({
                                    "codigo": str(r.get("codigo", "") or "").strip(),
                                    "descricao": desc,
                                    "qtde": _num_ou_zero(r.get("qtde")),
                                    "valor_unit": _num_ou_zero(r.get("valor_unit")),
                                })
                        novos_kits.append({
                            "kit": nome_k,
                            "escopo": str(k.get("escopo", pc.ESCOPO_TODOS)),
                            "multiplicador": float(mult_k),
                            "itens": itens_limpos,
                        })

                if st.button("Salvar Kits deste Estudo", type="primary", key=f"sv_kits_est_{est_key}_{rseq}"):
                    estudo["kits_vinculados"] = novos_kits
                    estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                    persistir_historico(hist)
                    persistir_estudo_ativo(estudo)
                    st.success("Kits do estudo salvos!")
                    st.rerun()


def _normalizar_lista_itens_ui(itens: list[dict] | None) -> pd.DataFrame:
    if not itens:
        return pd.DataFrame(columns=["descricao", "qtde", "valor_unit"])
    df = pd.DataFrame(itens)
    for c in ("descricao", "qtde", "valor_unit"):
        if c not in df.columns:
            df[c] = "" if c == "descricao" else 0.0
    df["descricao"] = df["descricao"].fillna("").astype(str)
    df["qtde"] = pd.to_numeric(df["qtde"], errors="coerce").fillna(0.0)
    df["valor_unit"] = pd.to_numeric(df["valor_unit"], errors="coerce").fillna(0.0)
    return df[["descricao", "qtde", "valor_unit"]]


def _df_para_lista_itens(df: pd.DataFrame) -> list[dict]:
    out = []
    for _, r in df.iterrows():
        desc = str(r.get("descricao", "") or "").strip()
        if desc:
            out.append({
                "descricao": desc,
                "qtde": _num_ou_zero(r.get("qtde")),
                "valor_unit": _num_ou_zero(r.get("valor_unit")),
            })
    return out


def pagina_simulacao():
    st.title(f"{cfg.ICON_SIMULACAO} Simulação & Fechamento")
    estudo = st.session_state["estudo_ativo"]
    if estudo is None:
        st.info("Nenhum estudo ativo.")
        return
    cabecalho_estudo_ativo(estudo)
    bloqueado = estudo["status"] == pc.STATUS_FINALIZADO
    est_key = f"{estudo['id']}_v{estudo['versao']}"
    sim = estudo["simulacao"]

    esq, dir_ = st.columns([1.15, 1.05], gap="medium")
    with esq:
        st.markdown("### Tempo de Sala & Diárias")
        c_t, c_v = st.columns(2)
        tempo_min = c_t.number_input("Tempo cirúrgico (min)", min_value=0.0, value=float(sim.get("tempo_min", 0.0)), disabled=bloqueado, key=f"s_t_{est_key}")
        vl_min = c_v.number_input("R$ / minuto", min_value=0.0, value=float(sim.get("valor_minuto_aplicado", 0.0)), disabled=bloqueado, key=f"s_v_{est_key}")

        diarias_snap = copy.deepcopy(sim.get("diarias_selecionadas", []))
        diarias_edit = []
        if diarias_snap:
            for idx_d, d in enumerate(diarias_snap):
                tipo_d = str(d.get("tipo", ""))
                d1, d2, d3 = st.columns([2.0, 1.1, 1.3])
                d1.markdown(f"**{tipo_d}**")
                qt_d = d2.number_input("Qtde", min_value=0.0, step=0.5, value=float(d.get("qtde", 0.0)), disabled=bloqueado, key=f"sd_q_{est_key}_{idx_d}_{tipo_d}")
                vl_d = d3.number_input("R$ / diária", min_value=0.0, step=10.0, value=float(d.get("valor_diaria", 0.0)), disabled=bloqueado, key=f"sd_v_{est_key}_{idx_d}_{tipo_d}")
                diarias_edit.append({"tipo": tipo_d, "qtde": float(qt_d), "valor_diaria": float(vl_d)})
        else:
            st.caption("Sem diárias cadastradas no snapshot deste estudo.")

        st.markdown("### Taxas & Equipamentos")
        df_taxas_in = _normalizar_lista_itens_ui(sim.get("taxas_itens"))
        if bloqueado:
            tabela(df_taxas_in, {"valor_unit": pc.brl})
            taxas_edit = sim.get("taxas_itens", [])
        else:
            df_taxas_ed = mostrar(st.data_editor, df_taxas_in, num_rows="dynamic", hide_index=True, key=f"s_tx_{est_key}")
            taxas_edit = _df_para_lista_itens(df_taxas_ed)

        st.markdown("### Exames / SADT")
        df_ex_in = _normalizar_lista_itens_ui(sim.get("exames_itens"))
        if bloqueado:
            tabela(df_ex_in, {"valor_unit": pc.brl})
            exames_edit = sim.get("exames_itens", [])
        else:
            df_ex_ed = mostrar(st.data_editor, df_ex_in, num_rows="dynamic", hide_index=True, key=f"s_ex_{est_key}")
            exames_edit = _df_para_lista_itens(df_ex_ed)

        st.markdown("### Premissas Financeiras")
        margem_pct = st.slider("Margem (%)", 0, 80, int(round(float(sim.get("margem_pct", 0.50)) * 100)), disabled=bloqueado, key=f"s_m_{est_key}") / 100.0
        c_i, c_g, c_h = st.columns(3)
        impostos_pct = c_i.number_input("Impostos (%)", min_value=0.0, max_value=50.0, value=float(sim.get("impostos_pct", 0.0)) * 100.0, disabled=bloqueado, key=f"s_i_{est_key}") / 100.0
        glosa_pct = c_g.number_input("Glosa (%)", min_value=0.0, max_value=50.0, value=float(sim.get("glosa_pct", 0.0)) * 100.0, disabled=bloqueado, key=f"s_g_{est_key}") / 100.0
        honorarios = c_h.number_input("Honorários repassados (R$)", min_value=0.0, value=float(sim.get("honorarios_repassados", 0.0)), disabled=bloqueado, key=f"s_h_{est_key}")

    est_calc = copy.deepcopy(estudo)
    if not bloqueado:
        est_calc["simulacao"].update({
            "tempo_min": float(tempo_min),
            "valor_minuto_aplicado": float(vl_min),
            "diarias_selecionadas": diarias_edit,
            "taxas_itens": taxas_edit,
            "exames_itens": exames_edit,
            "margem_pct": float(margem_pct),
            "impostos_pct": float(impostos_pct),
            "glosa_pct": float(glosa_pct),
            "honorarios_repassados": float(honorarios),
        })
    try:
        res = pc.montar_resumo_estudo(est_calc, ignorar_congelado=(not bloqueado))
    except ValueError as err:
        st.error(str(err))
        return

    with dir_:
        k1, k2, k3 = st.columns(3)
        k1.metric("Custo Total", pc.brl(res["custo_total"]))
        k2.metric("Preço Pacote", pc.brl(res["preco_pacote"]))
        k3.metric("Preço Final", pc.brl(res["preco_final"]))

        d1, d2, d3, d4 = st.columns(4)
        d1.metric("Lucro Esperado", pc.brl(res["lucro_esperado"]))
        d2.metric("Markup", f"{res['markup_pct']:.1f}%".replace(".", ","))
        d3.metric("Impostos", pc.brl(res["impostos_rs"]))
        d4.metric("Glosa", pc.brl(res["glosa_rs"]))

        fig = grafico_composicao(res["componentes"])
        if fig:
            mostrar(st.plotly_chart, fig)

        df_comp = pd.DataFrame([
            {"Componente": k, "Valor": v, "%": pc.pct(v, res["custo_total"])}
            for k, v in res["componentes"].items()
        ])
        tabela(df_comp, {"Valor": pc.brl}, altura=260)

        if not bloqueado:
            b1, b2 = st.columns(2)
            if b1.button("Salvar Progresso", key=f"save_prog_{est_key}", use_container_width=True):
                est_salvo, hist = pc.salvar_no_historico(est_calc, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(est_salvo)
                st.success("Progresso salvo!")
                st.rerun()
            if b2.button("Finalizar e Congelar Precificação", type="primary", key=f"freeze_{est_key}", use_container_width=True):
                est_salvo, hist = pc.salvar_no_historico(est_calc, st.session_state["historico"], congelar=True)
                persistir_historico(hist)
                persistir_estudo_ativo(est_salvo)
                st.rerun()
        else:
            payload_pdf = pickle.dumps(est_calc)
            pdf_bytes, pdf_nome = _pdf_cacheado(est_calc["id"], int(est_calc.get("versao", 1)), str(est_calc.get("atualizado_em", "")), payload_pdf)
            c_pdf, c_nv, c_new = st.columns(3)
            c_pdf.download_button("Baixar PDF do Fechamento", data=pdf_bytes, file_name=pdf_nome, mime="application/pdf", icon=cfg.ICON_PDF, type="primary", use_container_width=True)
            if c_nv.button("Nova Versão (v+1)", key=f"nv_{est_key}", use_container_width=True):
                novo_v = pc.duplicar_como_nova_versao(estudo, st.session_state["historico"], atualizar_parametros=False)
                novo_v, hist = pc.salvar_no_historico(novo_v, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(novo_v)
                st.rerun()
            if c_new.button("Nova Precificação", icon=cfg.ICON_NOVO, key=f"new_{est_key}", use_container_width=True):
                iniciar_nova_precificacao()
                ir_para(PAG_INICIAR)

        xls_bytes = pc.gerar_excel_orcamento(est_calc, res)
        st.download_button("Exportar Memória de Cálculo (.xlsx)", data=xls_bytes, file_name=f"{est_calc['id']}_v{est_calc['versao']}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def pagina_historico():
    st.title(f"{cfg.ICON_HISTORICO} Histórico de Precificações")
    abas = ["Precificações Salvas"] + (["Backup & Restauração (JSON)"] if cfg.SHOW_BACKUP_TOOLS else [])
    tabs = st.tabs(abas)

    with tabs[0]:
        hist = st.session_state["historico"]
        if not hist:
            st.info("Nenhuma precificação salva ainda.")
            return

        f1, f2, f3, f4 = st.columns([2.2, 1.3, 1.3, 1.3])
        busca = f1.text_input("Buscar por ID, procedimento ou especialidade", key="hist_busca")
        esp_opts = ["Todas"] + sorted({str(h.get("cadastro", {}).get("especialidade", "")).strip() for h in hist if str(h.get("cadastro", {}).get("especialidade", "")).strip()})
        esp_sel = f2.selectbox("Especialidade", esp_opts, key="hist_esp")
        st_sel = f3.selectbox("Status", ["Todos"] + pc.STATUS_OPCOES, key="hist_status")
        mod_sel = f4.selectbox("Modalidade", ["Todas"] + pc.MODALIDADES, key="hist_mod")

        filtrados = []
        for h in hist:
            cad = h.get("cadastro", {})
            texto = f"{h.get('id', '')} {cad.get('procedimento', '')} {cad.get('especialidade', '')}".lower()
            if busca.strip() and busca.strip().lower() not in texto:
                continue
            if esp_sel != "Todas" and str(cad.get("especialidade", "")).strip() != esp_sel:
                continue
            if st_sel != "Todos" and h.get("status") != st_sel:
                continue
            if mod_sel != "Todas" and cad.get("modalidade") != mod_sel:
                continue
            filtrados.append(h)

        if not filtrados:
            st.info("Nenhum estudo corresponde aos filtros selecionados.")
            return

        rows = []
        opcoes_sel = []
        for h in filtrados:
            cad = h.get("cadastro", {})
            res = pc.montar_resumo_estudo(h)
            rot = f"{h['id']} v{h.get('versao', 1)} — {cad.get('procedimento', '')} ({h.get('status', '')})"
            opcoes_sel.append(rot)
            rows.append({
                "ID": h["id"],
                "Versão": f"v{h.get('versao', 1)}",
                "Procedimento": cad.get("procedimento", ""),
                "Especialidade": cad.get("especialidade", ""),
                "Sala": cad.get("sala", ""),
                "Modalidade": cad.get("modalidade", ""),
                "Status": h.get("status", ""),
                "Custo Total": pc.brl(res["custo_total"]),
                "Preço Pacote": pc.brl(res["preco_pacote"]),
                "Atualizado": h.get("atualizado_em", ""),
            })
        tabela(pd.DataFrame(rows))

        idx_sel = st.selectbox("Selecionar estudo para detalhar / agir", options=list(range(len(filtrados))), format_func=lambda i: opcoes_sel[i], key="hist_sel_idx")
        est_sel = filtrados[idx_sel]
        cad_s = est_sel.get("cadastro", {})
        res_s = pc.montar_resumo_estudo(est_sel)

        with st.container(border=True):
            st.markdown(f"### Detalhe: {est_sel['id']} v{est_sel.get('versao', 1)} — {cad_s.get('procedimento', '')}")
            st.caption(f"Origem: {est_sel.get('origem_id') or 'Original'} | Sala: {cad_s.get('sala', '—')} | Convênio: {cad_s.get('convenio_ref', '—')} | Responsável: {cad_s.get('responsavel', '—')}")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Custo Total", pc.brl(res_s["custo_total"]))
            m2.metric("Preço Pacote", pc.brl(res_s["preco_pacote"]))
            m3.metric("Lucro Esperado", pc.brl(res_s["lucro_esperado"]))
            m4.metric("Preço Final", pc.brl(res_s["preco_final"]))

            a1, a2, a3 = st.columns(3)
            if a1.button("Abrir no Fluxo", type="primary", key="hist_abrir", use_container_width=True):
                persistir_estudo_ativo(copy.deepcopy(est_sel))
                ir_para(PAG_SIMULACAO if est_sel.get("status") == pc.STATUS_FINALIZADO else PAG_REVISAO)

            atualizar_par = a2.checkbox("Atualizar diárias/minuto/kits na nova versão", value=False, key="hist_upd_par")
            if a2.button("Nova Versão (v+1)", key="hist_nv", use_container_width=True):
                novo_v = pc.duplicar_como_nova_versao(
                    est_sel, hist, atualizar_parametros=atualizar_par,
                    parametros_atuais=st.session_state["parametros"], kits_atuais=st.session_state["kits"],
                )
                novo_v, hist_novo = pc.salvar_no_historico(novo_v, hist)
                persistir_historico(hist_novo)
                persistir_estudo_ativo(novo_v)
                ir_para(PAG_REVISAO)

            novo_nome_proc = a3.text_input("Nome do novo procedimento (opcional)", key="hist_novo_proc_nome")
            if a3.button("Duplicar como Novo Procedimento", key="hist_dup_proc", use_container_width=True):
                novo_p = pc.duplicar_como_novo_procedimento(est_sel, hist, novo_nome=novo_nome_proc)
                novo_p, hist_novo = pc.salvar_no_historico(novo_p, hist)
                persistir_historico(hist_novo)
                persistir_estudo_ativo(novo_p)
                ir_para(PAG_REVISAO)

            st.markdown("#### Zona de Exclusão")
            eh_finalizado = est_sel.get("status") == pc.STATUS_FINALIZADO
            if eh_finalizado:
                st.error("ATENÇÃO: Este estudo está **Finalizado**. A exclusão remove permanentemente o registro histórico da precificação.")
                conf_1 = st.checkbox("Estou ciente de que esta ação apaga o registro histórico de um estudo finalizado.", key=f"del_c1_{est_sel['id']}_v{est_sel['versao']}")
                conf_txt = st.text_input(f"Digite {est_sel['id']} para confirmar a exclusão definitiva", key=f"del_txt_{est_sel['id']}_v{est_sel['versao']}")
                pode_excluir = conf_1 and (conf_txt.strip() == est_sel["id"])
            else:
                pode_excluir = st.checkbox("Confirmar exclusão desta versão do histórico", key=f"del_c0_{est_sel['id']}_v{est_sel['versao']}")

            if st.button("Excluir Registro", disabled=not pode_excluir, key=f"btn_del_{est_sel['id']}_v{est_sel['versao']}"):
                hist_novo = pc.excluir_estudo(hist, est_sel["id"], int(est_sel.get("versao", 1)))
                persistir_historico(hist_novo)
                ativo_atual = st.session_state.get("estudo_ativo")
                if ativo_atual and ativo_atual.get("id") == est_sel["id"] and int(ativo_atual.get("versao", 1)) == int(est_sel.get("versao", 1)):
                    persistir_estudo_ativo(None)
                st.success("Registro excluído do histórico.")
                st.rerun()

    if cfg.SHOW_BACKUP_TOOLS and len(tabs) > 1:
        with tabs[1]:
            json_bytes = pc.exportar_backup_json(st.session_state["parametros"], st.session_state["kits"], st.session_state["historico"], st.session_state["estudo_ativo"])
            st.download_button("Baixar Backup (.json)", data=json_bytes, file_name=f"backup_{datetime.now().strftime('%Y%m%d_%H%M')}.json", mime="application/json")
            arq_imp = st.file_uploader("Restaurar Backup (.json)", type=["json"], key="imp_json_up")
            modo_imp = st.radio("Modo de importação", ["mesclar", "substituir"], horizontal=True, key="imp_json_modo")
            if arq_imp is not None and st.button("Importar Backup", type="primary", key="btn_imp_json"):
                try:
                    p_out, k_out, h_out, a_out, stats = pc.importar_backup_json(
                        arq_imp.getvalue(), modo_imp,
                        st.session_state["parametros"], st.session_state["kits"],
                        st.session_state["historico"], st.session_state["estudo_ativo"],
                    )
                    persistir_parametros(p_out)
                    persistir_kits(k_out)
                    persistir_historico(h_out)
                    persistir_estudo_ativo(a_out)
                    st.success(f"Backup importado: {stats}")
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))


def pagina_kits():
    st.title(f"{cfg.ICON_KITS} Kits Padrão")
    kits = copy.deepcopy(st.session_state["kits"])
    params = st.session_state["parametros"]
    escopos = pc.escopos_disponiveis(params)

    meta_df = kits["meta"].copy()
    itens_df = kits["itens"].copy()

    st.markdown("### 1. Cadastro / Edição de Kits")
    meta_ed = mostrar(
        st.data_editor, meta_df, num_rows="dynamic", hide_index=True, key="kits_meta_ed",
        column_config={
            "kit": st.column_config.TextColumn("Nome do Kit", required=True),
            "escopo": st.column_config.SelectboxColumn("Escopo", options=escopos, default=pc.ESCOPO_TODOS),
            "auto_incluir": st.column_config.CheckboxColumn("Incluir automaticamente", default=False),
            "obs": st.column_config.TextColumn("Observação"),
        },
    )
    if st.button("Salvar Cadastro de Kits", type="primary", key="sv_kits_meta"):
        nomes_validos = set(meta_ed["kit"].fillna("").astype(str).str.strip()) - {""}
        itens_filtrados = itens_df[itens_df["kit"].isin(nomes_validos)].copy()
        persistir_kits({"meta": meta_ed, "itens": itens_filtrados})
        st.success("Cadastro de kits salvo!")
        st.rerun()

    st.markdown("### 2. Itens do Kit Selecionado")
    nomes_kits = meta_df["kit"].tolist()
    if not nomes_kits:
        st.info("Cadastre um kit acima para editar seus itens.")
        return

    kit_sel = st.selectbox("Kit", nomes_kits, key="kit_itens_sel")
    sub_itens = itens_df[itens_df["kit"] == kit_sel][["codigo", "descricao", "qtde", "valor_unit"]].reset_index(drop=True)
    itens_ed = mostrar(st.data_editor, sub_itens, num_rows="dynamic", hide_index=True, key=f"kit_itens_ed_{kit_sel}")
    if st.button("Salvar Itens do Kit", type="primary", key=f"sv_kit_itens_{kit_sel}"):
        outros = itens_df[itens_df["kit"] != kit_sel].copy()
        novos = itens_ed.copy()
        novos["kit"] = kit_sel
        persistir_kits({"meta": meta_df, "itens": pd.concat([outros, novos], ignore_index=True)})
        st.success(f"Itens do kit **{kit_sel}** salvos!")
        st.rerun()

    st.markdown("### 3. Excluir Kit (com confirmação)")
    conf_del = st.checkbox(f"Confirmar exclusão definitiva do kit **{kit_sel}**", key=f"conf_del_kit_{kit_sel}")
    if st.button("Excluir Kit Selecionado", disabled=not conf_del, key=f"btn_del_kit_{kit_sel}"):
        meta_novo = meta_df[meta_df["kit"] != kit_sel].reset_index(drop=True)
        itens_novo = itens_df[itens_df["kit"] != kit_sel].reset_index(drop=True)
        persistir_kits({"meta": meta_novo, "itens": itens_novo})
        st.success(f"Kit **{kit_sel}** excluído.")
        st.rerun()


def pagina_parametros():
    st.title(f"{cfg.ICON_PARAMETROS} Diárias & Salas")
    params = copy.deepcopy(st.session_state["parametros"])
    salas_anteriores = set(params["salas"]["sala"].tolist()) if not params["salas"].empty else set()

    st.markdown("### 1. Diárias por Tipo de Leito")
    diarias_ed = mostrar(
        st.data_editor, params["diarias"], num_rows="dynamic", hide_index=True, key="par_diarias_ed",
        column_config={
            "tipo": st.column_config.TextColumn("Tipo de Leito", required=True),
            "valor_diaria": st.column_config.NumberColumn("Valor da Diária (R$)", min_value=0.0, format="R$ %.2f"),
            "obs": st.column_config.TextColumn("Observação"),
        },
    )
    if st.button("Salvar Diárias", type="primary", key="sv_par_diarias"):
        persistir_parametros({"diarias": diarias_ed, "salas": params["salas"]})
        st.success("Diárias salvas!")
        st.rerun()

    st.markdown("### 2. Salas / Setores Cirúrgicos")
    st.caption("Atenção: renomear uma sala pode deixar o escopo de kits antigos apontando para o nome anterior.")
    salas_ed = mostrar(
        st.data_editor, params["salas"], num_rows="dynamic", hide_index=True, key="par_salas_ed",
        column_config={
            "sala": st.column_config.TextColumn("Sala / Setor", required=True),
            "valor_minuto": st.column_config.NumberColumn("Valor / Minuto (R$)", min_value=0.0, format="R$ %.2f"),
            "obs": st.column_config.TextColumn("Observação"),
        },
    )
    if st.button("Salvar Salas", type="primary", key="sv_par_salas"):
        novas_salas = set(salas_ed["sala"].fillna("").astype(str).str.strip()) - {""}
        persistir_parametros({"diarias": params["diarias"], "salas": salas_ed})
        if salas_anteriores and salas_anteriores != novas_salas:
            st.warning("Salas alteradas/renomeadas: revise o escopo dos Kits Padrão se necessário.")
        else:
            st.success("Salas salvas!")
        st.rerun()


# [PONTO 2 — BARRA LATERAL] Logo no topo do menu lateral
if _logo_ui:
    if hasattr(st, "logo"):
        try:
            st.logo(_logo_ui)
        except Exception:
            st.sidebar.image(_logo_ui, width=getattr(cfg, "LOGO_SIZE_SIDEBAR", 140))
    else:
        st.sidebar.image(_logo_ui, width=getattr(cfg, "LOGO_SIZE_SIDEBAR", 140))

st.sidebar.title(cfg.NOME_INSTITUICAO)
menu = st.sidebar.radio("Fluxo e Cadastros", options=MENU_OPCOES, key="menu_nav")
ativo_sb = st.session_state["estudo_ativo"]
if ativo_sb:
    st.sidebar.caption(f"**Estudo:** {ativo_sb['id']} v{ativo_sb['versao']} ({ativo_sb['status']})")
if cfg.SHOW_BACKUP_TOOLS:
    st.sidebar.caption("Backup JSON habilitado na aba Histórico.")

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
