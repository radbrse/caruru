"""Página de Pedidos do Dia."""

import streamlit as st
import pandas as pd
from datetime import time
import time as time_module

from config import logger, hoje_brasil, agora_brasil, OPCOES_STATUS, OPCOES_PAGAMENTO
from utils import (formatar_valor_br, get_status_badge, get_saldo_html, get_obs_icon, get_extra_badge,
                   get_vegano_badge, get_delivery_badge, get_whatsapp_link, safe_html, limpar_telefone)
from database import carregar_pedidos
from pedidos import atualizar_pedido, excluir_pedido
from financeiro import totais_financeiros
from ui import cabecalho, cartao

_DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]

# Filtros da lista. "A entregar" é o padrão: é o que a cozinha acompanha no dia.
_FILTROS = {
    "A entregar": lambda d: d[~d['Status'].str.contains("Entregue|Cancelado", na=False)],
    "A receber": lambda d: d[d.apply(_tem_saldo, axis=1)] if not d.empty else d,
    "Delivery": lambda d: d[(d['Delivery'] == True) & ~d['Status'].str.contains("Entregue|Cancelado", na=False)],
    "Todos": lambda d: d,
}

_ORDENS = ["Hora (mais cedo)", "Hora (mais tarde)", "Valor (maior)", "Valor (menor)",
           "Cliente (A-Z)", "Cliente (Z-A)", "Status", "Número (maior)", "Número (menor)"]

# Proporções das colunas da lista: número, cliente, horário, valor, status, ações.
_COLUNAS = [0.5, 2.3, 0.65, 1.2, 1.4, 1.95]


def _tem_saldo(pedido):
    from financeiro import resumo_pagamento
    return "Cancelado" not in str(pedido['Status']) and resumo_pagamento(pedido)[2] > 0


def _hora(pedido):
    return pedido['Hora'].strftime('%H:%M') if isinstance(pedido['Hora'], time) else str(pedido['Hora'])[:5]


def _primeira_hora(df):
    if df.empty:
        return None
    horas = df['Hora'].apply(lambda x: x if isinstance(x, time) else time(23, 59))
    return horas.min().strftime('%H:%M')


def _reais(valor):
    """Total sem centavos, para caber no cartão sem cortar."""
    return f"R$ {valor:,.0f}".replace(",", ".")


def _ordenar(df, ordem):
    try:
        if ordem.startswith("Hora"):
            tarde = ordem == "Hora (mais tarde)"
            chave = df['Hora'].apply(lambda x: x if isinstance(x, time) else (time(0, 0) if tarde else time(23, 59)))
            return df.assign(_h=chave).sort_values(['_h', 'Cliente'], ascending=[not tarde, True]).drop(columns=['_h'])
        campo, crescente = {
            "Valor (maior)": ('Valor', False), "Valor (menor)": ('Valor', True),
            "Cliente (A-Z)": ('Cliente', True), "Cliente (Z-A)": ('Cliente', False),
            "Status": ('Status', True), "Número (maior)": ('ID_Pedido', False), "Número (menor)": ('ID_Pedido', True),
        }[ordem]
        return df.sort_values(campo, ascending=crescente)
    except Exception as e:
        logger.warning(f"Erro ao ordenar pedidos do dia: {e}")
        return df


def _cliente_html(pedido, pid):
    itens = [f"{int(pedido['Caruru'])} kg de caruru" if pedido['Caruru'] else "",
             f"{int(pedido['Bobo'])} kg de bobó" if pedido['Bobo'] else ""]
    itens = " e ".join(i for i in itens if i)
    if pedido.get('Desconto', 0):
        itens += f", {pedido['Desconto']:.0f}% de desconto"
    marcas = (get_delivery_badge(pedido.get('Delivery', False)) + get_vegano_badge(pedido.get('Vegano', False))
              + get_extra_badge(pedido.get('Extra', False)) + get_obs_icon(pedido['Observacoes']))
    return (f'<div class="cli"><span class="meta">#{pid} às {_hora(pedido)}</span>'
            f'<strong>{safe_html(pedido["Cliente"])}</strong><small>{safe_html(itens)}</small>'
            f'{"<div>" + marcas + "</div>" if marcas else ""}</div>')


