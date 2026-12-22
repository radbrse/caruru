"""
Sistema de Gestão de Pedidos - Cantinho do Caruru
Versão 21.11 - Edição de pedido grava só o que foi alterado; telefone, relatório, quilos e virada do dia corrigidos

Módulos:
  config.py    - Constantes, logger, configurações
  auth.py      - Sistema de login
  utils.py     - Validações, formatação, badges
  database.py  - Carregar/salvar (banco ou CSV), backups, histórico
  banco.py     - Supabase (Postgres): transações, revisões, migração
  sheets.py    - Google Sheets sync
  pedidos.py   - CRUD de pedidos
  pdf.py       - Geração de PDFs
  views/       - Páginas da interface
"""

import os
import sys
import streamlit as st

# --- CONFIGURAÇÃO DA PÁGINA (deve ser primeiro comando Streamlit) ---
st.set_page_config(page_title="Cantinho do Caruru", page_icon="🦐", layout="wide")

# --- VISUAL (antes do login, para a tela de entrada já sair no padrão) ---
from ui import aplicar_estilo, marca_lateral
aplicar_estilo()

# --- LOGIN ---
from auth import check_password
if not check_password():
    st.stop()

# --- IMPORTS DOS MÓDULOS ---
from config import (
    logger, hoje_brasil, VERSAO
)
from database import carregar_pedidos, carregar_clientes
from sheets import (
    conectar_google_sheets, obter_ou_criar_planilha,
    verificar_status_sheets, sincronizar_com_sheets
)

# Recupera configuração permanente antes de permitir novos pedidos.
from config import carregar_config, PrecoNaoConfigurado, atualizar_preco_base
try:
    st.session_state.config = carregar_config()
except PrecoNaoConfigurado as e:
    st.warning(str(e))
    st.caption('Informe o preço vigente. Ele será salvo na aba Config do Google Sheets.')
    preco_inicial = st.number_input('Preço vigente por kg (R$)', min_value=0.01, value=None, step=1.0)
    if st.button('Confirmar e salvar preço', disabled=preco_inicial is None):
        ok, mensagem = atualizar_preco_base(preco_inicial)
        if ok:
            st.rerun()
        st.error(mensagem)
    st.stop()
except Exception as e:
    st.error(f'Não foi possível recuperar o preço vigente: {e}')
    if st.button('Tentar recuperar novamente'):
        import banco
        banco.resetar()
        conectar_google_sheets.clear()
        obter_ou_criar_planilha.clear()
        st.rerun()
    st.stop()

# Verificar disponibilidade do gspread
try:
    import gspread
    GSPREAD_AVAILABLE = True
except ImportError:
    GSPREAD_AVAILABLE = False

# ==============================================================================
# INICIALIZAÇÃO
# ==============================================================================

if 'chave_contato_automatico' not in st.session_state:
    st.session_state['chave_contato_automatico'] = ""
if 'sync_automatico_habilitado' not in st.session_state:
    st.session_state['sync_automatico_habilitado'] = True

if 'sync_stats' not in st.session_state:
    st.session_state['sync_stats'] = {
        'total_tentativas': 0,
        'sucessos': 0,
        'falhas': 0,
        'ultima_sync': None,
        'ultimo_status': None,
        'ultimo_erro': None
    }

# Reavaliar a base em cada sessão; nunca publicar dados ausentes como vazios.
from storage import transacao_dados
from integridade import precisa_recuperar
from config import ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES
import banco


def _atualizar_se_mudou():
    """Outra sessão (outro aparelho) gravou: recarrega só a tabela que mudou.
    No banco a revisão vem da memória; custa uma consulta só depois de uma gravação."""
    from database import revisao_atual
    if st.session_state.pedidos.attrs.get('revisao_arquivo') != revisao_atual('pedidos'):
        st.session_state.pedidos = carregar_pedidos()
    if st.session_state.clientes.attrs.get('revisao_arquivo') != revisao_atual('clientes'):
        st.session_state.clientes = carregar_clientes()


with transacao_dados():
    try:
        if banco.ativo():
            # Banco é a fonte da verdade e não hiberna: lê tudo uma vez por sessão e,
            # depois, só o que outra sessão alterou.
            if 'pedidos' not in st.session_state or 'clientes' not in st.session_state:
                st.session_state.pedidos = carregar_pedidos()
                st.session_state.clientes = carregar_clientes()
            else:
                _atualizar_se_mudou()
        elif 'pedidos' not in st.session_state or 'clientes' not in st.session_state or not (
                os.path.isfile(ARQUIVO_PEDIDOS) and os.path.isfile(ARQUIVO_CLIENTES)):
            locais = carregar_pedidos(), carregar_clientes()
            if any(precisa_recuperar(arq, df) for arq, df in zip(
                    (ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES), locais)):
                with st.spinner('Conferindo o backup de pedidos e clientes...'):
                    sucesso, msg = sincronizar_com_sheets('recuperar')
                if not sucesso:
                    raise ValueError(msg)
            else:
                st.session_state.pedidos, st.session_state.clientes = locais
        else:
            _atualizar_se_mudou()
    except banco.BancoIndisponivel as erro:
        st.error(f'{erro} Os pedidos estão guardados no banco; nada foi perdido.')
        if st.button('Tentar novamente'):
            banco.resetar()
            st.rerun()
        st.stop()
    except Exception as erro:
        st.error(f'Recuperação interrompida: {erro}')
        st.button('Tentar restaurar novamente')
        st.stop()
