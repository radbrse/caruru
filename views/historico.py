import streamlit as st

from ui import cabecalho
import pandas as pd
from datetime import time

from config import logger
from integridade import busca_pedido
from database import salvar_pedidos, carregar_pedidos, registrar_alteracao
from sheets import sincronizar_automaticamente
from pedidos import atualizar_pedido
from financeiro import resumo_pagamento, totais_financeiros
from telegram_format import kg
from ui import cartao, zebra, paginar, mostrar_mais
from utils import (
    formatar_valor_br, get_status_badge, get_pagamento_badge, get_saldo_html, get_whatsapp_link,
    cliente_html, descrever_itens,
)

_DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]

# Proporções das colunas: seleção, número, cliente, entrega, valor, ações.
_COLUNAS = [0.32, 0.62, 2.4, 1.0, 1.2, 0.9]

_ORDENS = {
    "Data (mais recente)": (['Data', '_h'], [False, True]),
    "Data (mais antiga)": (['Data', '_h'], [True, True]),
    "Valor (maior)": ('Valor', False),
    "Valor (menor)": ('Valor', True),
    "Cliente (A-Z)": ('Cliente', True),
    "Cliente (Z-A)": ('Cliente', False),
    "Número (maior)": ('ID_Pedido', False),
    "Número (menor)": ('ID_Pedido', True),
}


def pedidos_removiveis(df, ids=None):
    """IDs que a limpeza do histórico pode apagar: entregues e sem saldo a receber.

    Lê o estado atual (não o da tela): um pedido que voltou a ficar pendente ou
    ainda deve dinheiro nunca é apagado por aqui. Devolve (ids, mantidos_com_saldo).
    """
    alvo = df[df['Status'] == "✅ Entregue"]
    if ids is not None:
        alvo = alvo[alvo['ID_Pedido'].isin(list(ids))]
    quitados = [resumo_pagamento(p)[2] <= 0 for p in alvo.to_dict('records')]
    removiveis = alvo[quitados]['ID_Pedido'].tolist() if len(alvo) else []
    return removiveis, len(alvo) - len(removiveis)


_CHAVE_LISTA = 'hist_lista_exclusao'


def preparar_exclusao(df, ids=None):
    """Guarda a lista exata que a confirmação vai mostrar, com cada pedido como está agora.

    A sessão se atualiza a cada clique; se a lista fosse recalculada no "Sim", um
    pedido pago em outro aparelho com a confirmação aberta entraria na exclusão.
    """
    ids_ok, com_saldo = pedidos_removiveis(df, ids)
    foto = {int(i): df[df['ID_Pedido'] == i].iloc[0].copy() for i in ids_ok}
    st.session_state[_CHAVE_LISTA] = {'ids': [int(i) for i in ids_ok], 'com_saldo': com_saldo, 'foto': foto}


def apagar_lista(lista, operacao, descricao):
    """Apaga só os pedidos da lista que continuam iguais ao que a confirmação mostrou.

    Os excluídos vão para a lixeira (30 dias). Devolve (ok, excluídos, mudaram).
    """
    df_atual = st.session_state.pedidos
    apagar = []
    for pid in lista['ids']:
        linha = df_atual[df_atual['ID_Pedido'] == pid]
        if len(linha) == 1 and linha.iloc[0].equals(lista['foto'][pid]):
            apagar.append(pid)
    mudaram = len(lista['ids']) - len(apagar)
    if not apagar:
        return True, 0, mudaram
    sai = df_atual['ID_Pedido'].isin(apagar)
    if not salvar_pedidos(df_atual[~sai], lixeira=df_atual[sai], motivo=descricao):
        return False, 0, mudaram
    st.session_state.pedidos = carregar_pedidos()
    registrar_alteracao(operacao, 0, "Historico", f"{len(apagar)} pedidos", descricao)
    sincronizar_automaticamente(operacao="excluir")
    logger.info(f"🗑️ {operacao}: {len(apagar)} pedidos para a lixeira, {mudaram} mudaram e ficaram")
    return True, len(apagar), mudaram


def _aviso_resultado(n, mudaram):
    texto = f"{n} pedido(s) na lixeira por 30 dias (Manutenção → Lixeira)."
    if mudaram:
        texto += f" {mudaram} mudaram desde a confirmação e foram mantidos."
    return texto


