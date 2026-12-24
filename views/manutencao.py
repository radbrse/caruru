"""
View de Manutenção do Sistema.
Logs, Histórico, Backups, Google Sheets e Configurações.
"""

import streamlit as st

from ui import cabecalho
import pandas as pd
import os
import time as time_module
from datetime import timedelta

from config import (
    logger, VERSAO, CHAVE_PIX, agora_brasil, hoje_brasil,
    ARQUIVO_LOG, ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES, ARQUIVO_HISTORICO,
    obter_preco_base, atualizar_preco_base
)
from database import (
    carregar_pedidos, carregar_clientes,
    listar_backups, restaurar_backup, limpar_backups_por_data,
    importar_csv_externo, carregar_historico, limpar_historico
)
from sheets import (
    GSPREAD_AVAILABLE,
    conectar_google_sheets, obter_ou_criar_planilha,
    sincronizar_com_sheets, verificar_status_sheets,
    carregar_do_sheets, ler_hora_notificacao, salvar_hora_notificacao,
    ler_ultima_data_envio, resetar_ultima_data_envio,
)
from telegram_format import formatar_mensagem
from integridade import contem_busca



def _buscar_alteracoes(df, termo):
    """Número ("12" ou "#12") traz só aquele pedido; texto procura em toda a linha."""
    numero = termo.lstrip('#')
    if numero.isdigit():
        return df[pd.to_numeric(df['ID_Pedido'], errors='coerce') == int(numero)]
    return df[contem_busca(df.fillna('').astype(str).agg(' '.join, axis=1), termo)]


def _secao_lixeira():
    """Pedidos excluídos nos últimos 30 dias, com botão para restaurar.

    Só consulta a base quando aberta: trocar de tela não deve abrir transação.
    """
    from database import listar_lixeira, restaurar_da_lixeira, registrar_alteracao, LIXEIRA_DIAS
    from sheets import sincronizar_automaticamente
    from utils import formatar_valor_br
    st.subheader("Lixeira")
    st.caption(f"Pedidos excluídos ficam {LIXEIRA_DIAS} dias aqui e podem voltar com o mesmo número. "
               "Depois disso saem de vez.")
    if not st.session_state.get('lixeira_aberta'):
        if st.button("Abrir lixeira", icon=":material/delete:", key="abrir_lixeira"):
            st.session_state['lixeira_aberta'] = True
            st.rerun()
        return
    itens = listar_lixeira()
    if not itens:
        st.info("A lixeira está vazia.")
    for item in itens:
        c1, c2 = st.columns([4, 1], vertical_alignment="center")
        c1.markdown(f"**#{item['ID_Pedido']} {item['Cliente']}** · entrega {item['Data']} · "
                    f"{formatar_valor_br(item['Valor'])}  \n"
                    f"<small>Excluído em {item['excluido_em']} · {item['motivo'] or 'sem motivo'}</small>",
                    unsafe_allow_html=True)
        if c2.button("Restaurar", icon=":material/restore_from_trash:", key=f"restaurar_lix_{item['chave']}",
                     use_container_width=True):
            ok, msg = restaurar_da_lixeira(item['chave'])
            if ok:
                st.session_state.pedidos = carregar_pedidos()
                registrar_alteracao("RESTAURAR", item['ID_Pedido'], "pedido_completo", "lixeira", item['Cliente'])
                sincronizar_automaticamente(operacao="restaurar")
                st.toast(msg, icon=":material/restore_from_trash:")
                st.rerun()
            st.error(msg)
    if st.button("Fechar lixeira", key="fechar_lixeira"):
        st.session_state['lixeira_aberta'] = False
        st.rerun()


def _secao_automacoes():
    """Painel único: aviso do Telegram, cópia no Sheets e agendador do Supabase."""
    from storage import estado_backup, estado_notificador, estado_agendador
    st.subheader("Automações")
    st.caption("Aviso do Telegram e cópia no Sheets rodam no GitHub, disparados de hora em hora "
               "pelo agendador do Supabase (passo a passo em docs/AGENDADOR.md).")
    st.markdown("**Aviso do Telegram**")
    estado = estado_notificador()
    if estado is None:
        st.info("Disponível com o banco (Supabase) ativo.")
    else:
        getattr(st, estado[0])(estado[1])
    st.markdown("**Cópia no Google Sheets**")
    nivel, mensagem = estado_backup(st.session_state.get('sync_automatico_habilitado', True))
    getattr(st, nivel)(mensagem)
    st.markdown("**Agendador do Supabase**")
    for nivel, mensagem in estado_agendador():
        getattr(st, nivel)(mensagem)


