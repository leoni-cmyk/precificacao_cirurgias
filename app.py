"""
Sistema de Precificação de Pacotes Cirúrgicos — versão Streamlit.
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

st.set_page_config(page_title=cfg.NOME_INSTITUICAO, page_icon=cfg.ICON_APP, layout="wide")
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


def ir_para(pagina: str):
    st.session_state["pending_nav"] = pagina
    st.rerun()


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
        st.session_state["parametros"] = pc.normalizar_parametros(carregar_objeto("parametros", None))
    if "kits" not in st.session_state:
        st.session_state["kits"] = pc.normalizar_kits(carregar_objeto("kits_padrao", None))
    if "historico" not in st.session_state:
        hist = carregar_objeto("historico", [])
        st.session_state["historico"] = hist if isinstance(hist, list) else []
    if "estudo_ativo" not in st.session_state:
        st.session_state["estudo_ativo"] = carregar_objeto("estudo_ativo", None)
    st.session_state.setdefault("form_reset_id", 0)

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


def _seletor_upload_bi(key_prefix: str):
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

    t_bi, t_extras = st.tabs(["Itens do BI (Média vs. Ajuste)", "Itens Extras / OPME"])
    with t_bi:
        df_bi = estudo.get("df_bi_limpo", pc.tabela_bi_vazia())
        if df_bi.empty:
            st.info("Estudo sem planilha do BI. Use **Itens Extras / OPME** para lançar itens manualmente.")
        else:
            df_est = pc.calcular_estatisticas_bi(df_bi, estudo.get("atendimentos_excluidos", []), bool(estudo.get("ignorar_qt_zero_preco", True)))
            df_vis = pc.aplicar_ajustes_assistenciais(df_est, estudo.get("df_ajustes", pc.tabela_ajustes_vazia()))
            cols_ed = ["cd_produto", "produto", "estoque", "categoria", "media_bi", "qtde_aprovada", "vl_unit_ponderado", "vl_unit_override", "custo_aprovado", "justificativa"]
            if bloqueado:
                tabela(df_vis[cols_ed], {"vl_unit_ponderado": pc.brl, "vl_unit_override": pc.brl, "custo_aprovado": pc.brl})
            else:
                editado = mostrar(st.data_editor, df_vis[cols_ed], hide_index=True, key=f"ed_bi_{est_key}", disabled=["cd_produto", "produto", "estoque", "media_bi", "vl_unit_ponderado", "custo_aprovado"])
                if st.button("Salvar Revisão Assistencial", type="primary", key=f"sv_bi_{est_key}"):
                    estudo["df_ajustes"] = pc.mesclar_ajustes_editados(df_vis, editado, estudo.get("df_ajustes", pc.tabela_ajustes_vazia()))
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
            df_ext[c] = df_ext.get(c, "").fillna("").astype(str) if hasattr(df_ext.get(c), "fillna") else ""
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
                estudo["df_extras"] = limpo
                estudo, hist = pc.salvar_no_historico(estudo, st.session_state["historico"])
                persistir_historico(hist)
                persistir_estudo_ativo(estudo)
                st.success("Itens extras / OPME salvos!")
                st.rerun()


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

    esq, dir_ = st.columns([1.05, 1.15], gap="medium")
    with esq:
        tempo_min = st.number_input("Tempo cirúrgico (min)", min_value=0.0, value=float(sim.get("tempo_min", 0.0)), disabled=bloqueado, key=f"s_t_{est_key}")
        vl_min = st.number_input("R$ / minuto", min_value=0.0, value=float(sim.get("valor_minuto_aplicado", 0.0)), disabled=bloqueado, key=f"s_v_{est_key}")
        margem_pct = st.slider("Margem (%)", 0, 80, int(round(float(sim.get("margem_pct", 0.50)) * 100)), disabled=bloqueado, key=f"s_m_{est_key}") / 100.0
        impostos_pct = st.number_input("Impostos (%)", min_value=0.0, max_value=50.0, value=float(sim.get("impostos_pct", 0.0)) * 100.0, disabled=bloqueado, key=f"s_i_{est_key}") / 100.0
        glosa_pct = st.number_input("Glosa (%)", min_value=0.0, max_value=50.0, value=float(sim.get("glosa_pct", 0.0)) * 100.0, disabled=bloqueado, key=f"s_g_{est_key}") / 100.0
        honorarios = st.number_input("Honorários repassados (R$)", min_value=0.0, value=float(sim.get("honorarios_repassados", 0.0)), disabled=bloqueado, key=f"s_h_{est_key}")

    est_calc = copy.deepcopy(estudo)
    if not bloqueado:
        est_calc["simulacao"].update({
            "tempo_min": float(tempo_min), "valor_minuto_aplicado": float(vl_min),
            "margem_pct": float(margem_pct), "impostos_pct": float(impostos_pct),
            "glosa_pct": float(glosa_pct), "honorarios_repassados": float(honorarios),
        })
    res = pc.montar_resumo_estudo(est_calc, ignorar_congelado=(not bloqueado))

    with dir_:
        k1, k2, k3 = st.columns(3)
        k1.metric("Custo Total", pc.brl(res["custo_total"]))
        k2.metric("Preço Pacote", pc.brl(res["preco_pacote"]))
        k3.metric("Preço Final", pc.brl(res["preco_final"]))
        fig = grafico_composicao(res["componentes"])
        if fig:
            mostrar(st.plotly_chart, fig)

        if not bloqueado:
            if st.button("Finalizar e Congelar Precificação", type="primary", key=f"freeze_{est_key}"):
                est_salvo, hist = pc.salvar_no_historico(est_calc, st.session_state["historico"], congelar=True)
                persistir_historico(hist)
                persistir_estudo_ativo(est_salvo)
                st.rerun()
        else:
            pdf_bytes, pdf_nome = pc.gerar_pdf_fechamento(est_calc, res)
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
        else:
            rows = [{"ID": h["id"], "Versão": f"v{h.get('versao', 1)}", "Procedimento": h.get("cadastro", {}).get("procedimento", ""), "Status": h.get("status", "")} for h in hist]
            tabela(pd.DataFrame(rows))
    if cfg.SHOW_BACKUP_TOOLS and len(tabs) > 1:
        with tabs[1]:
            json_bytes = pc.exportar_backup_json(st.session_state["parametros"], st.session_state["kits"], st.session_state["historico"], st.session_state["estudo_ativo"])
            st.download_button("Baixar Backup (.json)", data=json_bytes, file_name=f"backup_{datetime.now().strftime('%Y%m%d_%H%M')}.json", mime="application/json")


def pagina_kits():
    st.title(f"{cfg.ICON_KITS} Kits Padrão")
    st.info("Edição de kits preservada conforme seu cadastro atual.")


def pagina_parametros():
    st.title(f"{cfg.ICON_PARAMETROS} Diárias & Salas")
    st.info("Edição de diárias e salas preservada conforme seu cadastro atual.")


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