def _txt_hora(valor):
    return valor.strftime('%H:%M') if (hasattr(valor, 'strftime') and pd.notna(valor)) else ""


def _txt_data(pedido, curta=False):
    d = pedido['Data']
    if not (hasattr(d, 'strftime') and pd.notna(d)):
        return str(d)
    return d.strftime('%d/%m') if curta else d.strftime('%d/%m/%Y')


def _entrega_html(pedido):
    d = pedido['Data']
    dia = f"{_DIAS[d.weekday()]}, " if (hasattr(d, 'weekday') and pd.notna(d)) else ""
    entregue = _txt_hora(pedido.get('Hora_Entrega', None))
    detalhe = f"entregue às {entregue}" if entregue else f"{dia}{_txt_hora(pedido['Hora']) or '—'}"
    return f'<div class="horap">{_txt_data(pedido, curta=True)}<small>{detalhe}</small></div>'


def render():
    cabecalho("Histórico", "Pedidos entregues no período escolhido.")

    df = st.session_state.pedidos

    # Filtrar apenas pedidos entregues
    df_entregues = df[df['Status'] == "✅ Entregue"].copy()

    if df_entregues.empty:
        st.info("Nenhum pedido entregue ainda.")
    else:
        # ── Filtros: tipo, período e ordenação ───────────────────────────────
        datas_validas = df_entregues['Data'].dropna()
        _min_d = datas_validas.min() if not datas_validas.empty else None
        _max_d = datas_validas.max() if not datas_validas.empty else None

        # Sem período escolhido, as datas acompanham o histórico: uma entrega nova
        # aparece mesmo com a tela já aberta. Data escolhida pela pessoa não muda.
        vistos = st.session_state.get('hist_limites', (None, None))
        for chave, limite, visto in (('hist_data_de', _min_d, vistos[0]), ('hist_data_ate', _max_d, vistos[1])):
            if chave not in st.session_state or (limite != visto and st.session_state[chave] == visto):
                st.session_state[chave] = limite
        st.session_state['hist_limites'] = (_min_d, _max_d)

        busca = (st.text_input("Buscar", placeholder="Nome ou número, com ou sem acento",
                               key="busca_historico") or "").strip()

        col_t, col_de, col_ate, col_tudo, col_ord = st.columns([1.6, 1, 1, 1, 1.3], vertical_alignment="bottom")
        with col_t:
            tipo_filtro = st.pills("Tipo", ["Extra", "Convencional"], key="filtro_tipo_historico_v2")
        with col_de:
            data_de = st.date_input("De", value=None, key="hist_data_de", format="DD/MM/YYYY",
                                    help="Exibe pedidos entregues a partir desta data")
        with col_ate:
            data_ate = st.date_input("Até", value=None, key="hist_data_ate", format="DD/MM/YYYY",
                                     help="Exibe pedidos entregues até esta data")
        with col_tudo:
            if st.button("Todos os dias", icon=":material/event_repeat:", key="hist_limpar_data", use_container_width=True,
                         help="Remove o filtro de data e mostra todo o histórico"):
                st.session_state.pop('hist_data_de', None)
                st.session_state.pop('hist_data_ate', None)
                st.rerun()
        with col_ord:
            ordem_hist = st.selectbox("Ordenar por", list(_ORDENS), key="ordem_historico_v2")

        if 'Extra' in df_entregues.columns:
            if tipo_filtro == "Extra":
                df_entregues = df_entregues[df_entregues['Extra'] == True]
            elif tipo_filtro == "Convencional":
                df_entregues = df_entregues[df_entregues['Extra'] != True]

        # Aplica filtro de data (comparação type-safe via strftime)
        if data_de is not None and data_ate is not None:
            _de_str  = data_de.strftime('%Y-%m-%d')
            _ate_str = data_ate.strftime('%Y-%m-%d')

            def _data_no_intervalo(x):
                try:
                    if pd.isna(x):
                        return False
                except (TypeError, ValueError):
                    pass
                s = x.strftime('%Y-%m-%d') if hasattr(x, 'strftime') else str(x)[:10]
                return _de_str <= s <= _ate_str

            df_entregues = df_entregues[df_entregues['Data'].apply(_data_no_intervalo)]

        if busca:
            df_entregues = busca_pedido(df_entregues, busca)

        # ── Ordenação ─────────────────────────────────────────────────────────
        try:
            campo, crescente = _ORDENS[ordem_hist]
            df_entregues = (df_entregues.assign(_h=df_entregues['Hora'].apply(lambda x: x if isinstance(x, time) else time(0, 0)))
                            .sort_values(campo, ascending=crescente).drop(columns=['_h']))
        except Exception as e:
            logger.warning(f"Erro ao ordenar histórico: {e}")

        # Só as linhas exibidas entram em "Selecionar todos": nada some sem ter sido visto.
        pagina, restantes = paginar(df_entregues, "hist_limite")
        ids_entregues = pagina['ID_Pedido'].tolist()

        def _sel_todos():
            for id_ in ids_entregues:
                st.session_state[f"sel_hist_{id_}"] = True

        def _limpar_sel():
            for id_ in ids_entregues:
                st.session_state[f"sel_hist_{id_}"] = False

        # ── Cartões (refletem filtro de data + tipo) ──────────────────────────
        faturamento, a_receber = totais_financeiros(df_entregues)
        kg_caruru, kg_bobo = float(df_entregues['Caruru'].sum()), float(df_entregues['Bobo'].sum())
        n_extras = int((df_entregues['Extra'] == True).sum()) if 'Extra' in df_entregues.columns else 0
        with st.container(key="kpis"):
            k1, k2, k3, k4 = st.columns(4)
            k1.markdown(cartao('ok', 'verde', len(df_entregues), "Entregas",
                               f"{n_extras} extra(s)" if n_extras else ""), unsafe_allow_html=True)
            k2.markdown(cartao('panela', 'neutro', f"{kg(kg_caruru + kg_bobo)} kg", "Vendidos",
                               f"{kg(kg_caruru)} de caruru, {kg(kg_bobo)} de bobó"), unsafe_allow_html=True)
            k3.markdown(cartao('R$', 'verde', f"R$ {faturamento:,.0f}".replace(",", "."), "Faturamento",
                               f"{formatar_valor_br(a_receber)} a receber" if a_receber > 0 else "Tudo recebido",
                               'vermelho' if a_receber > 0 else 'verde'), unsafe_allow_html=True)
            k4.markdown(cartao('sacola', 'neutro', df_entregues['Cliente'].nunique(), "Clientes atendidos"),
                        unsafe_allow_html=True)

        # ── Barra de seleção ──────────────────────────────────────────────────
        selecionados = [id_ for id_ in ids_entregues if st.session_state.get(f"sel_hist_{id_}", False)]
        col_s1, col_s2, col_s3, col_s4 = st.columns([1, 1, 1.6, 1.1])
        with col_s1:
            st.button("Selecionar todos", icon=":material/select_check_box:", key="btn_sel_todos_hist",
                      on_click=_sel_todos, use_container_width=True)
        with col_s2:
            st.button("Limpar seleção", icon=":material/check_box_outline_blank:", key="btn_limpar_sel_hist",
                      on_click=_limpar_sel, use_container_width=True)
        with col_s3:
            if selecionados:
                if st.button(f"Excluir {len(selecionados)} selecionado(s)", icon=":material/delete:", type="primary",
                             key="btn_del_sel_hist", use_container_width=True):
                    preparar_exclusao(df, selecionados)
                    st.session_state['confirmar_deletar_selecionados'] = True
                    st.rerun()
        with col_s4:
            if st.button("Limpar histórico", icon=":material/delete_sweep:", type="tertiary", use_container_width=True):
                preparar_exclusao(df)
                st.session_state['confirmar_limpar_historico'] = True
                st.rerun()

        # Confirmação de exclusão seletiva
        lista = st.session_state.get(_CHAVE_LISTA)
        if st.session_state.get('confirmar_deletar_selecionados', False) and lista:
            ids_ok, com_saldo = lista['ids'], lista['com_saldo']
            if ids_ok:
                st.warning(f"Excluir {len(ids_ok)} pedido(s) entregue(s) e quitado(s)? "
                           "Eles ficam 30 dias na lixeira (Manutenção → Lixeira).", icon=":material/delete:")
            else:
                st.info("Nenhum dos selecionados pode ser excluído.", icon=":material/lock:")
            if com_saldo:
                st.caption(f"{com_saldo} selecionado(s) ainda têm saldo a receber e serão mantidos.")
            col_ds1, col_ds2 = st.columns(2)
            with col_ds1:
                if ids_ok and st.button("Sim, excluir selecionados", key="confirmar_del_sel_hist", type="primary",
                                        use_container_width=True):
                    try:
                        ok, n, mudaram = apagar_lista(lista, "DELETAR_SELETIVO", "Excluídos do histórico")
                        if not ok:
                            st.error("Não foi possível excluir. Tente novamente.")
                        else:
                            st.toast(_aviso_resultado(n, mudaram), icon=":material/delete:")
                            _limpar_sel()
                            st.session_state['confirmar_deletar_selecionados'] = False
                            st.session_state.pop(_CHAVE_LISTA, None)
                            st.rerun()
                    except Exception as e:
                        logger.error(f"Erro na deleção seletiva: {e}", exc_info=True)
                        st.error(f"Erro: {e}")
            with col_ds2:
                if st.button("Cancelar", key="cancelar_del_sel_hist", use_container_width=True):
                    st.session_state['confirmar_deletar_selecionados'] = False
                    st.session_state.pop(_CHAVE_LISTA, None)
                    st.rerun()

        # Confirmação de limpeza de histórico
        if st.session_state.get('confirmar_limpar_historico', False) and lista:
            with st.container():
                ids_ok, com_saldo = lista['ids'], lista['com_saldo']
                if ids_ok:
                    st.error(f"Limpar o histórico? {len(ids_ok)} pedido(s) entregue(s) e quitado(s), de todos os "
                             "períodos (não só os exibidos), vão para a lixeira por 30 dias.",
                             icon=":material/delete_sweep:")
                else:
                    st.info("Não há pedidos entregues e quitados para limpar.", icon=":material/lock:")
                if com_saldo:
                    st.caption(f"{com_saldo} pedido(s) entregue(s) com saldo a receber serão mantidos.")

                col_limpar1, col_limpar2 = st.columns(2)
                with col_limpar1:
                    if ids_ok and st.button("Sim, limpar", key="confirmar_limpar_hist", type="primary",
                                            use_container_width=True):
                        try:
                            ok, n, mudaram = apagar_lista(lista, "LIMPAR_HISTORICO", "Limpeza do histórico")
                            st.session_state['confirmar_limpar_historico'] = False
                            st.session_state.pop(_CHAVE_LISTA, None)
                            if not ok:
                                st.error("Não foi possível limpar o histórico. Tente novamente.")
                            else:
                                st.toast(_aviso_resultado(n, mudaram), icon=":material/delete_sweep:")
                                st.rerun()
                        except Exception as e:
                            logger.error(f"Erro ao limpar histórico: {e}", exc_info=True)
                            st.error(f"Erro ao limpar histórico: {e}")
                with col_limpar2:
                    if st.button("Cancelar", key="cancelar_limpar_hist", use_container_width=True):
                        st.session_state['confirmar_limpar_historico'] = False
                        st.session_state.pop(_CHAVE_LISTA, None)
                        st.rerun()

        if df_entregues.empty:
            st.info(f"Nenhum pedido entregue encontrado para “{busca}” com o período e o tipo escolhidos." if busca
                    else "Nenhum pedido entregue no período escolhido.")
            return
        with st.container(border=True):
            with st.container(key="cab_tabela"):
                for col, rotulo in zip(st.columns(_COLUNAS), ["", "Pedido", "Cliente", "Entrega", "Valor", "Ações"]):
                    alinhar = ' style="text-align:right"' if rotulo == "Valor" else ''
                    col.markdown(f'<div class="th"{alinhar}>{rotulo}</div>', unsafe_allow_html=True)
            with st.container(key="lista_historico"):
                for n, (_, pedido) in enumerate(pagina.iterrows()):
                    _linha(pedido, n)
            mostrar_mais("hist_limite", restantes)