if st.session_state.get('resumo_recuperacao'):
    st.info(st.session_state['resumo_recuperacao'])

# ==============================================================================
# SIDEBAR
# ==============================================================================
import importlib

# Chave fixa -> (ícone, rótulo, módulo). O roteamento compara as chaves, então o
# texto do menu pode mudar (ex.: a contagem de pedidos) sem quebrar a navegação.
TELAS = {
    "dia": (":material/calendar_month:", "Pedidos do dia", "views.pedidos_dia"),
    "novo": (":material/add_circle:", "Novo pedido", "views.novo_pedido"),
    "gerenciar": (":material/list_alt:", "Gerenciar tudo", "views.gerenciar"),
    "hist": (":material/history:", "Histórico", "views.historico"),
    "cli": (":material/group:", "Clientes", "views.clientes"),
    "promo": (":material/campaign:", "Promoções", "views.promocoes"),
    "rel": (":material/bar_chart:", "Relatórios e recibos", "views.relatorios"),
    "man": (":material/settings:", "Manutenção", "views.manutencao"),
}

_hoje = st.session_state.pedidos[st.session_state.pedidos['Data'] == hoje_brasil()]
a_entregar_hoje = int((~_hoje['Status'].str.contains("Entregue|Cancelado", na=False)).sum())


def _rotulo_menu(chave):
    icone, nome, _ = TELAS[chave]
    if chave == "dia" and a_entregar_hoje:
        return f"{icone} {nome} :orange-badge[{a_entregar_hoje}]"
    return f"{icone} {nome}"