def render():
    """Renderiza a página de Manutenção."""
    cabecalho("Manutenção", "Backups, Google Sheets, Telegram e configurações.")

    t1, t2, t3, t4, t5, t6, t7, t8, t9 = st.tabs([":material/description: Logs", ":material/history: Histórico", ":material/save: Backups", ":material/cloud: Google Sheets", ":material/send: Telegram", ":material/settings: Config", ":material/database: Banco de dados", ":material/delete: Lixeira", ":material/monitor_heart: Automações"])

    with t7:
        _secao_banco()

    with t8:
        _secao_lixeira()

    with t9:
        _secao_automacoes()

    # ===== ABA 1: LOGS =====
    with t1:
        st.subheader("Logs de erro")
        if os.path.exists(ARQUIVO_LOG):
            with open(ARQUIVO_LOG, "r") as f:
                log = f.read()
            if log.strip():
                st.text_area("", log, height=300)
                if st.button("🗑️ Limpar Logs"):
                    with open(ARQUIVO_LOG, 'w') as f:
                        pass  # Apenas limpa o arquivo
                    st.success("✅ Logs limpos!")
                    st.rerun()
            else:
                st.success("✅ Sem erros registrados!")
        else:
            st.success("✅ Sem erros registrados!")

    # ===== ABA 2: HISTÓRICO =====
    with t2:
        st.subheader("Histórico de alterações")
        df_hist = None
        try:
            df_hist = carregar_historico()
        except Exception as e:
            logger.warning(f"Erro ao carregar histórico de alterações: {e}")
            st.info("Histórico indisponível no momento.")
        if df_hist is not None and not df_hist.empty:
            try:
                df_hist = df_hist.sort_values('Timestamp', ascending=False)
                busca = (st.text_input("Buscar", placeholder="Número do pedido, cliente ou campo",
                                       key="busca_alteracoes") or "").strip()
                exibido = _buscar_alteracoes(df_hist, busca) if busca else df_hist
                if exibido.empty:
                    st.info(f"Nenhuma alteração encontrada para “{busca}”.")
                else:
                    st.dataframe(exibido, use_container_width=True, hide_index=True)

                csv_hist = df_hist.to_csv(index=False).encode('utf-8')
                st.download_button("📥 Exportar Histórico", csv_hist, "historico.csv", "text/csv")

                if st.button("🗑️ Limpar Histórico"):
                    limpar_historico()
                    st.success("✅ Histórico limpo!")
                    st.rerun()
            except Exception as e:
                logger.warning(f"Erro ao carregar histórico de alterações: {e}")
                st.info("Histórico vazio ou corrompido.")
        elif df_hist is not None:
            st.info("Nenhuma alteração registrada ainda.")

    # ===== ABA 3: BACKUPS =====
    with t3:
        st.subheader("Backups locais")
        import banco
        if banco.ativo():
            st.info("Os pedidos estão no banco (Supabase). Os arquivos .bak abaixo são da época dos arquivos "
                    "locais e não alteram o banco; para restaurar, use a aba Google Sheets.")

        # Informações sobre backups
        st.info("📂 **Localização dos Backups:** Mesma pasta do sistema (arquivos .bak)")

        # Abas internas para organizar funcionalidades
        tab_lista, tab_restaurar, tab_limpar, tab_importar = st.tabs([
            ":material/list: Listar", ":material/restore: Restaurar", ":material/cleaning_services: Limpar", ":material/upload_file: Importar CSV"
        ])

        with tab_lista:
            st.markdown("### Backups disponíveis")

            df_backups = listar_backups()

            if not df_backups.empty:
                # Formata para exibição
                df_display = df_backups.copy()
                df_display['Data/Hora'] = df_display['Data/Hora'].dt.strftime('%d/%m/%Y %H:%M:%S')
                df_display['Tamanho'] = df_display['Tamanho_KB'].apply(lambda x: f"{x:.1f} KB")

                st.dataframe(
                    df_display[['Arquivo', 'Origem', 'Data/Hora', 'Tamanho']],
                    use_container_width=True,
                    hide_index=True
                )

                st.caption(f"**Total:** {len(df_backups)} backup(s) | **Espaço:** {df_backups['Tamanho_KB'].sum():.1f} KB")
            else:
                st.info("Nenhum backup encontrado.")

        with tab_restaurar:
            st.markdown("### Restaurar backup")
            st.warning("⚠️ **Atenção:** Restaurar um backup substituirá os dados atuais!")

            df_backups = listar_backups()

            if not df_backups.empty:
                # Agrupa por arquivo de origem
                origens = df_backups['Origem'].unique().tolist()

                origem_selecionada = st.selectbox(
                    "1️⃣ Selecione o arquivo a restaurar:",
                    origens,
                    key="restaurar_origem"
                )

                if origem_selecionada:
                    # Filtra backups da origem selecionada
                    backups_origem = df_backups[df_backups['Origem'] == origem_selecionada]

                    # Formata opções
                    opcoes_backup = {}
                    for _, row in backups_origem.iterrows():
                        label = f"{row['Data/Hora'].strftime('%d/%m/%Y %H:%M:%S')} ({row['Tamanho_KB']:.1f} KB)"
                        opcoes_backup[label] = row['Caminho']

                    backup_selecionado_label = st.selectbox(
                        "2️⃣ Selecione a versão:",
                        opcoes_backup.keys(),
                        key="restaurar_versao"
                    )

                    if backup_selecionado_label:
                        backup_caminho = opcoes_backup[backup_selecionado_label]

                        st.divider()

                        st.markdown("**Resumo da Restauração:**")
                        st.write(f"- **Arquivo:** {origem_selecionada}")
                        st.write(f"- **Versão:** {backup_selecionado_label}")
                        st.write("- **Ação:** Um backup de segurança do arquivo atual será criado antes da restauração")

                        confirmar = st.checkbox(
                            "✅ Confirmo que desejo restaurar este backup",
                            key="confirmar_restaurar"
                        )

                        if st.button(
                            "🔄 RESTAURAR BACKUP",
                            type="primary",
                            disabled=not confirmar,
                            use_container_width=True
                        ):
                            sucesso, msg = restaurar_backup(backup_caminho, origem_selecionada)

                            if sucesso:
                                st.success(msg)
                                st.info("💡 Clique em 'Recarregar Dados' na aba Config para aplicar as mudanças")

                                # Botão para recarregar
                                if st.button("🔄 Recarregar Dados Agora", use_container_width=True):
                                    st.session_state.pedidos = carregar_pedidos()
                                    st.session_state.clientes = carregar_clientes()
                                    st.toast("Dados recarregados!", icon="✅")
                                    st.rerun()
                            else:
                                st.error(msg)
            else:
                st.info("Nenhum backup disponível para restaurar.")

        with tab_limpar:
            st.markdown("### Limpar backups antigos")

            df_backups = listar_backups()

            if not df_backups.empty:
                st.write(f"**Backups atuais:** {len(df_backups)} arquivo(s)")

                dias = st.slider(
                    "Remover backups com mais de quantos dias?",
                    min_value=1,
                    max_value=90,
                    value=30,
                    help="Backups mais antigos que este período serão removidos"
                )

                # Calcula quantos seriam removidos
                limite = agora_brasil() - timedelta(days=dias)
                a_remover = df_backups[df_backups['Data/Hora'] < limite]

                st.info(f"📊 Serão removidos **{len(a_remover)}** backup(s) com mais de {dias} dia(s)")

                if len(a_remover) > 0:
                    st.dataframe(
                        a_remover[['Arquivo', 'Data/Hora', 'Tamanho_KB']],
                        use_container_width=True,
                        hide_index=True
                    )

                    confirmar_limpar = st.checkbox(
                        f"✅ Confirmo a remoção de {len(a_remover)} backup(s)",
                        key="confirmar_limpar"
                    )

                    if st.button(
                        "🧹 LIMPAR BACKUPS ANTIGOS",
                        type="primary",
                        disabled=not confirmar_limpar,
                        use_container_width=True
                    ):
                        sucesso, msg = limpar_backups_por_data(dias)
                        if sucesso:
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)
                else:
                    st.success("✅ Nenhum backup antigo para remover!")
            else:
                st.info("Nenhum backup encontrado.")

        with tab_importar:
            st.markdown("### Importar CSV externo")
            st.info("💡 Importe arquivos CSV de outras fontes para substituir os dados do sistema")

            destino = st.selectbox(
                "1️⃣ Selecione qual arquivo deseja substituir:",
                ["Pedidos", "Clientes", "Histórico"],
                key="importar_destino"
            )

            arquivo_upload = st.file_uploader(
                "2️⃣ Envie o arquivo CSV:",
                type="csv",
                key="importar_arquivo"
            )

            if arquivo_upload:
                try:
                    # Limite de tamanho: 5 MB
                    if getattr(arquivo_upload, 'size', 0) > 5 * 1024 * 1024:
                        st.error(f"❌ Arquivo muito grande ({arquivo_upload.size/1024/1024:.1f} MB). Limite: 5 MB.")
                        st.stop()

                    # Lê para preview
                    df_preview = pd.read_csv(arquivo_upload)
                    if len(df_preview) > 10_000:
                        st.error(f"❌ CSV com {len(df_preview):,} linhas excede o limite de 10.000.")
                        st.stop()

                    st.markdown("**📋 Preview do Arquivo:**")
                    st.write(f"- **Linhas:** {len(df_preview)}")
                    st.write(f"- **Colunas:** {', '.join(df_preview.columns.tolist())}")

                    st.dataframe(df_preview.head(10), use_container_width=True)

                    st.divider()

                    st.warning(f"⚠️ **Atenção:** O arquivo **{destino}** será substituído!")
                    st.info("✅ Um backup do arquivo atual será criado automaticamente")

                    confirmar_import = st.checkbox(
                        f"✅ Confirmo a importação de {len(df_preview)} registro(s)",
                        key="confirmar_importar"
                    )

                    if st.button(
                        "📤 IMPORTAR CSV",
                        type="primary",
                        disabled=not confirmar_import,
                        use_container_width=True
                    ):
                        # Reseta o ponteiro do arquivo
                        arquivo_upload.seek(0)

                        sucesso, msg, df_importado = importar_csv_externo(arquivo_upload, destino)

                        if sucesso:
                            st.success(msg)
                            st.info("💡 Clique em 'Recarregar Dados' para aplicar as mudanças")

                            # Botão para recarregar
                            if st.button("🔄 Recarregar Dados Agora", use_container_width=True, key="reload_import"):
                                st.session_state.pedidos = carregar_pedidos()
                                st.session_state.clientes = carregar_clientes()
                                st.toast("Dados recarregados!", icon="✅")
                                st.rerun()
                        else:
                            st.error(msg)

                except Exception as e:
                    st.error(f"❌ Erro ao ler arquivo: {e}")

    # ===== ABA 4: GOOGLE SHEETS =====
    with t4:
        st.subheader("Google Sheets")

        st.info("""
        💡 **Por que usar Google Sheets?**
        - ✅ Seus dados ficam seguros na nuvem do Google
        - ✅ Não perde dados quando o Streamlit reinicia
        - ✅ Backup automático do Google (30 dias de histórico)
        - ✅ Acesse e edite dados direto no Google Sheets
        - ✅ Gratuito e confiável
        """)

        # Verifica status
        status_ok, status_msg = verificar_status_sheets()

        if status_ok:
            st.success(status_msg)
        else:
            st.warning(status_msg)

        st.divider()

        # Abas de funcionalidades
        tab_sync, tab_manual, tab_config = st.tabs([":material/sync: Sincronização", ":material/upload: Manual", ":material/settings: Configurar"])

        with tab_sync:
            st.markdown("### Sincronização com a nuvem")

            if not status_ok:
                st.error("❌ Configure as credenciais primeiro na aba '⚙️ Configurar'")
            else:
                st.info("""
                💡 **Recomendação:** Use apenas **Enviar para Sheets** para fazer backup.

                ⚠️ **Evite usar "Baixar" ou "Ambos"** para não perder dados locais.
                """)

                col1, col2 = st.columns(2)

                with col1:
                    if st.button("📤 Enviar para Sheets (Backup)", use_container_width=True, type="primary"):
                        with st.spinner("Enviando dados..."):
                            sucesso, msg = sincronizar_com_sheets(modo="enviar")
                            if sucesso:
                                st.toast("Backup realizado com sucesso!", icon="☁️")
                                st.success(msg)
                            else:
                                st.error(msg)

                with col2:
                    import banco
                    from storage import copia_sheets_do_banco
                    modo_banco = banco.ativo()
                    igual, data_copia = copia_sheets_do_banco() if modo_banco else (False, None)
                    if st.button("📥 Baixar do Sheets ⚠️", use_container_width=True, key='preparar_restore'):
                        st.session_state['confirmar_restore_sheets'] = True
                    if st.session_state.get('confirmar_restore_sheets', False) and modo_banco and igual:
                        st.info(f"A cópia no Sheets ({data_copia}) é igual ao banco: não há o que restaurar.")
                        if st.button('Fechar', key='cancelar_restore'):
                            st.session_state['confirmar_restore_sheets'] = False
                            st.rerun()
                    elif st.session_state.get('confirmar_restore_sheets', False):
                        if modo_banco:
                            # O banco é a base principal; a cópia no Sheets pode estar até 1 h atrás.
                            st.error(f"**Isto substitui os pedidos do banco pela cópia do Sheets de "
                                     f"{data_copia or 'data desconhecida'}.** Tudo o que foi criado ou alterado "
                                     "depois disso será perdido. Use só se o banco estiver com dados errados.")
                            rotulo = f"Entendo que as alterações depois de {data_copia or 'a cópia'} serão perdidas"
                        else:
                            st.warning("⚠️ **ATENÇÃO:** Isso substituirá seus dados locais!")
                            rotulo = "Confirmo que quero sobrescrever dados locais"
                        confirmar_download = st.checkbox(rotulo, key='aceitar_restore')

                        if st.button("✅ CONFIRMAR DOWNLOAD", disabled=not confirmar_download, key='confirmar_restore_exec'):
                            with st.spinner("Baixando dados..."):
                                sucesso, msg = sincronizar_com_sheets(modo="receber")
                                if sucesso:
                                    st.session_state['confirmar_restore_sheets'] = False
                                    st.toast("Dados restaurados do Google Sheets!", icon="☁️")
                                    st.success(msg)
                                    st.rerun()
                                else:
                                    st.error(msg)
                        if st.button('Cancelar restauração', key='cancelar_restore'):
                            st.session_state['confirmar_restore_sheets'] = False
                            st.rerun()

                st.divider()

                st.markdown("**💡 Quando usar:**")
                st.write("- **📤 Enviar:** Após fazer mudanças importantes (RECOMENDADO)")
                st.write("- **📥 Baixar:** Apenas para restaurar em caso de problema local")

        with tab_manual:
            st.markdown("### Operações manuais")

            if not status_ok:
                st.error("❌ Configure as credenciais primeiro")
            else:
                st.info('Envio e recuperação usam um conjunto completo: pedidos, clientes e preço base.')
                if st.button('Enviar conjunto completo', key='enviar_completo_avancado'):
                    ok, msg = sincronizar_com_sheets('enviar')
                    (st.success if ok else st.error)(msg)
                st.caption('Para recuperar, use a opção de restauração acima. Ela valida todas as fontes antes de gravar.')

        with tab_config:
            st.markdown("### Configuração")

            st.markdown("""
            **📋 Passo a Passo para Configurar:**

            1. **Criar Projeto no Google Cloud**
            2. **Ativar APIs necessárias**
            3. **Criar Service Account**
            4. **Baixar credenciais JSON**
            5. **Adicionar credenciais no Streamlit Secrets**

            👉 **Tutorial completo será fornecido após o commit!**
            """)

            st.divider()

            st.markdown("**🔍 Status Atual:**")

            if GSPREAD_AVAILABLE:
                st.success("✅ Biblioteca gspread instalada")
            else:
                st.error("❌ Biblioteca gspread não instalada")
                st.code("pip install gspread google-auth")

            if "gcp_service_account" in st.secrets:
                st.success("✅ Credenciais configuradas")

                # Mostra informações (sem expor dados sensíveis)
                try:
                    creds = dict(st.secrets["gcp_service_account"])
                    st.write(f"- **Project ID:** {creds.get('project_id', 'N/A')}")
                    st.write(f"- **Client Email:** {creds.get('client_email', 'N/A')}")
                except Exception as e:
                    logger.debug(f"Erro ao exibir detalhes das credenciais: {e}")
            else:
                st.warning("⚠️ Credenciais não configuradas")
                st.info("Adicione as credenciais em `.streamlit/secrets.toml`")

            st.divider()

            # Link para a planilha
            if status_ok:
                try:
                    client = conectar_google_sheets()
                    if client:
                        spreadsheet = obter_ou_criar_planilha(client)
                        if spreadsheet:
                            st.markdown("**📊 Sua Planilha:**")
                            st.markdown(f"[🔗 Abrir no Google Sheets](https://docs.google.com/spreadsheets/d/{spreadsheet.id})")
                except Exception as e:
                    logger.debug(f"Erro ao exibir link da planilha: {e}")

    # ===== ABA 5: TELEGRAM =====
    with t5:
        st.subheader("Telegram")

        # Helpers
        def _telegram_secrets():
            """Retorna (token, chat_id) dos secrets ou (None, None)."""
            try:
                tok = st.secrets.get("TELEGRAM_BOT_TOKEN") or st.secrets.get("telegram", {}).get("bot_token")
                cid = st.secrets.get("TELEGRAM_CHAT_ID") or st.secrets.get("telegram", {}).get("chat_id")
                return (tok or "").strip(), (cid or "").strip()
            except Exception:
                return "", ""

        def _enviar_telegram(token: str, chat_id: str, texto: str) -> tuple[bool, str]:
            from telegram_envio import enviar_mensagem
            try:
                enviar_mensagem(token, chat_id, texto)
                return True, 'Todas as partes foram confirmadas pelo Telegram.'
            except Exception as e:
                return False, str(e)

        tok, cid = _telegram_secrets()
        telegram_ok = bool(tok and cid)

        st.info("""
        💡 **Para que serve?**
        - ✅ Teste a conexão com o seu bot Telegram
        - ✅ Envie a lista de pedidos manualmente (sem esperar o cron do GitHub Actions)
        - ✅ Dispare notificações para hoje ou amanhã com um clique
        """)

        st.divider()

        # Status
        st.markdown("**🔍 Status da Configuração:**")

        if telegram_ok:
            st.success("✅ TELEGRAM_BOT_TOKEN — configurado")
            st.success(f"✅ TELEGRAM_CHAT_ID — {cid}")
        else:
            if not tok:
                st.error("❌ TELEGRAM_BOT_TOKEN não encontrado nos secrets")
            if not cid:
                st.error("❌ TELEGRAM_CHAT_ID não encontrado nos secrets")

            st.divider()
            st.markdown("### Como configurar")
            st.markdown("""
            Adicione as linhas abaixo no arquivo `.streamlit/secrets.toml` do seu projeto:

            ```toml
            TELEGRAM_BOT_TOKEN = "123456789:ABCdefGHIjklMNOpqrSTUvwxYZ"
            TELEGRAM_CHAT_ID   = "-1001234567890"
            ```

            **Onde obter esses valores:**
            1. **Bot Token:** Fale com [@BotFather](https://t.me/BotFather) no Telegram → `/newbot` → copie o token
            2. **Chat ID:** Adicione o bot ao grupo/canal → use [@userinfobot](https://t.me/userinfobot) para obter o ID

            > Se estiver no Streamlit Cloud, adicione em **App settings → Secrets**.
            """)

        if telegram_ok:
            st.divider()
            tab_notif, tab_teste, tab_horario = st.tabs([":material/send: Enviar aviso", ":material/science: Testar conexão", ":material/schedule: Horário automático"])

            with tab_teste:
                st.markdown("### Teste de conexão")
                msg_teste = st.text_input(
                    "Mensagem de teste:",
                    value="🍛 Cantinho do Caruru — teste de conexão Telegram ✅",
                    key="telegram_msg_teste"
                )
                if st.button("📤 Enviar Mensagem de Teste", use_container_width=True):
                    with st.spinner("Enviando..."):
                        ok, msg = _enviar_telegram(tok, cid, msg_teste)
                    if ok:
                        st.success(f"✅ {msg}")
                        st.toast("Mensagem enviada!", icon="📱")
                    else:
                        st.error(f"❌ {msg}")

            with tab_horario:
                st.markdown("### Horário do aviso automático")
                st.info(
                    "Define a partir de que horário (Brasília) sai o resumo dos pedidos do dia seguinte.\n\n"
                    "O sistema verifica a cada hora entre **04:00 e 12:00 (Brasília)** e envia uma vez por dia, "
                    "na primeira verificação depois do horário escolhido em que houver pedidos para amanhã."
                )
                from storage import estado_notificador
                _estado_tg = estado_notificador()
                if _estado_tg:
                    getattr(st, _estado_tg[0])(_estado_tg[1])
                    if _estado_tg[0] != 'success':
                        st.caption("O disparo de hora em hora vem do agendador do Supabase "
                                   "(passo a passo em docs/AGENDADOR.md no GitHub).")

                status_ok_sheets, _ = verificar_status_sheets()
                if not status_ok_sheets:
                    st.warning("⚠️ Configure o Google Sheets primeiro — o horário é salvo lá.")
                else:
                    client_sheets = conectar_google_sheets()
                    if client_sheets:
                        hora_salva = ler_hora_notificacao(client_sheets)

                        horas_disponiveis = list(range(4, 13))  # 4h a 12h Brasília
                        idx_atual = horas_disponiveis.index(hora_salva) if hora_salva in horas_disponiveis else 3

                        hora_nova = st.selectbox(
                            "Horário de envio (Brasília):",
                            options=horas_disponiveis,
                            format_func=lambda h: f"{h:02d}:00",
                            index=idx_atual,
                            key="telegram_hora_notif",
                        )

                        st.caption(f"Configuração atual: **{hora_salva:02d}:00 (Brasília)**")

                        if st.button("💾 Salvar Horário", type="primary", use_container_width=True, key="btn_salvar_horario"):
                            ok_h, msg_h = salvar_hora_notificacao(client_sheets, hora_nova)
                            if ok_h:
                                st.success(msg_h)
                                st.toast(f"⏰ Notificações agendadas para {hora_nova:02d}:00 Brasília", icon="⏰")
                            else:
                                st.error(msg_h)
                    else:
                        st.error("❌ Não foi possível conectar ao Google Sheets")

            with tab_notif:
                st.markdown("### Enviar aviso de pedidos")

                hoje = hoje_brasil()
                amanha = hoje + timedelta(days=1)

                if "telegram_data_escolha" not in st.session_state:
                    st.session_state["telegram_data_escolha"] = amanha

                def _set_telegram_hoje():
                    st.session_state["telegram_data_escolha"] = hoje_brasil()

                def _set_telegram_amanha():
                    st.session_state["telegram_data_escolha"] = hoje_brasil() + timedelta(days=1)

                data_alvo = st.date_input(
                    "📅 Pedidos de qual data?",
                    format="DD/MM/YYYY",
                    key="telegram_data_escolha",
                    help="Selecione a data dos pedidos que deseja enviar. Por padrão, mostra os pedidos de amanhã."
                )

                col_h, col_a = st.columns(2)
                with col_h:
                    st.button(
                        "📍 Hoje",
                        use_container_width=True,
                        key="btn_telegram_hoje",
                        on_click=_set_telegram_hoje,
                    )
                with col_a:
                    st.button(
                        "➡️ Amanhã",
                        use_container_width=True,
                        key="btn_telegram_amanha",
                        on_click=_set_telegram_amanha,
                    )

                with st.expander("🔍 Diagnóstico da notificação automática"):
                    hora_atual_br = agora_brasil().hour
                    hora_atual_str = agora_brasil().strftime("%H:%M")
                    hoje_iso_diag = agora_brasil().date().isoformat()
                    status_sheets_diag, _ = verificar_status_sheets()
                    hora_notif_diag = 7
                    df_sheets_diag = None
                    ultima_envio_diag = ""
                    client_diag = None

                    if status_sheets_diag:
                        client_diag = conectar_google_sheets()
                        if client_diag:
                            hora_notif_diag = ler_hora_notificacao(client_diag)
                            ultima_envio_diag = ler_ultima_data_envio(client_diag)
                            df_sheets_diag, _ = carregar_do_sheets(client_diag, "Pedidos")

                    col_d1, col_d2 = st.columns(2)
                    with col_d1:
                        st.metric("⏰ Janela a partir de", f"{hora_notif_diag:02d}:00 Brasília")
                    with col_d2:
                        st.metric("🕐 Hora atual", f"{hora_atual_str} Brasília")

                    if ultima_envio_diag == hoje_iso_diag:
                        st.success(
                            f"✅ Notificação de hoje ({hoje_iso_diag}) já foi enviada. "
                            "Próximos runs do cron pularão até amanhã."
                        )
                        if st.button(
                            "🔁 Resetar registro de envio de hoje",
                            key="btn_reset_envio",
                            help="Limpa o registro para o próximo cron tentar enviar novamente hoje.",
                        ):
                            if client_diag:
                                ok_r, msg_r = resetar_ultima_data_envio(client_diag)
                                if ok_r:
                                    st.success(msg_r)
                                    st.rerun()
                                else:
                                    st.error(msg_r)
                    elif hora_atual_br >= hora_notif_diag:
                        st.success(
                            f"✅ Estamos na janela de envio ({hora_atual_br:02d}h ≥ "
                            f"{hora_notif_diag:02d}h) — o próximo cron enviará se houver pedidos."
                        )
                    else:
                        st.info(
                            f"⏳ Janela começa às {hora_notif_diag:02d}:00 Brasília "
                            f"(faltam {hora_notif_diag - hora_atual_br}h)."
                        )

                    st.caption(f"📝 Última notificação enviada: **{ultima_envio_diag or '(nunca)'}**")

                    st.markdown(f"**📦 Pedidos para {data_alvo.strftime('%d/%m/%Y')} no Google Sheets:**")
                    if not status_sheets_diag:
                        st.warning("⚠️ Google Sheets não conectado — não é possível verificar.")
                    elif df_sheets_diag is None:
                        st.error("❌ Falha ao conectar ao Sheets.")
                    elif df_sheets_diag.empty:
                        st.warning("⚠️ Sheets está vazio — sincronize os dados primeiro.")
                    else:
                        try:
                            df_diag = df_sheets_diag[df_sheets_diag["Data"] == data_alvo]
                            df_diag = df_diag[~df_diag["Status"].str.contains("Entregue|Cancelado", na=False)]
                            if df_diag.empty:
                                st.warning(
                                    f"⚠️ Nenhum pedido encontrado no Sheets para "
                                    f"{data_alvo.strftime('%d/%m/%Y')} — o cron **não enviará** mensagem."
                                )
                            else:
                                st.success(
                                    f"✅ {len(df_diag)} pedido(s) no Sheets para esta data "
                                    f"— o cron enviará normalmente."
                                )
                                for _, r in df_diag.iterrows():
                                    nome = str(r.get("Cliente", "?")).strip().title()
                                    st.caption(f"→ {nome}")
                        except Exception as _e:
                            st.error(f"Erro ao filtrar pedidos do Sheets: {_e}")

                    st.markdown(
                        "🔗 [Ver histórico de execuções no GitHub Actions]"
                        "(https://github.com/radbrse/caruru/actions/workflows/notificar_pedidos.yml)"
                    )

                df = st.session_state.pedidos
                if df.empty:
                    st.warning("Nenhum pedido carregado.")
                else:
                    try:
                        df_filtrado = df[df["Data"] == data_alvo]
                        df_filtrado = df_filtrado[~df_filtrado["Status"].str.contains("Entregue|Cancelado", na=False)]
                    except Exception:
                        df_filtrado = pd.DataFrame()

                    st.info(f"📦 {len(df_filtrado)} pedido(s) para {data_alvo.strftime('%d/%m/%Y')}")

                    # Usa a MESMA função do notificador.py — o preview reflete
                    # exatamente a mensagem que será enviada (sem duplicação de lógica).
                    pedidos_lista = df_filtrado.to_dict("records")
                    preview = formatar_mensagem(pedidos_lista, data_alvo, rotulo_data="Pedidos")

                    with st.expander("👁️ Preview da mensagem", expanded=True):
                        st.text(preview)

                    if st.button("📤 Enviar para Telegram", type="primary", use_container_width=True):
                        with st.spinner("Enviando..."):
                            ok, msg = _enviar_telegram(tok, cid, preview)
                        if ok:
                            st.success("✅ Notificação enviada com sucesso!")
                            st.toast("Notificação enviada!", icon="📱")
                        else:
                            st.error(f"❌ {msg}")

    # ===== ABA 6: CONFIGURAÇÕES =====
    with t6:
        st.subheader("Configurações")

        st.write("**Informações do Sistema:**")
        st.write(f"- Versão: {VERSAO}")
        st.write(f"- Pedidos cadastrados: {len(st.session_state.pedidos)}")
        st.write(f"- Clientes cadastrados: {len(st.session_state.clientes)}")
        st.write(f"- Chave PIX: {CHAVE_PIX}")

        st.divider()

        # Seção de alteração de preço base
        st.write("### 💰 Preço Base dos Produtos")

        preco_atual = obter_preco_base()
        st.info(f"**Preço base atual:** R$ {preco_atual:.2f}")

        st.markdown("""
        💡 **Dica:** Altere o preço base quando necessário. Todos os pedidos novos usarão o novo preço.
        Pedidos já criados manterão o valor calculado no momento da criação.
        """)

        col_preco1, col_preco2 = st.columns([3, 1])

        with col_preco1:
            novo_preco = st.number_input(
                "Novo preço base (R$)",
                min_value=0.01,
                max_value=1000.0,
                value=preco_atual,
                step=5.0,
                format="%.2f",
                key="input_novo_preco"
            )

        with col_preco2:
            st.write("")  # Espaçamento
            st.write("")  # Espaçamento
            if st.button("💾 Salvar Preço", use_container_width=True, type="primary"):
                if abs(novo_preco - preco_atual) < 0.01:
                    st.warning("⚠️ O preço não foi alterado")
                else:
                    sucesso, mensagem = atualizar_preco_base(novo_preco)
                    if sucesso:
                        st.success(mensagem)
                        st.toast(f"💰 Preço atualizado para R$ {novo_preco:.2f}", icon="💰")
                        time_module.sleep(1)
                        st.rerun()
                    else:
                        st.error(mensagem)

        st.divider()

        st.write("**Arquivos:**")
        arquivos = [ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES, ARQUIVO_HISTORICO, ARQUIVO_LOG]
        for arq in arquivos:
            if os.path.exists(arq):
                tamanho = os.path.getsize(arq) / 1024
                st.write(f"- ✅ {arq} ({tamanho:.1f} KB)")
            else:
                st.write(f"- ❌ {arq} (não existe)")

        st.divider()

        if st.button("🔄 Recarregar Dados", use_container_width=True):
            st.session_state.pedidos = carregar_pedidos()
            st.session_state.clientes = carregar_clientes()
            st.success("✅ Dados recarregados!")
            st.rerun()