def render():
    df = st.session_state.pedidos

    col_tit, col_data = st.columns([3, 1], vertical_alignment="bottom")
    with col_data:
        dt_filter = st.date_input("Data", hoje_brasil(), format="DD/MM/YYYY", key="data_pedidos_dia")
    eh_hoje = dt_filter == hoje_brasil()
    with col_tit:
        if eh_hoje:
            hora = agora_brasil().hour
            cabecalho("Bom dia!" if hora < 12 else "Boa tarde!" if hora < 18 else "Boa noite!",
                      "Bem-vindo ao Cantinho do Caruru")
        else:
            cabecalho("Pedidos do dia", f"{_DIAS[dt_filter.weekday()].capitalize()}, {dt_filter.strftime('%d/%m/%Y')}")

    if df.empty:
        st.info("Sem pedidos cadastrados.")
        return

    # Comparação type-safe: converte ambos os lados para string 'YYYY-MM-DD'
    # evita falhas silenciosas quando dtype da coluna varia entre pandas versions
    _dt_str = dt_filter.strftime('%Y-%m-%d')

    def _data_eq(x):
        try:
            if pd.isna(x):
                return False
        except (TypeError, ValueError):
            pass
        if hasattr(x, 'strftime'):
            return x.strftime('%Y-%m-%d') == _dt_str
        return str(x)[:10] == _dt_str

    df_dia = df[df['Data'].apply(_data_eq)].copy()

    # ── Cartões de indicadores ──────────────────────────────────────────────
    ativos = df_dia[~df_dia['Status'].str.contains("Cancelado", na=False)]
    a_entregar = ativos[~ativos['Status'].str.contains("Entregue", na=False)]
    pendentes = df_dia[df_dia['Status'] == "🔴 Pendente"]
    delivery = a_entregar[a_entregar['Delivery'] == True]
    faturamento, a_receber = totais_financeiros(df_dia)
    h_pend, h_deliv = _primeira_hora(pendentes), _primeira_hora(delivery)

    with st.container(key="kpis"):
        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(cartao('sacola', 'laranja', len(ativos), "Pedidos de hoje" if eh_hoje else "Pedidos do dia",
                           f"{len(a_entregar)} a entregar"), unsafe_allow_html=True)
        k2.markdown(cartao('R$', 'verde', _reais(faturamento), "Faturamento do dia",
                           f"{formatar_valor_br(a_receber)} a receber" if a_receber > 0 else "Tudo recebido",
                           'vermelho' if a_receber > 0 else 'verde'), unsafe_allow_html=True)
        k3.markdown(cartao('relogio', 'vermelho', len(pendentes), "Pendentes",
                           f"Próximo às {h_pend}" if h_pend else "Nenhum pendente"), unsafe_allow_html=True)
        k4.markdown(cartao('moto', 'azul', len(delivery), "Delivery a entregar",
                           f"Próximo às {h_deliv}" if h_deliv else "Nenhum a entregar"), unsafe_allow_html=True)

    # ── Lista de pedidos ────────────────────────────────────────────────────
    with st.container(border=True):
        c_tit, c_novo = st.columns([3, 1], vertical_alignment="center")
        c_tit.markdown('<div class="cab"><h1 style="font-size:24px">Pedidos</h1></div>', unsafe_allow_html=True)
        c_novo.button("Novo pedido", icon=":material/add:", type="primary", use_container_width=True,
                      key="ir_novo_pedido", on_click=lambda: st.session_state.update(menu_tela="novo"))

        c_f, c_b, c_o = st.columns([2.4, 2, 1.3], vertical_alignment="bottom")
        with c_f:
            filtro = st.pills("Mostrar", list(_FILTROS), default="A entregar", key="filtro_pedidos_dia") or "Todos"
        with c_b:
            busca = st.text_input("Buscar", placeholder="Nome do cliente ou número do pedido",
                                  key="busca_pedidos_dia")
        with c_o:
            ordem = st.selectbox("Ordenar por", _ORDENS, key="ordem_pedidos_dia_v2")

        df_lista = _FILTROS[filtro](df_dia)
        if busca and busca.strip():
            termo = busca.strip().lower()
            df_lista = df_lista[
                df_lista['Cliente'].str.lower().str.contains(termo, regex=False, na=False) |
                df_lista['ID_Pedido'].astype(str).str.contains(termo, regex=False, na=False)
            ]
        df_lista = _ordenar(df_lista, ordem)

        if not a_entregar.empty and filtro in ("A entregar", "Todos"):
            st.markdown(f'<p class="producao">A produzir: <b>{int(a_entregar["Caruru"].sum())} kg de caruru</b> '
                        f'e <b>{int(a_entregar["Bobo"].sum())} kg de bobó</b>.</p>', unsafe_allow_html=True)

        if df_lista.empty:
            st.info(f"Nenhum pedido em \"{filtro}\" para {dt_filter.strftime('%d/%m/%Y')}.")
        else:
            with st.container(key="cab_tabela"):
                for col, rotulo in zip(st.columns(_COLUNAS), ["Pedido", "Cliente", "Horário", "Valor", "Status", "Ações"]):
                    alinhar = ' style="text-align:right"' if rotulo == "Valor" else ''
                    col.markdown(f'<div class="th"{alinhar}>{rotulo}</div>', unsafe_allow_html=True)
            for _, pedido in df_lista.iterrows():
                _linha(pedido)

    with st.expander(":material/bug_report: Diagnóstico de dados", expanded=False):
        st.write(f"**Total de pedidos em sessão:** {len(df)}")
        st.write(f"**Tipo da coluna Data:** `{df['Data'].dtype}`")
        st.write(f"**Filtro selecionado:** `{dt_filter}` (tipo: `{type(dt_filter).__name__}`)")
        st.write("**Amostra de valores na coluna Data:**")
        for val in df['Data'].dropna().head(5):
            st.write(f"  - `{val}` → tipo: `{type(val).__name__}`")
        st.write(f"**Comparação direta (==):** {int((df['Data'] == dt_filter).sum())} match(es)")
        st.write(f"**Comparação type-safe (str):** {int(df['Data'].apply(_data_eq).sum())} match(es)")