def _linha(pedido, n):
    pid = int(pedido['ID_Pedido'])
    with st.container(key=f"linha_{pid}{zebra(n)}"):
        c = st.columns(_COLUNAS, vertical_alignment="center")
        c[0].checkbox(f"Selecionar pedido #{pid}", key=f"sel_hist_{pid}", label_visibility="collapsed")
        c[1].markdown(f'<span class="idp">#{pid}</span>', unsafe_allow_html=True)
        entregue = _txt_hora(pedido.get('Hora_Entrega', None))
        meta = f"#{pid} · {_txt_data(pedido, curta=True)}" + (f", entregue às {entregue}" if entregue else "")
        c[2].markdown(cliente_html(pedido, meta), unsafe_allow_html=True)
        c[3].markdown(_entrega_html(pedido), unsafe_allow_html=True)
        c[4].markdown(f'<div class="valor"><b>{formatar_valor_br(pedido["Valor"])}</b>{get_saldo_html(pedido)}</div>',
                      unsafe_allow_html=True)
        with c[5]:
            a1, a2 = st.columns(2, gap="small", vertical_alignment="center")
            if a1.button("", icon=":material/visibility:", key=f"ver_hist_{pid}", help="Ver detalhes", type="tertiary"):
                st.session_state[f"visualizar_hist_{pid}"] = not st.session_state.get(f"visualizar_hist_{pid}", False)
                st.rerun()
            if a2.button("", icon=":material/undo:", key=f"reverter_hist_{pid}", help="Voltar para Pendente", type="tertiary"):
                st.session_state[f"confirmar_reverter_{pid}"] = True
                st.rerun()
    _acoes_do_pedido(pedido)


