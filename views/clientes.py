import streamlit as st

from ui import cabecalho, zebra, paginar, mostrar_mais
import pandas as pd

from utils import limpar_telefone, formatar_telefone, validar_telefone, safe_html
from database import salvar_clientes, carregar_clientes, carregar_pedidos, registrar_alteracao
from pedidos import sincronizar_dados_cliente, sincronizar_contatos_pedidos
from pdf import gerar_lista_clientes_pdf
from sheets import sincronizar_automaticamente
from storage import transacional
from database import restaurar_conjunto
from config import carregar_config
from integridade import nome_busca


# ==============================================================================
# OPERAÇÕES RESILIENTES (mesma lógica que as antigas abas Lista/Excluir)
# ==============================================================================
CLIENTE_ALTERADO = ('Este cliente foi alterado em outro aparelho enquanto você editava. '
                    'Nada foi gravado; abra a edição de novo para ver os dados atuais.')


def _dados_cliente(row):
    """Contato e observações normalizados, para saber se o cadastro mudou."""
    contato = row.get('Contato', '')
    obs = row.get('Observacoes', '')
    contato = '' if contato is None or pd.isna(contato) else limpar_telefone(str(contato))
    obs = '' if obs is None or pd.isna(obs) else str(obs).strip()
    return contato, obs


@transacional
def _salvar_edicao_cliente(nome_antigo, nome_novo, contato_novo, obs_nova, original=None):
    """Grava a edição. `original` = (contato, obs) quando o formulário abriu:
    se outro aparelho mudou o cadastro nesse meio-tempo, nada é gravado."""
    nome_antigo, nome_novo = str(nome_antigo).strip(), (nome_novo or '').strip()
    if not nome_novo:
        return False, [('error', 'Nome é obrigatório.')]
    clientes, pedidos = carregar_clientes(), carregar_pedidos()
    mask = clientes.Nome.str.strip() == nome_antigo
    if not mask.any():
        return False, [('error', 'Cliente não encontrado. Recarregue os dados.')]
    if original is not None and _dados_cliente(clientes[mask].iloc[0]) != tuple(original):
        return False, [('warning', CLIENTE_ALTERADO)]
    if nome_novo.lower() != nome_antigo.lower() and nome_novo.lower() in clientes.loc[~mask, 'Nome'].str.strip().str.lower().tolist():
        return False, [('warning', 'Já existe um cliente com esse nome.')]
    clientes.loc[mask, ['Nome', 'Contato', 'Observacoes']] = [nome_novo, limpar_telefone(contato_novo), (obs_nova or '').strip()]
    mask_p = pedidos.Cliente == nome_antigo
    pedidos.loc[mask_p, ['Cliente', 'Contato']] = [nome_novo, limpar_telefone(contato_novo)]
    ok, msg = restaurar_conjunto(pedidos, clientes, carregar_config())
    if not ok:
        return False, [('error', msg)]
    st.session_state.pedidos, st.session_state.clientes = carregar_pedidos(), carregar_clientes()
    registrar_alteracao('EDITAR_CLIENTE', 0, 'Nome/Contato', nome_antigo, nome_novo)
    sincronizar_automaticamente('editar_cliente')
    return True, [('success', 'Cliente e pedidos atualizados.')]


@transacional
def _excluir_cliente(nome):
    """Exclui um cliente com a mesma trava da antiga aba Excluir.

    Bloqueia se houver pedido(s) ativo(s) (não entregue). Retorna (sucesso, msg).
    """
    nome = str(nome).strip()
    pedidos = carregar_pedidos()
    pedidos_cliente = pedidos[pedidos['Cliente'] == nome]
    if not pedidos_cliente.empty:
        ativos = pedidos_cliente[pedidos_cliente['Status'] != "✅ Entregue"]
        if not ativos.empty:
            return False, f"🚫 '{nome}' tem {len(ativos)} pedido(s) ativo(s). Não é possível excluir."

    clientes = carregar_clientes()
    df_atualizado = clientes[clientes['Nome'] != nome]
    if not salvar_clientes(df_atualizado):
        return False, "❌ Não foi possível excluir. Tente novamente."

    registrar_alteracao("EXCLUIR", "CLIENTE", "Nome", nome, "")
    st.session_state.clientes = carregar_clientes()
    sincronizar_automaticamente(operacao="excluir_cliente")
    return True, f"🗑️ Cliente '{nome}' excluído!"


