import os

# Mude para True apenas se precisar exibir backup manual durante testes no Streamlit Cloud
SHOW_BACKUP_TOOLS = os.getenv("SHOW_BACKUP_TOOLS", "false").lower() == "true"

# Em maquina local / intranet, salva tambem uma copia fisica do PDF em data/pdfs/
SAVE_PDF_TO_DISK = os.getenv("SAVE_PDF_TO_DISK", "false").lower() == "true"
PDF_OUTPUT_DIR = "data/pdfs"

# Identidade visual hospitalar e logo
NOME_INSTITUICAO = "Sistema de Precificação Cirúrgica"
COR_PRIMARIA = "#0F4C81"     # Azul institucional
COR_DESTAQUE = "#0D7377"     # Verde-petróleo clínico

LOGO_PATH = os.getenv("LOGO_PATH", "assets/logo.png")
LOGO_PDF_PATH = os.getenv("LOGO_PDF_PATH", "assets/logo.png")
LOGO_SIZE_SIDEBAR = 140

# Padronizacao de icones (Material Symbols nativos do Streamlit)
ICON_APP = ":material/local_hospital:"
ICON_INICIAR = ":material/request_quote:"
ICON_REVISAO = ":material/medical_services:"
ICON_SIMULACAO = ":material/calculate:"
ICON_HISTORICO = ":material/history:"
ICON_KITS = ":material/inventory_2:"
ICON_PARAMETROS = ":material/tune:"
ICON_PDF = ":material/picture_as_pdf:"
ICON_NOVO = ":material/add_circle:"