def _linha(pedido):
    pid = int(pedido['ID_Pedido'])
    status = pedido['Status']
    encerrado = status in ("✅ Entregue", "🚫 Cancelado")
    with st.container(key=f"linha_{pid}{'_feito' if encerrado else ''}"):
        c = st.columns(_COLUNAS, vertical_alignment="center")
        c[0].markdown(f'<span class="idp">#{pid}</span>', unsafe_allow_html=True)
        c[1].markdown(_cliente_html(pedido, pid), unsafe_allow_html=True)
        c[2].markdown(f'<span class="horap">{_hora(pedido)}</span>', unsafe_allow_html=True)
        c[3].markdown(f'<div class="valor"><b>{formatar_valor_br(pedido["Valor"])}</b>{get_saldo_html(pedido)}</div>',
                      unsafe_allow_html=True)
        c[4].markdown(get_status_badge(status), unsafe_allow_html=True)
        with c[5]:
            a1, a2 = st.columns([2.3, 1], vertical_alignment="center", gap="small")
            with a1:
                if status == "✅ Entregue":
                    he = pedido.get('Hora_Entrega', None)
                    texto = f"às {he.strftime('%H:%M')}" if hasattr(he, 'strftime') else "entregue"
                    st.markdown(f'<span class="feito">{texto}</span>', unsafe_allow_html=True)
                elif status != "🚫 Cancelado":
                    if st.button("Entregue", icon=":material/check:", key=f"entregue_{pid}",
                                 help="Marcar como entregue e pago", use_container_width=True):
                        st.session_state[f"confirmar_entregue_{pid}"] = True
                        st.rerun()
            with a2:
                with st.popover("", icon=":material/more_horiz:", help="Mais ações", use_container_width=True):
                    if st.button("Ver detalhes", icon=":material/visibility:", key=f"ver_{pid}", use_container_width=True):
                        st.session_state[f"visualizar_{pid}"] = not st.session_state.get(f"visualizar_{pid}", False)
                        st.rerun()
                    if st.button("Editar", icon=":material/edit:", key=f"edit_{pid}", use_container_width=True):
                        aberto = st.session_state.get('pedido_em_edicao_dia_id') == pid
                        st.session_state['pedido_em_edicao_dia_id'] = None if aberto else pid
                        st.rerun()
                    telefone = limpar_telefone(pedido.get('Contato', ''))
                    if len(telefone) >= 10:
                        st.link_button("WhatsApp", f"https://wa.me/55{telefone}", icon=":material/chat:",
                                       use_container_width=True)
                    if st.button("Excluir", icon=":material/delete:", key=f"excluir_{pid}", use_container_width=True):
                        st.session_state[f"confirmar_exclusao_{pid}"] = True
                        st.rerun()
    _acoes_do_pedido(pedido)