def _acoes_do_pedido(pedido):
    pid = int(pedido['ID_Pedido'])

    if st.session_state.get(f"visualizar_hist_{pid}", False):
        with st.expander(f"Pedido #{pid} de {pedido['Cliente']}", expanded=True, icon=":material/visibility:"):
            _total, recebido, saldo = resumo_pagamento(pedido)
            entregue = _txt_hora(pedido.get('Hora_Entrega', None))
            col_a, col_b = st.columns(2)
            with col_a:
                st.markdown(f"**Contato:** {get_whatsapp_link(pedido['Contato'])}", unsafe_allow_html=True)
                st.markdown(f"**Agendado:** {_txt_data(pedido)} às {_txt_hora(pedido['Hora']) or '—'}")
                if entregue:
                    st.markdown(f"**Entregue às:** {entregue}")
                st.markdown(f"**Itens:** {descrever_itens(pedido)}")
            with col_b:
                st.markdown(f"**Valor:** {formatar_valor_br(pedido['Valor'])}")
                st.markdown(f"**Pagamento:** {get_pagamento_badge(pedido['Pagamento'])}", unsafe_allow_html=True)
                if recebido > 0 and saldo > 0:
                    st.markdown(f"**Recebido:** {formatar_valor_br(recebido)}")
                st.markdown(f"**Saldo:** {get_saldo_html(pedido)}", unsafe_allow_html=True)
                st.markdown(f"**Status:** {get_status_badge(pedido['Status'])}", unsafe_allow_html=True)
            obs = str(pedido.get('Observacoes', '') or '').strip()
            if obs and obs != 'nan':
                st.info(obs, icon=":material/sticky_note_2:")

    if st.session_state.get(f"confirmar_reverter_{pid}", False):
        st.warning(f"Voltar o pedido #{pid} de {pedido['Cliente']} para Pendente? Ele sai do Histórico e volta "
                   "para Pedidos do dia e Gerenciar tudo.", icon=":material/undo:")
        col_conf1, col_conf2 = st.columns(2)
        with col_conf1:
            if st.button("Sim, voltar para Pendente", key=f"sim_reverter_{pid}", use_container_width=True, type="primary"):
                try:
                    ok, mensagem = atualizar_pedido(pid, {'Status': '🔴 Pendente'})
                    st.session_state[f"confirmar_reverter_{pid}"] = False
                    if not ok:
                        st.error("Não foi possível reverter o pedido. Tente novamente.")
                    else:
                        st.session_state.pedidos = carregar_pedidos()
                        st.toast(f"Pedido #{pid} voltou para Pendente.", icon=":material/undo:")
                        st.rerun()
                except Exception as e:
                    st.error(f"Erro ao reverter: {e}")
        with col_conf2:
            if st.button("Cancelar", key=f"nao_reverter_{pid}", use_container_width=True):
                st.session_state[f"confirmar_reverter_{pid}"] = False
                st.rerun()
