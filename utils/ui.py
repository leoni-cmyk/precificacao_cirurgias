import streamlit as st
from config import COR_PRIMARIA, COR_DESTAQUE, SHOW_BACKUP_TOOLS

# SVG minimalista: documento de precificacao + cruz hospitalar discreta
_SVG_BADGE = f"""
<svg width="26" height="26" viewBox="0 0 24 24" fill="none"
     xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <rect x="3" y="2.5" width="14" height="19" rx="2.5"
        stroke="white" stroke-width="1.8"/>
  <path d="M10 6.5V11.5M7.5 9H12.5"
        stroke="white" stroke-width="1.8" stroke-linecap="round"/>
  <path d="M6.8 15H13.2M6.8 18H11"
        stroke="white" stroke-width="1.6" stroke-linecap="round"/>
  <circle cx="18.2" cy="17.2" r="4.3" fill="{COR_DESTAQUE}" stroke="white" stroke-width="1.2"/>
  <path d="M16.5 17.2L17.7 18.4L20.1 16"
        stroke="white" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def render_page_header(titulo: str, subtitulo: str = "", badge_status: str | None = None):
    """Renderiza cabecalho corporativo padrao para todas as telas do sistema."""
    status_html = ""
    if badge_status:
        finalizado = badge_status.strip().lower() == "finalizado"
        bg = "#DCFCE7" if finalizado else "#E0F2FE"
        fg = "#166534" if finalizado else COR_PRIMARIA
        status_html = (
            f'<span style="background:{bg};color:{fg};padding:4px 10px;'
            f'border-radius:999px;font-size:12px;font-weight:600;'
            f'letter-spacing:0.3px;">{badge_status.upper()}</span>'
        )

    st.markdown(
        f"""
        <div style="display:flex;align-items:center;justify-content:space-between;
                    gap:16px;padding:6px 0 14px 0;border-bottom:1px solid #E2E8F0;
                    margin-bottom:18px;">
          <div style="display:flex;align-items:center;gap:14px;">
            <div style="width:46px;height:46px;border-radius:10px;
                        background:linear-gradient(135deg,{COR_PRIMARIA},{COR_DESTAQUE});
                        display:flex;align-items:center;justify-content:center;
                        flex-shrink:0;box-shadow:0 2px 6px rgba(15,76,129,0.22);">
              {_SVG_BADGE}
            </div>
            <div>
              <div style="font-size:24px;font-weight:700;color:#0F172A;line-height:1.15;">
                {titulo}
              </div>
              <div style="font-size:13.5px;color:#475569;margin-top:3px;">
                {subtitulo}
              </div>
            </div>
          </div>
          <div>{status_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_backup_panel_if_enabled(callback_download_backup=None):
    """So exibe ferramentas de backup quando SHOW_BACKUP_TOOLS=True."""
    if not SHOW_BACKUP_TOOLS:
        return
    with st.expander("Manutenção / Backup (modo Cloud)", icon=":material/database:"):
        st.caption(
            "Exibido apenas porque SHOW_BACKUP_TOOLS=true. Em execução local ou intranet, "
            "recomenda-se backup automático do banco pela rotina do servidor."
        )
        if callback_download_backup:
            callback_download_backup()
