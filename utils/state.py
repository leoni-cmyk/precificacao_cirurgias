import streamlit as st

def init_session_defaults():
    """Garante as chaves padrao da sessao."""
    defaults = {
        "estudo_ativo": None,       # dict do estudo selecionado ou None
        "form_reset_id": 0,         # incrementado para limpar inputs + file_uploader
        "ultimo_pdf_bytes": None,   # cache do PDF gerado apos finalizar
        "ultimo_pdf_nome": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def estudo_esta_finalizado(estudo: dict | None) -> bool:
    if not estudo:
        return False
    return str(estudo.get("status", "")).strip().lower() == "finalizado"


def iniciar_nova_precificacao(limpar_pdf: bool = True):
    """
    Desvincula o estudo atual da sessao (sem apagar do historico/banco)
    e incrementa form_reset_id para zerar todos os campos e o upload do BI.
    """
    st.session_state["estudo_ativo"] = None
    st.session_state["form_reset_id"] = st.session_state.get("form_reset_id", 0) + 1
    if limpar_pdf:
        st.session_state["ultimo_pdf_bytes"] = None
        st.session_state["ultimo_pdf_nome"] = None


def gerar_proximo_codigo(lista_estudos: list[dict]) -> str:
    """Gera codigo sequencial PREC-0001, PREC-0002, ... com base nos estudos existentes."""
    maior = 0
    for est in lista_estudos:
        cod = str(est.get("codigo", ""))
        if cod.startswith("PREC-"):
            sufixo = cod.replace("PREC-", "").split(" ")[0]
            if sufixo.isdigit():
                maior = max(maior, int(sufixo))
    return f"PREC-{maior + 1:04d}"


def duplicar_como_nova_versao(estudo_base: dict, lista_estudos: list[dict]) -> dict:
    """
    Cria uma copia editavel (v2, v3...) de um estudo finalizado
    sem sobrescrever o historico ja aprovado.
    """
    codigo = estudo_base.get("codigo", "PREC-0001")
    versoes_existentes = []
    for est in lista_estudos:
        if est.get("codigo") == codigo:
            v_str = str(est.get("versao", "v1")).lower().lstrip("v")
            if v_str.isdigit():
                versoes_existentes.append(int(v_str))
    proxima_v = f"v{max(versoes_existentes, default=1) + 1}"

    novo = dict(estudo_base)
    novo["id"] = None  # sera atribuido ao salvar no banco
    novo["versao"] = proxima_v
    novo["status"] = "Rascunho"
    novo["finalizado_em"] = None
    return novo