with st.sidebar:
    marca_lateral()

    # Sessões abertas antes desta versão guardavam o texto antigo do menu.
    if st.session_state.get("menu_tela") not in TELAS:
        st.session_state.pop("menu_tela", None)
    tela = st.radio("Navegação", list(TELAS), format_func=_rotulo_menu,
                    key="menu_tela", label_visibility="collapsed", width="stretch")

    st.divider()

    # 🛡️ INDICADOR DE PROTEÇÃO (sempre visível)
    from storage import estado_backup
    _ICONE_BACKUP = {"success": ":material/cloud_done:", "warning": ":material/cloud_sync:",
                     "error": ":material/cloud_off:"}
    nivel_backup, mensagem_backup = estado_backup(st.session_state.get('sync_automatico_habilitado', True))
    getattr(st, nivel_backup)(mensagem_backup, icon=_ICONE_BACKUP.get(nivel_backup))
    if not banco.ativo() and not st.session_state.get('sync_automatico_habilitado', True):
        st.error("Sem backup automático: dados em risco.", icon=":material/warning:")
    from storage import estado_notificador
    _aviso_telegram = estado_notificador()
    if _aviso_telegram and _aviso_telegram[0] != 'success':  # só aparece quando precisa de atenção
        getattr(st, _aviso_telegram[0])(_aviso_telegram[1], icon=":material/notifications_off:")
    if banco.ativo():
        from storage import alertas_agendador
        _alertas = alertas_agendador()
        if _alertas:  # o mais grave primeiro; o resto fica em Manutenção → Automações
            _alertas.sort(key=lambda a: a[0] != 'error')
            getattr(st, _alertas[0][0])(_alertas[0][1] + (f" (+{len(_alertas) - 1} em Manutenção → Automações)"
                                                         if len(_alertas) > 1 else ""), icon=":material/schedule:")

    # Configuração de Sincronização Automática
    status_sheets, msg_sheets = verificar_status_sheets()

    with st.expander(":material/cloud_sync: Backup no Google Sheets", expanded=False):
        if status_sheets:
            st.success("✅ Sheets conectado")

            if banco.ativo():
                st.caption('Pedidos salvos no banco (Supabase). A cópia no Sheets roda de hora em hora; '
                           'use o botão abaixo para fazer agora.')
            else:
                sync_atual = st.session_state.get('sync_automatico_habilitado', True)

                sync_habilitado = st.toggle(
                    "🔄 Sincronização Automática",
                    value=sync_atual,
                    help="Sincroniza automaticamente com Google Sheets após criar/editar/excluir pedidos"
                )

                # ⚠️ AVISO DE SEGURANÇA ao desligar
                if not sync_habilitado and sync_atual:
                    st.error("⚠️ **ATENÇÃO: RISCO DE PERDA DE DADOS!**")
                    st.warning("""
                    Se você desabilitar o sync automático:
                    - ❌ Pedidos ficam APENAS no servidor (efêmero)
                    - ❌ Ao hibernar, o Streamlit **PERDE TODOS OS DADOS**
                    - ⚠️ Você precisará fazer backup MANUAL na aba Manutenção
                    """)

                    confirmar_desligar = st.checkbox(
                        "✅ Entendo o risco e quero desabilitar o sync automático",
                        key="confirmar_desligar_sync"
                    )

                    if confirmar_desligar:
                        st.session_state['sync_automatico_habilitado'] = False
                        st.toast("⚠️ Sync automático DESABILITADO", icon="⚠️")
                    else:
                        st.session_state['sync_automatico_habilitado'] = True
                        st.rerun()
                else:
                    st.session_state['sync_automatico_habilitado'] = sync_habilitado

            nivel, mensagem = estado_backup(st.session_state.get('sync_automatico_habilitado', True))
            getattr(st, nivel)(mensagem)
            if st.button('Confirmar backup agora', key='backup_agora_sidebar'):
                ok, msg = sincronizar_com_sheets('enviar')
                if ok:
                    st.rerun()
                st.error(msg)

            st.divider()
            st.markdown("### 📊 Diagnóstico de Sincronização")

            stats = st.session_state.get('sync_stats', {})

            # Taxa de sucesso: usa apenas tentativas reais (não conta syncs desabilitados)
            sucessos = stats.get('sucessos', 0)
            falhas = stats.get('falhas', 0)
            efetivas = sucessos + falhas
            if efetivas > 0:
                taxa_sucesso = (sucessos / efetivas) * 100
                st.metric(
                    "Taxa de Sucesso",
                    f"{taxa_sucesso:.1f}%",
                    delta=f"{sucessos}/{efetivas}",
                    delta_color="normal"
                )

            col1, col2, col3 = st.columns(3)
            with col1:
                st.metric("Tentativas", stats.get('total_tentativas', 0))
            with col2:
                st.metric("✅ Sucessos", sucessos)
            with col3:
                st.metric("❌ Falhas", falhas)

            ultimo_status = stats.get('ultimo_status')
            if ultimo_status:
                if '✅' in ultimo_status:
                    st.success(f"**Último Status:** {ultimo_status}")
                elif '⚠️' in ultimo_status:
                    st.warning(f"**Último Status:** {ultimo_status}")
                elif '⚪' in ultimo_status:
                    st.info(f"**Último Status:** {ultimo_status}")
                else:
                    st.error(f"**Último Status:** {ultimo_status}")

                ultima_sync = stats.get('ultima_sync')
                if ultima_sync:
                    st.info(f"🕐 **Última sincronização:**\n{ultima_sync}")

                ultimo_erro = stats.get('ultimo_erro')
                if ultimo_erro:
                    with st.expander("🔍 Detalhes do Erro"):
                        st.code(ultimo_erro, language=None)
            else:
                st.info("**Status:** Nenhuma sincronização realizada ainda")
        else:
            st.warning("⚠️ Sheets não configurado")
            st.caption("Configure na aba 🛠️ Manutenção")

    # Botão de acesso rápido ao Google Sheets
    if status_sheets:
        try:
            client = conectar_google_sheets()
            if client:
                spreadsheet = obter_ou_criar_planilha(client)
                if spreadsheet:
                    sheets_url = f"https://docs.google.com/spreadsheets/d/{spreadsheet.id}"
                    st.link_button(
                        "📊 Abrir Google Sheets",
                        sheets_url,
                        use_container_width=True,
                        type="secondary"
                    )
        except Exception as e:
            logger.debug(f"Sidebar Sheets link indisponível: {e}")

    st.divider()
    if st.button("Sair", icon=":material/logout:", key="btn_sair", type="tertiary"):
        st.session_state.pop("password_correct", None)
        st.rerun()
    st.caption(f"Versão {VERSAO}")

# ==============================================================================
# ROTEAMENTO DE PÁGINAS
# ==============================================================================
# Ao publicar uma versão com o app aberto, o Streamlit Cloud pode recarregar uma
# tela nova e manter em memória um módulo antigo do qual ela depende (ex.: a tela
# pede ui.paginar e o ui.py carregado ainda é o anterior). Nesse caso descartamos
# os módulos sem estado (telas e auxiliares) e importamos de novo, uma vez.
# config, storage, database, sheets e auth ficam: guardam logger, trava e conexão.
_SEM_ESTADO = {'ui', 'icones', 'utils', 'financeiro', 'telegram_format', 'pdf',
               'pedidos', 'integridade', 'copias_sheets'}


def _abrir_tela(modulo):
    try:
        return importlib.import_module(modulo)
    except ImportError as erro:
        logger.warning(f"Módulos de versões diferentes em memória ({erro}); recarregando as telas.")
        for nome in [n for n in sys.modules if n.startswith('views.') or n in _SEM_ESTADO]:
            sys.modules.pop(nome, None)
        importlib.invalidate_caches()
        return importlib.import_module(modulo)


_abrir_tela(TELAS[tela][2]).render()
