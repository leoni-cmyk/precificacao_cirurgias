import os

# Exibir aba "Backup & Restauracao (JSON)" no Historico e dica na barra lateral.
# Padrao False (ideal para execucao local ou intranet). Mude para True se testar em Cloud.
SHOW_BACKUP_TOOLS = os.getenv("SHOW_BACKUP_TOOLS", "false").lower() == "true"

# Em maquina local / intranet, salva tambem uma copia fisica do PDF em PDF_OUTPUT_DIR
SAVE_PDF_TO_DISK = os.getenv("SAVE_PDF_TO_DISK", "false").lower() == "true"
PDF_OUTPUT_DIR = os.getenv("PDF_OUTPUT_DIR", "dados/pdfs")

# Identidade visual hospitalar (aparece nos cabecalhos e no PDF de fechamento)
NOME_INSTITUICAO = "Gestão de Custos & Precificação Hospitalar"
SUBTITULO_SISTEMA = "Sistema de Precificação de Pacotes Cirúrgicos"
COR_PRIMARIA = "#0F4C81"     # Azul institucional
COR_DESTAQUE = "#0D7377"     # Verde-petróleo clínico

# Padronizacao de icones (Material Symbols nativos do Streamlit 1.37+)
ICON_APP = ":material/local_hospital:"
ICON_INICIAR = ":material/request_quote:"
ICON_REVISAO = ":material/medical_services:"
ICON_SIMULACAO = ":material/calculate:"
ICON_HISTORICO = ":material/folder_open:"
ICON_KITS = ":material/inventory_2:"
ICON_PARAMETROS = ":material/tune:"
ICON_PDF = ":material/picture_as_pdf:"
ICON_EXCEL = ":material/table_view:"
ICON_NOVO = ":material/add_circle:"
ICON_SALVAR = ":material/save:"
ICON_FINALIZAR = ":material/lock:"
ICON_DUPLICAR = ":material/content_copy:"
ICON_EXCLUIR = ":material/delete:"
ICON_ATUALIZAR = ":material/refresh:"
ICON_AVANCAR = ":material/arrow_forward:"
ICON_ABRIR = ":material/open_in_new:"
ICON_CHECK = ":material/check_circle:"