def _secao_banco():
    """Estado do Supabase e migração única (CSV + Sheets -> banco)."""
    import banco
    from database import migrar_para_banco
    from storage import estado_backup
    st.subheader("Banco de dados (Supabase)")
    info = banco.status()
    if not info["configurado"]:
        st.info("Banco não configurado. Os pedidos ficam nos arquivos do servidor, com cópia no Google Sheets.")
        st.caption("Para ativar, adicione a seção [supabase] com db_url nos Secrets do app "
                   "(Manage app → Settings → Secrets) e recarregue a página.")
        return
    if not info.get("conectado"):
        st.error(f"Não foi possível conectar ao banco: {info.get('erro')}")
        st.caption("Confira o endereço em [supabase] db_url (pooler, com a senha do banco) e se o projeto não está pausado.")
        if st.button("Tentar de novo", key="banco_tentar"):
            banco.resetar()
            st.rerun()
        return
    if info["migrado"]:
        st.success(f"Banco em uso: {info['pedidos']} pedidos e {info['clientes']} clientes.", icon=":material/database:")
        nivel, mensagem = estado_backup()
        getattr(st, nivel)(mensagem)
        st.caption("Cada alteração grava direto no banco. A cópia no Google Sheets roda de hora em hora "
                   "(GitHub Actions) e pelo botão \"Confirmar backup agora\" na barra lateral.")
        if st.session_state.get("resumo_migracao"):
            st.info(st.session_state.pop("resumo_migracao"))
        return

    n_p, n_c = len(st.session_state.pedidos), len(st.session_state.clientes)
    st.warning("Banco conectado, mas ainda vazio. Até a migração, o app continua usando os arquivos e o Sheets.")
    st.markdown(f"A migração copia **{n_p} pedidos**, **{n_c} clientes**, o preço base e o histórico de alterações, "
                "confere tudo por releitura e só então passa a usar o banco.")
    st.caption("Os arquivos atuais não são apagados. Se algo falhar, nada muda e o app segue como está.")
    confirmar = st.checkbox(f"Conferi: {n_p} pedidos e {n_c} clientes. Quero migrar agora.", key="banco_confirmar")
    if st.button("Migrar para o banco", type="primary", disabled=not confirmar, key="banco_migrar"):
        with st.spinner("Copiando e conferindo os dados..."):
            ok, msg = migrar_para_banco()
        if not ok:
            st.error(msg)
            return
        st.session_state.pedidos = carregar_pedidos()
        st.session_state.clientes = carregar_clientes()
        with st.spinner("Fazendo a primeira cópia no Sheets..."):
            ok_sheets, msg_sheets = sincronizar_com_sheets("enviar")
        if not ok_sheets:
            msg += f" A cópia no Sheets falhou ({msg_sheets}); ela será refeita na próxima hora."
        st.session_state["resumo_migracao"] = msg
        st.rerun()