# ==============================================================================
# PÁGINA
# ==============================================================================
def render():
    cabecalho("Clientes", "Cadastro e contatos da sua base.")

    col_form, col_base = st.columns([1.2, 1], gap="large")

    # ── Coluna esquerda: formulário de cadastro ──────────────────────────────
    with col_form:
        st.markdown("### Novo cliente")
        with st.form("cli_form", clear_on_submit=True):
            n = st.text_input("Nome*", placeholder="Ex: João Silva")
            z = st.text_input("WhatsApp", placeholder="79 99999-9999")
            o = st.text_area("Observações", placeholder="Ex: cliente VIP, prefere entrega à tarde...")

            if st.form_submit_button("Cadastrar cliente", use_container_width=True, type="primary"):
                if not n.strip():
                    st.error("❌ Nome é obrigatório!")
                else:
                    nomes = st.session_state.clientes['Nome'].str.lower().str.strip().tolist()
                    if n.lower().strip() in nomes:
                        st.warning(f"⚠️ Cliente '{n}' já cadastrado!")
                    else:
                        tel_limpo, msg_tel = validar_telefone(z)
                        if msg_tel:
                            st.warning(msg_tel)

                        ok, mensagem, _ = sincronizar_dados_cliente(n.strip(), tel_limpo, observacoes=o.strip())
                        if not ok:
                            st.error(mensagem)
                        else:
                            st.toast(f"Cliente '{n}' cadastrado!", icon="✅")
                            st.rerun()

        # Ferramentas secundárias (antes na aba Lista): exportar / importar / sincronizar
        with st.expander("🔧 Importar · Exportar · Sincronizar", expanded=False):
            cexp1, cexp2 = st.columns(2)
            with cexp1:
                if st.button("📄 Exportar PDF", use_container_width=True, key="btn_exportar_pdf_clientes"):
                    pdf = gerar_lista_clientes_pdf(st.session_state.clientes)
                    if pdf:
                        st.download_button("⬇️ Baixar PDF", pdf, "Clientes.pdf", "application/pdf", key="btn_download_pdf_clientes")
            with cexp2:
                csv = st.session_state.clientes.to_csv(index=False).encode('utf-8')
                st.download_button("📊 Exportar CSV", csv, "clientes.csv", "text/csv", use_container_width=True)

            st.markdown("---")
            st.caption("Atualize todos os pedidos com os telefones mais recentes do cadastro.")
            if st.button("🔄 Sincronizar telefones nos pedidos", use_container_width=True, type="secondary", key="btn_sincronizar_contatos"):
                atualizados, total_clientes = sincronizar_contatos_pedidos()
                if atualizados:
                    st.success(f"✅ {atualizados} pedido(s) atualizado(s) com base em {total_clientes} cliente(s).")
                else:
                    st.info("Nenhum pedido precisava de atualização no telefone.")

            st.markdown("---")
            up_c = st.file_uploader("Importar CSV de clientes", type="csv", key="rest_cli")
            if up_c and st.button("⚠️ Importar (substitui a base)", key="btn_importar_clientes_csv"):
                try:
                    df_c = pd.read_csv(up_c, dtype=str, keep_default_na=False)
                    colunas_esperadas = ["Nome", "Contato", "Observacoes"]
                    colunas_faltantes = set(colunas_esperadas) - set(df_c.columns.tolist())
                    if colunas_faltantes:
                        st.error(f"❌ CSV inválido! Colunas obrigatórias faltando: {', '.join(sorted(colunas_faltantes))}")
                    else:
                        df_c = df_c[colunas_esperadas]
                        if not salvar_clientes(df_c, substituir=True):
                            st.error("❌ ERRO: Não foi possível importar os clientes. Tente novamente.")
                        else:
                            st.session_state.clientes = carregar_clientes()
                            sincronizar_automaticamente(operacao="importar_clientes")
                            st.toast("Clientes importados!", icon="✅")
                            st.rerun()
                except Exception as e:
                    st.error(f"Erro: {e}")

    # ── Coluna direita: base de clientes com avatares + editar/excluir ───────
    with col_base:
        df_cli = st.session_state.clientes
        # Mesma regra do cadastro automático: "Joao" no pedido conta como "João" cadastrado.
        cadastrados = set(df_cli['Nome'].map(nome_busca))
        pedidos = st.session_state.pedidos
        faltantes = pedidos[~pedidos.Cliente.map(nome_busca).isin(cadastrados)]
        nomes = sorted({n.strip() for n in faltantes.Cliente if n.strip()})
        if nomes:
            with st.expander(f'Clientes em pedidos sem cadastro ({len(nomes)})'):
                escolhido = st.selectbox('Conferir nome do pedido', nomes)
                contatos = faltantes.loc[faltantes.Cliente.str.strip() == escolhido, 'Contato']
                telefone = st.selectbox('Contato para o cadastro', list(dict.fromkeys(contatos)) or [''])
                if st.button('Criar somente o cadastro'):
                    ok, mensagem, _ = sincronizar_dados_cliente(escolhido, telefone)
                    if ok:
                        st.rerun()
                    st.error(mensagem)
        total = len(df_cli) if df_cli is not None else 0
        st.markdown(f"### Base de clientes <span class='cli-total'>{total}</span>", unsafe_allow_html=True)

        if total == 0:
            st.info("Nenhum cliente cadastrado ainda.")
            return

        busca_base = st.text_input(
            "Buscar cliente", key="busca_base_clientes",
            placeholder="Buscar cliente (acentos não importam)", label_visibility="collapsed"
        )

        # ── Painel inline de EDIÇÃO ──────────────────────────────────────────
        if st.session_state.get('cli_editando'):
            nome_ed = st.session_state['cli_editando']
            m = df_cli[df_cli['Nome'].astype(str).str.strip() == str(nome_ed).strip()]
            if m.empty:
                st.session_state.pop('cli_editando', None)
            else:
                row = m.iloc[0]
                with st.container(border=True):
                    st.markdown(f"**Editar {safe_html(str(nome_ed))}**")
                    with st.form("form_edit_cli_inline"):
                        e_nome = st.text_input("Nome*", value=str(row['Nome']))
                        e_tel = st.text_input("WhatsApp", value=str(row['Contato']) if pd.notna(row['Contato']) else "")
                        e_obs = st.text_area("Observações", value=str(row.get('Observacoes', '')) if pd.notna(row.get('Observacoes', '')) else "")
                        c_sv, c_cc = st.columns(2)
                        with c_sv:
                            salvar_ed = st.form_submit_button("Salvar", icon=":material/save:", type="primary", use_container_width=True)
                        with c_cc:
                            cancelar_ed = st.form_submit_button("Cancelar", use_container_width=True)

                    if salvar_ed:
                        ok, msgs = _salvar_edicao_cliente(nome_ed, e_nome, e_tel, e_obs,
                                                          original=st.session_state.get('cli_editando_original'))
                        for tipo, texto in msgs:
                            getattr(st, tipo, st.write)(texto)
                        if ok:
                            st.session_state.pop('cli_editando', None)
                            st.session_state.pop('cli_editando_original', None)
                            st.rerun()
                        elif ('warning', CLIENTE_ALTERADO) in msgs:
                            # O formulário ainda mostra os dados antigos: fecha para reabrir com os atuais.
                            st.session_state.pop('cli_editando', None)
                            st.session_state.pop('cli_editando_original', None)
                    if cancelar_ed:
                        st.session_state.pop('cli_editando', None)
                        st.session_state.pop('cli_editando_original', None)
                        st.rerun()

        # ── Painel inline de EXCLUSÃO ────────────────────────────────────────
        if st.session_state.get('cli_excluindo'):
            nome_ex = st.session_state['cli_excluindo']
            pedidos_cliente = st.session_state.pedidos[st.session_state.pedidos['Cliente'] == nome_ex]
            ativos = pedidos_cliente[pedidos_cliente['Status'] != "✅ Entregue"] if not pedidos_cliente.empty else pd.DataFrame()
            with st.container(border=True):
                if not ativos.empty:
                    st.error(f"🚫 '{nome_ex}' tem {len(ativos)} pedido(s) ativo(s) (não entregue). Não é possível excluir.")
                    st.caption("Finalize ou exclua os pedidos ativos antes de remover o cliente.")
                    if st.button("Fechar", key="fechar_excl_cli", use_container_width=True):
                        st.session_state.pop('cli_excluindo', None)
                        st.rerun()
                else:
                    if not pedidos_cliente.empty:
                        st.warning(f"⚠️ '{nome_ex}' tem {len(pedidos_cliente)} pedido(s) entregue(s) no histórico.")
                    st.markdown(f"Excluir **{safe_html(str(nome_ex))}**? Esta ação não pode ser desfeita.")
                    c_ok, c_no = st.columns(2)
                    with c_ok:
                        if st.button("Sim, excluir", icon=":material/delete:", key="conf_excl_cli", type="primary", use_container_width=True):
                            ok, msg = _excluir_cliente(nome_ex)
                            if ok:
                                st.session_state.pop('cli_excluindo', None)
                                st.toast(msg, icon="🗑️")
                                st.rerun()
                            else:
                                st.error(msg)
                    with c_no:
                        if st.button("Cancelar", key="canc_excl_cli", use_container_width=True):
                            st.session_state.pop('cli_excluindo', None)
                            st.rerun()

        # ── Lista de clientes: avatar, nome/telefone, editar e excluir numa linha ──
        df_ord = df_cli.copy()
        df_ord['Nome'] = df_ord['Nome'].fillna("").astype(str)
        df_ord = df_ord.sort_values('Nome', key=lambda s: s.str.lower())

        termo = nome_busca(busca_base or '')
        if termo:
            df_ord = df_ord[df_ord['Nome'].map(nome_busca).str.contains(termo, regex=False, na=False)]

        df_ord = df_ord[df_ord['Nome'].str.strip() != ""]

        if df_ord.empty:
            st.caption("Nenhum cliente encontrado para a busca.")
            return

        # Lista em páginas para manter cada clique rápido conforme a base cresce
        df_show, restantes = paginar(df_ord, "cli_limite")

        with st.container(key="lista_clientes"):
            for n, (i, c) in enumerate(df_show.iterrows()):
                nome = str(c['Nome']).strip()
                inicial = nome[:1].upper() if nome else "?"
                tel = limpar_telefone(c.get('Contato', ''))

                # Container com chave: no celular a linha não empilha (CSS em ui.py).
                with st.container(key=f"clirow_{i}{zebra(n)}"):
                    rc_av, rc_info, rc_e, rc_d = st.columns([0.5, 3.2, 0.45, 0.45], vertical_alignment="center", gap="small")
                    rc_av.markdown(f"<div class='cli-av'>{safe_html(inicial)}</div>", unsafe_allow_html=True)
                    tel_html = f"<div class='cli-tel'>{safe_html(formatar_telefone(tel))}</div>" if tel else ""
                    rc_info.markdown(f"<div class='cli-nome'>{safe_html(nome)}</div>{tel_html}", unsafe_allow_html=True)
                    if rc_e.button("", icon=":material/edit:", key=f"edit_cli_{i}", help="Editar cliente", type="tertiary"):
                        st.session_state['cli_editando'] = nome
                        st.session_state['cli_editando_original'] = _dados_cliente(c)
                        st.session_state.pop('cli_excluindo', None)
                        st.rerun()
                    if rc_d.button("", icon=":material/delete:", key=f"del_cli_{i}", help="Excluir cliente", type="tertiary"):
                        st.session_state['cli_excluindo'] = nome
                        st.session_state.pop('cli_editando', None)
                        st.rerun()

        mostrar_mais("cli_limite", restantes)