def _acoes_do_pedido(pedido):
    """Confirmações, detalhes e edição abertos a partir da linha do pedido."""
    pid = int(pedido['ID_Pedido'])
    hora_str = _hora(pedido)

    if st.session_state.get(f"confirmar_entregue_{pid}", False):
        st.info(f"Confirmar entrega e pagamento do pedido de **{pedido['Cliente']}** (#{pid})?", icon=":material/check_circle:")
        col_sim_ent, col_nao_ent = st.columns(2)
        with col_sim_ent:
            if st.button("Sim, confirmar", icon=":material/check:", key=f"sim_entregue_{pid}", use_container_width=True, type="primary"):
                ok, mensagem = atualizar_pedido(pid, {"Status": "✅ Entregue", "Pagamento": "PAGO"})
                if ok:
                    del st.session_state[f"confirmar_entregue_{pid}"]
                    st.toast(f"Pedido #{pid} marcado como entregue e pago!", icon="✅")
                    st.rerun()
                else:
                    st.error("Erro ao salvar alteração")
        with col_nao_ent:
            if st.button("Cancelar", key=f"nao_entregue_{pid}", use_container_width=True):
                del st.session_state[f"confirmar_entregue_{pid}"]
                st.rerun()

    if st.session_state.get(f"visualizar_{pid}", False):
        with st.expander("Detalhes do pedido", expanded=True, icon=":material/visibility:"):
            col_det1, col_det2 = st.columns(2)
            with col_det1:
                data_txt = (pedido['Data'].strftime('%d/%m/%Y')
                            if (hasattr(pedido['Data'], 'strftime') and pd.notna(pedido['Data'])) else pedido['Data'])
                linhas = [f"**Pedido:** #{pid}", f"**Cliente:** {pedido['Cliente']}", f"**Data:** {data_txt}",
                          f"**Horário:** {hora_str}"]
                hora_entrega = pedido.get('Hora_Entrega', None)
                if hora_entrega and pd.notna(hora_entrega):
                    linhas.append(f"**Entregue às:** {hora_entrega.strftime('%H:%M') if hasattr(hora_entrega, 'strftime') else hora_entrega}")
                st.markdown("  \n".join(linhas))
                st.markdown(f"**Contato:** {get_whatsapp_link(pedido['Contato'])}", unsafe_allow_html=True)
            with col_det2:
                linhas = [f"**Caruru:** {int(pedido['Caruru'])} kg", f"**Bobó:** {int(pedido['Bobo'])} kg",
                          f"**Desconto:** {pedido['Desconto']:.0f}%", f"**Valor total:** {formatar_valor_br(pedido['Valor'])}"]
                _ent_det = float(pedido.get('Entrada', 0.0) or 0.0)
                if _ent_det > 0:
                    linhas += [f"**Entrada:** {formatar_valor_br(_ent_det)}",
                               f"**Falta receber:** {formatar_valor_br(max(0.0, float(pedido['Valor']) - _ent_det))}"]
                linhas += [f"**Pagamento:** {pedido['Pagamento']}"]
                st.markdown("  \n".join(linhas))
                st.markdown(get_status_badge(pedido['Status']), unsafe_allow_html=True)
            if pedido['Observacoes']:
                st.markdown("**Observações:**")
                st.info(pedido['Observacoes'])
            if st.button("Fechar", icon=":material/close:", key=f"fechar_vis_{pid}", use_container_width=True):
                st.session_state[f"visualizar_{pid}"] = False
                st.rerun()

    if st.session_state.get('pedido_em_edicao_dia_id') == pid:
        with st.expander("Editar pedido", expanded=True, icon=":material/edit:"):
            id_em_edicao_dia = st.session_state['pedido_em_edicao_dia_id']
            _match_dia = st.session_state.pedidos[st.session_state.pedidos['ID_Pedido'] == id_em_edicao_dia]
            if _match_dia.empty:
                st.warning(f"Pedido #{id_em_edicao_dia} não está mais disponível.")
                st.session_state['pedido_em_edicao_dia_id'] = None
                st.stop()
            pedido_atual = _match_dia.iloc[0]

            with st.form(f"form_edit_{id_em_edicao_dia}"):
                # Data e hora de retirada — gravadas pelo caminho resiliente
                # atualizar_pedido (validar_data_pedido/validar_hora).
                edit_cdata, edit_chora = st.columns(2)
                with edit_cdata:
                    _data_val = pedido_atual['Data'] if pd.notna(pedido_atual['Data']) else hoje_brasil()
                    nova_data = st.date_input("Data de entrega", value=_data_val, format="DD/MM/YYYY", key=f"data_{pid}")
                with edit_chora:
                    _hora_val = pedido_atual['Hora'] if isinstance(pedido_atual['Hora'], time) else time(12, 0)
                    nova_hora = st.time_input("Horário de retirada", value=_hora_val, key=f"hora_ret_{pid}")

                edit_col1, edit_col2, edit_col3 = st.columns(3)
                with edit_col1:
                    novo_status = st.selectbox("Status", OPCOES_STATUS,
                                               index=OPCOES_STATUS.index(pedido_atual['Status']) if pedido_atual['Status'] in OPCOES_STATUS else 0,
                                               key=f"status_{pid}")
                with edit_col2:
                    novo_pagamento = st.selectbox("Pagamento", OPCOES_PAGAMENTO,
                                                  index=OPCOES_PAGAMENTO.index(pedido_atual['Pagamento']) if pedido_atual['Pagamento'] in OPCOES_PAGAMENTO else 1,
                                                  key=f"pag_{pid}")
                with edit_col3:
                    novo_desconto = st.number_input("Desconto (%)", min_value=0, max_value=100, value=int(pedido_atual['Desconto']),
                                                    key=f"desc_{pid}")

                edit_col4, edit_col5, edit_col6 = st.columns(3)
                with edit_col4:
                    novo_caruru = st.number_input("Caruru (kg)", min_value=0, max_value=999, value=int(pedido_atual['Caruru']),
                                                  key=f"car_{pid}")
                with edit_col5:
                    novo_bobo = st.number_input("Bobó (kg)", min_value=0, max_value=999, value=int(pedido_atual['Bobo']),
                                                key=f"bob_{pid}")
                with edit_col6:
                    try:
                        _ent_val = float(pedido_atual.get('Entrada', 0.0) or 0.0)
                    except (ValueError, TypeError):
                        _ent_val = 0.0
                    novo_entrada = st.number_input("Entrada (R$)", min_value=0.0, step=10.0, format="%.2f", value=_ent_val,
                                                   help="Valor pago antecipadamente. O restante é calculado automaticamente.",
                                                   key=f"ent_{pid}")

                novas_obs = st.text_area("Observações", value=pedido_atual['Observacoes'], height=150, key=f"obs_{pid}")

                col_he1, col_he2 = st.columns(2)
                with col_he1:
                    alterar_hora_ent = st.checkbox("Alterar hora de entrega", key=f"alt_hora_ent_{pid}")
                    if alterar_hora_ent:
                        hora_ent_atual = pedido_atual.get('Hora_Entrega', None)
                        val_hora_ent = hora_ent_atual if isinstance(hora_ent_atual, time) else time(12, 0)
                        nova_hora_ent = st.time_input("Hora da entrega", value=val_hora_ent, key=f"hora_ent_{pid}")
                    else:
                        nova_hora_ent = None
                with col_he2:
                    novo_extra = st.checkbox("Pedido extra", value=bool(pedido_atual.get('Extra', False)), key=f"extra_edit_{pid}")
                    novo_vegano = st.checkbox("Vegano", value=bool(pedido_atual.get('Vegano', False)), key=f"vegano_edit_{pid}")
                    novo_delivery = st.checkbox("Delivery", value=bool(pedido_atual.get('Delivery', False)), key=f"delivery_edit_{pid}")

                col_save, col_cancel, col_delete = st.columns([2, 2, 1])
                with col_save:
                    salvar = st.form_submit_button("Salvar", icon=":material/save:", use_container_width=True, type="primary")
                with col_cancel:
                    cancelar = st.form_submit_button("Cancelar", use_container_width=True)
                with col_delete:
                    excluir = st.form_submit_button("", icon=":material/delete:", help="Excluir pedido", use_container_width=True)

                if salvar:
                    if novo_caruru == 0 and novo_bobo == 0:
                        st.error("Pedido deve ter pelo menos 1 item")
                    else:
                        campos = {
                            "Data": nova_data, "Hora": nova_hora, "Status": novo_status, "Pagamento": novo_pagamento,
                            "Caruru": novo_caruru, "Bobo": novo_bobo, "Desconto": novo_desconto, "Entrada": novo_entrada,
                            "Observacoes": novas_obs, "Extra": novo_extra, "Vegano": novo_vegano, "Delivery": novo_delivery,
                        }
                        if alterar_hora_ent:
                            campos["Hora_Entrega"] = nova_hora_ent
                        sucesso, msg = atualizar_pedido(id_em_edicao_dia, campos)
                        if sucesso:
                            st.toast(f"Pedido #{id_em_edicao_dia} atualizado!", icon="✅")
                            st.session_state['pedido_em_edicao_dia_id'] = None
                            st.rerun()
                        else:
                            st.error(msg)

                if cancelar:
                    st.session_state['pedido_em_edicao_dia_id'] = None
                    st.rerun()

                if excluir:
                    st.session_state[f"confirmar_exclusao_{id_em_edicao_dia}"] = True
                    st.rerun()

    if st.session_state.get(f"confirmar_exclusao_{pid}", False):
        st.warning(f"Excluir o pedido #{pid} de {pedido['Cliente']}? Esta ação não pode ser desfeita.", icon=":material/warning:")
        col_conf_del1, col_conf_del2 = st.columns(2)
        with col_conf_del1:
            if st.button("Sim, excluir", icon=":material/delete:", key=f"confirmar_sim_{pid}", use_container_width=True, type="primary"):
                sucesso, msg = excluir_pedido(pid, "Excluído via interface")
                if sucesso:
                    for key in [f"editando_{pid}", f"visualizar_{pid}", f"confirmar_exclusao_{pid}", f"form_edit_{pid}"]:
                        st.session_state.pop(key, None)
                    if st.session_state.get('pedido_em_edicao_dia_id') == pid:
                        st.session_state['pedido_em_edicao_dia_id'] = None
                    time_module.sleep(0.5)
                    st.session_state.pedidos = carregar_pedidos()
                    st.toast(f"Pedido #{pid} excluído com sucesso!", icon="🗑️")
                    logger.info(f"✅ Pedido {pid} excluído via Pedidos do Dia - Total restante: {len(st.session_state.pedidos)}")
                    st.rerun()
                else:
                    st.error(msg)
                    logger.error(f"❌ Falha ao excluir pedido {pid}: {msg}")
                    st.session_state.pop(f"confirmar_exclusao_{pid}", None)
        with col_conf_del2:
            if st.button("Cancelar", key=f"confirmar_nao_{pid}", use_container_width=True):
                del st.session_state[f"confirmar_exclusao_{pid}"]
                st.rerun()
