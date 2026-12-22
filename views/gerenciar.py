"""Página de Gerenciamento de Todos os Pedidos."""

import time as time_module
from datetime import time, timedelta

import pandas as pd
import streamlit as st

from config import (
    logger, hoje_brasil, OPCOES_STATUS, OPCOES_PAGAMENTO, CHAVE_PIX,
    COLUNAS_PEDIDOS, COLUNAS_PEDIDOS_OBRIGATORIAS, COLUNAS_PEDIDOS_OPCIONAIS_DEFAULTS
)
from database import salvar_pedidos, carregar_pedidos
from financeiro import resumo_pagamento, totais_financeiros
from integridade import nome_busca
from pedidos import (atualizar_pedido, excluir_pedido, pedir_exclusao, foto_exclusao, esquecer_exclusao,
                     foto_edicao, esquecer_edicao, campos_alterados, fechar_por_conflito, mostrar_conflito,
                     MUDOU_EM_OUTRA_SESSAO)
from telegram_format import kg
from ui import cabecalho, cartao, zebra, paginar, mostrar_mais
from utils import (
    formatar_valor_br, get_status_badge, get_pagamento_badge, get_saldo_html, get_whatsapp_link, gerar_link_whatsapp,
    cliente_html, descrever_itens, campo_kg
)

_DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]

# Proporções das colunas: número, cliente, entrega, valor, status, ações.
_COLUNAS = [0.62, 2.4, 0.85, 1.2, 1.35, 0.9]

# Filtros de característica: rótulo -> (coluna, valor esperado).
_CARACTERISTICAS = {
    "Delivery": ('Delivery', True), "Retirada": ('Delivery', False),
    "Vegano": ('Vegano', True), "Não vegano": ('Vegano', False),
    "Extra": ('Extra', True), "Convencional": ('Extra', False),
    "Congelado": ('Congelado', True), "Fresco": ('Congelado', False),
}

_ORDENS = {
    "Data (mais antiga)": (['Data', '_h'], [True, True]),
    "Data (mais recente)": (['Data', '_h'], [False, True]),
    "Valor (maior)": ('Valor', False),
    "Valor (menor)": ('Valor', True),
    "Cliente (A-Z)": ('Cliente', True),
    "Cliente (Z-A)": ('Cliente', False),
    "Status": ('Status', True),
    "Número (maior)": ('ID_Pedido', False),
    "Número (menor)": ('ID_Pedido', True),
}

_PERIODOS = ["Todos", "Hoje", "Esta semana", "Este mês", "Data específica"]


def _data(pedido, curta=False):
    d = pedido['Data']
    if not (hasattr(d, 'strftime') and pd.notna(d)):
        return "—"
    return d.strftime('%d/%m') if curta else d.strftime('%d/%m/%Y')


def _hora(pedido):
    h = pedido['Hora']
    return h.strftime('%H:%M') if (hasattr(h, 'strftime') and pd.notna(h)) else "—"


def _entrega_html(pedido):
    d = pedido['Data']
    dia = f"{_DIAS[d.weekday()]}, " if (hasattr(d, 'weekday') and pd.notna(d)) else ""
    return f'<div class="horap">{_data(pedido, curta=True)}<small>{dia}{_hora(pedido)}</small></div>'


def _reais(valor):
    """Total sem centavos, para caber no cartão sem cortar."""
    return f"R$ {valor:,.0f}".replace(",", ".")


def _ordenar(df, ordem):
    try:
        campo, crescente = _ORDENS[ordem]
        df = df.assign(_h=df['Hora'].apply(lambda x: x if isinstance(x, time) else time(0, 0)))
        return df.sort_values(campo, ascending=crescente).drop(columns=['_h'])
    except Exception as e:
        logger.warning(f"Erro ao ordenar: {e}")
        return df


def _no_periodo(df, periodo, data_especifica):
    hoje = hoje_brasil()
    datas = df['Data']

    def _valida(d):
        return hasattr(d, 'year') and pd.notna(d)

    if periodo == "Hoje":
        return df[datas == hoje]
    if periodo == "Esta semana":
        inicio = hoje - timedelta(days=hoje.weekday())
        return df[datas.map(lambda d: _valida(d) and inicio <= d <= inicio + timedelta(days=6))]
    if periodo == "Este mês":
        return df[datas.map(lambda d: _valida(d) and (d.year, d.month) == (hoje.year, hoje.month))]
    if periodo == "Data específica" and data_especifica:
        return df[datas == data_especifica]
    return df


def _linha(pedido, n):
    pid = int(pedido['ID_Pedido'])
    cancelado = "Cancelado" in str(pedido['Status'])
    with st.container(key=f"linha_{pid}{'_feito' if cancelado else ''}{zebra(n)}"):
        c = st.columns(_COLUNAS, vertical_alignment="center")
        c[0].markdown(f'<span class="idp">#{pid}</span>', unsafe_allow_html=True)
        c[1].markdown(cliente_html(pedido, f"#{pid} · {_data(pedido, curta=True)} às {_hora(pedido)}"),
                      unsafe_allow_html=True)
        c[2].markdown(_entrega_html(pedido), unsafe_allow_html=True)
        c[3].markdown(f'<div class="valor"><b>{formatar_valor_br(pedido["Valor"])}</b>{get_saldo_html(pedido)}</div>',
                      unsafe_allow_html=True)
        c[4].markdown(get_status_badge(pedido['Status']), unsafe_allow_html=True)
        with c[5]:
            a1, a2 = st.columns(2, gap="small", vertical_alignment="center")
            chave_ver = f"visualizar_all_{pid}"
            if a1.button("", icon=":material/visibility:", key=f"ver_all_{pid}", help="Ver detalhes", type="tertiary"):
                st.session_state[chave_ver] = not st.session_state.get(chave_ver, False)
                st.rerun()
            if a2.button("", icon=":material/edit:", key=f"edit_all_{pid}", help="Editar", type="tertiary"):
                aberto = st.session_state.get('pedido_em_edicao_id') == pid
                esquecer_edicao('gerenciar')
                st.session_state['pedido_em_edicao_id'] = None if aberto else pid
                st.rerun()
    _acoes_do_pedido(pedido)


def _acoes_do_pedido(pedido):
    """Detalhes, edição e exclusão abertos a partir da linha do pedido."""

    pid = int(pedido['ID_Pedido'])
    if st.session_state.get(f"visualizar_all_{pid}", False):
        with st.expander(f"Pedido #{pid} de {pedido['Cliente']}", expanded=True, icon=":material/visibility:"):
            _total, recebido, saldo = resumo_pagamento(pedido)
            col_a, col_b = st.columns(2)
            with col_a:
                st.markdown(f"**Contato:** {get_whatsapp_link(pedido['Contato'])}", unsafe_allow_html=True)
                st.markdown(f"**Entrega:** {_data(pedido)} às {_hora(pedido)}")
                st.markdown(f"**Itens:** {descrever_itens(pedido)}")
                st.markdown(f"**Status:** {get_status_badge(pedido['Status'])}", unsafe_allow_html=True)
            with col_b:
                st.markdown(f"**Valor:** {formatar_valor_br(pedido['Valor'])}")
                st.markdown(f"**Pagamento:** {get_pagamento_badge(pedido['Pagamento'])}", unsafe_allow_html=True)
                if recebido > 0 and saldo > 0:
                    st.markdown(f"**Recebido:** {formatar_valor_br(recebido)}")
                st.markdown(f"**Saldo:** {get_saldo_html(pedido)}", unsafe_allow_html=True)
            obs = str(pedido.get('Observacoes', '') or '').strip()
            if obs and obs != 'nan':
                st.info(obs, icon=":material/sticky_note_2:")
            if st.button("Fechar", icon=":material/close:", key=f"fechar_vis_all_{pid}"):
                st.session_state[f"visualizar_all_{pid}"] = False
                st.rerun()

    mostrar_conflito(pid, 'gerenciar')

    # Expander para edição - NOVA ABORDAGEM com ID único
    if st.session_state.get('pedido_em_edicao_id') == int(pedido['ID_Pedido']):
        with st.expander(f"Editar pedido #{pid}", expanded=True, icon=":material/edit:"):
            # Busca o pedido específico pelo ID armazenado (não pela variável do loop)
            id_em_edicao = st.session_state['pedido_em_edicao_id']
            _match = st.session_state.pedidos[st.session_state.pedidos['ID_Pedido'] == id_em_edicao]
            if _match.empty:
                st.warning(f"Pedido #{id_em_edicao} não está mais disponível (pode ter sido excluído ou sincronizado).")
                st.session_state['pedido_em_edicao_id'] = None
                esquecer_edicao('gerenciar')
                st.stop()
            pedido_atual = foto_edicao(id_em_edicao, 'gerenciar')
            if not pedido_atual.equals(_match.iloc[0]):
                st.warning("Este pedido mudou depois que você abriu a edição (outro aparelho ou outra tela). "
                           "Só os campos que você alterar serão gravados.", icon=":material/sync_problem:")

            with st.form(f"form_edit_all_{id_em_edicao}"):
                
                # Cliente e contato
                col_e1, col_e2 = st.columns(2)
                with col_e1:
                    # O nome do pedido pode não ser idêntico ao do cadastro ("Joao" / "João"):
                    # ele entra na lista, senão a tela escolheria outro cliente sozinha.
                    nome_no_pedido = str(pedido_atual['Cliente'])
                    clientes_lista = sorted({*st.session_state.clientes['Nome'].astype(str), nome_no_pedido})
                    novo_cliente = st.selectbox("Cliente", clientes_lista, index=clientes_lista.index(nome_no_pedido),
                                                help="Ao trocar o cliente, o telefone do pedido passa a ser o do cadastro dele.")
                with col_e2:
                    novo_contato = st.text_input("Contato", value=str(pedido_atual['Contato']))

                # Data e hora
                col_e3, col_e4 = st.columns(2)
                with col_e3:
                    _data_val = pedido_atual['Data'] if pd.notna(pedido_atual['Data']) else hoje_brasil()
                    nova_data = st.date_input("Data de entrega", value=_data_val, format="DD/MM/YYYY")
                with col_e4:
                    _hora_val = pedido_atual['Hora'] if isinstance(pedido_atual['Hora'], time) else time(12, 0)
                    nova_hora = st.time_input("Hora de retirada", value=_hora_val)

                # Quantidades — conversão defensiva: dados de CSV/Sheets podem
                # conter valores não numéricos que derrubariam int() direto
                def _int_seguro(v, default=0):
                    try:
                        return int(float(v))
                    except (ValueError, TypeError):
                        return default

                col_e5, col_e6, col_e7 = st.columns(3)
                with col_e5:
                    novo_caruru = st.number_input("Caruru (kg)", **campo_kg(pedido_atual['Caruru']))
                with col_e6:
                    novo_bobo = st.number_input("Bobó (kg)", **campo_kg(pedido_atual['Bobo']))
                with col_e7:
                    novo_desconto = st.number_input("Desconto (%)", min_value=0, max_value=100, value=min(_int_seguro(pedido_atual['Desconto']), 100))

                # Entrada (pagamento antecipado) — float defensivo
                def _float_seguro(v, default=0.0):
                    try:
                        return float(v)
                    except (ValueError, TypeError):
                        return default

                novo_entrada = st.number_input(
                    "Entrada (R$)", min_value=0.0, step=10.0, format="%.2f",
                    value=_float_seguro(pedido_atual.get('Entrada', 0.0)),
                    help="Valor pago antecipadamente. O restante a receber é calculado automaticamente.",
                    key=f"entrada_edit_all_{id_em_edicao}"
                )

                # Pagamento e status
                col_e8, col_e9 = st.columns(2)
                with col_e8:
                    novo_pagamento = st.selectbox("Pagamento", OPCOES_PAGAMENTO, index=OPCOES_PAGAMENTO.index(pedido_atual['Pagamento']) if pedido_atual['Pagamento'] in OPCOES_PAGAMENTO else 0)
                with col_e9:
                    novo_status = st.selectbox("Status", OPCOES_STATUS, index=OPCOES_STATUS.index(pedido_atual['Status']) if pedido_atual['Status'] in OPCOES_STATUS else 0)

                # Observações com mais espaço
                novas_obs = st.text_area("Observações", value=str(pedido_atual['Observacoes']) if pd.notna(pedido_atual['Observacoes']) else "", height=150)

                # Hora de entrega e flag Extra
                col_he1, col_he2 = st.columns(2)
                with col_he1:
                    alterar_hora_entrega = st.checkbox(
                        "Alterar hora de entrega",
                        key=f"alt_hora_entrega_{id_em_edicao}"
                    )
                    if alterar_hora_entrega:
                        hora_ent_atual = pedido_atual.get('Hora_Entrega', None)
                        val_hora_ent = hora_ent_atual if isinstance(hora_ent_atual, time) else time(12, 0)
                        nova_hora_entrega = st.time_input(
                            "Hora de entrega",
                            value=val_hora_ent,
                            key=f"hora_entrega_val_{id_em_edicao}"
                        )
                    else:
                        nova_hora_entrega = None
                with col_he2:
                    novo_extra = st.checkbox(
                        "Pedido extra",
                        value=bool(pedido_atual.get('Extra', False)),
                        key=f"extra_edit_all_{id_em_edicao}"
                    )
                    novo_vegano = st.checkbox(
                        "Vegano",
                        value=bool(pedido_atual.get('Vegano', False)),
                        key=f"vegano_edit_all_{id_em_edicao}"
                    )
                    novo_delivery = st.checkbox(
                        "Delivery",
                        value=bool(pedido_atual.get('Delivery', False)),
                        key=f"delivery_edit_all_{id_em_edicao}"
                    )
                    novo_congelado = st.checkbox(
                        "Congelado",
                        value=bool(pedido_atual.get('Congelado', False)),
                        key=f"congelado_edit_all_{id_em_edicao}"
                    )

                # Botões
                col_e10, col_e11, col_e12 = st.columns([2, 2, 1])
                with col_e10:
                    salvar = st.form_submit_button("Salvar alterações", icon=":material/save:", use_container_width=True, type="primary")
                with col_e11:
                    cancelar = st.form_submit_button("Cancelar", use_container_width=True)
                with col_e12:
                    st.markdown("")  # Espaço

                # Botão de exclusão
                excluir = st.form_submit_button("Excluir pedido", icon=":material/delete:", use_container_width=True, type="secondary")

                if salvar:
                    campos = dict(Cliente=novo_cliente, Contato=novo_contato,
                                  Data=nova_data, Hora=nova_hora, Caruru=novo_caruru,
                                  Bobo=novo_bobo, Desconto=novo_desconto, Entrada=novo_entrada,
                                  Pagamento=novo_pagamento, Status=novo_status,
                                  Observacoes=novas_obs, Extra=novo_extra,
                                  Vegano=novo_vegano, Delivery=novo_delivery, Congelado=novo_congelado)
                    campos = campos_alterados(pedido_atual, campos)
                    if alterar_hora_entrega and nova_hora_entrega is not None:
                        campos['Hora_Entrega'] = nova_hora_entrega
                    ok, mensagem = (atualizar_pedido(id_em_edicao, campos, esperado=pedido_atual) if campos
                                    else (True, "Nada mudou no pedido."))
                    if ok:
                        st.session_state['pedido_em_edicao_id'] = None
                        esquecer_edicao('gerenciar')
                        st.toast(mensagem, icon=":material/check_circle:")
                        st.rerun()
                    else:
                        if MUDOU_EM_OUTRA_SESSAO in mensagem:
                            fechar_por_conflito(id_em_edicao, 'gerenciar', 'pedido_em_edicao_id', mensagem)
                        st.error(mensagem)

                if cancelar:
                    st.session_state['pedido_em_edicao_id'] = None  # Fecha edição
                    esquecer_edicao('gerenciar')
                    st.rerun()

                if excluir:
                    # Define flag para mostrar confirmação FORA do form
                    pedir_exclusao(id_em_edicao, f"confirmar_exclusao_all_{id_em_edicao}")
                    st.rerun()

        # Confirmação de exclusão - FORA do form
        if st.session_state.get(f"confirmar_exclusao_all_{pedido['ID_Pedido']}", False):
            st.warning(f"Excluir o pedido #{int(pedido['ID_Pedido'])} de {pedido['Cliente']}?")
            st.caption("O pedido fica 30 dias na lixeira (Manutenção → Lixeira) e pode ser restaurado.")

            col_conf_del_all1, col_conf_del_all2 = st.columns(2)

            with col_conf_del_all1:
                if st.button("Sim, excluir", icon=":material/delete:", key=f"confirmar_sim_all_{pedido['ID_Pedido']}", use_container_width=True, type="primary"):
                    id_para_excluir = int(pedido['ID_Pedido'])
                    foto = foto_exclusao(id_para_excluir)
                    if foto is None:
                        ok, mensagem = False, "Abra a confirmação de exclusão de novo."
                    else:
                        ok, mensagem = excluir_pedido(id_para_excluir, esperado=foto)
                    esquecer_exclusao(id_para_excluir)
                    if ok:
                        # Limpa TODOS os estados relacionados ao pedido
                        keys_to_delete = [
                            f"editando_all_{id_para_excluir}",
                            f"visualizar_all_{id_para_excluir}",
                            f"confirmar_exclusao_all_{id_para_excluir}",
                            f"form_edit_all_{id_para_excluir}"
                        ]
                        for key in keys_to_delete:
                            if key in st.session_state:
                                del st.session_state[key]

                        # Força delay para sync de arquivo
                        time_module.sleep(0.5)

                        # Recarrega dados do arquivo
                        st.session_state.pedidos = carregar_pedidos()

                        # SINCRONIZAÇÃO AUTOMÁTICA COM GOOGLE SHEETS

                        st.toast(f"Pedido #{id_para_excluir} excluído. Fica 30 dias na lixeira.", icon=":material/delete:")
                        logger.info(f"✅ Pedido {id_para_excluir} excluído via Gerenciar Tudo - Total restante: {len(st.session_state.pedidos)}")
                        st.rerun()
                    else:
                        st.error(mensagem)
                        # Remove flag de confirmação
                        st.session_state.pop(f"confirmar_exclusao_all_{id_para_excluir}", None)

            with col_conf_del_all2:
                if st.button("Cancelar", key=f"confirmar_nao_all_{pedido['ID_Pedido']}", use_container_width=True):
                    # Remove flag de confirmação
                    esquecer_exclusao(int(pedido['ID_Pedido']), f"confirmar_exclusao_all_{pedido['ID_Pedido']}")
                    st.rerun()


def render():
    cabecalho("Gerenciar tudo", "Pedidos a entregar e cancelados. Os entregues ficam no Histórico.")

    df = st.session_state.pedidos

    if not df.empty:
        c_b, c_o = st.columns([3, 1.3], vertical_alignment="bottom")
        busca = c_b.text_input("Buscar", placeholder="Nome do cliente ou número do pedido", key="busca_cliente_todos")
        f_ordem = c_o.selectbox("Ordenar por", list(_ORDENS), key="ger_ordem_v2")

        with st.expander("Filtros", icon=":material/filter_list:", expanded=False):
            col_f1, col_f2, col_f3 = st.columns(3)
            f_status = col_f1.multiselect("Status", OPCOES_STATUS, default=OPCOES_STATUS)
            f_pagto = col_f2.multiselect("Pagamento", OPCOES_PAGAMENTO, default=OPCOES_PAGAMENTO)
            with col_f3:
                f_periodo = st.selectbox("Período", _PERIODOS, key="ger_periodo_v2")
                f_data_especifica = (st.date_input("Data", value=hoje_brasil(), format="DD/MM/YYYY", key="ger_data_especifica")
                                     if f_periodo == "Data específica" else None)
            f_carac = st.pills("Características", list(_CARACTERISTICAS), selection_mode="multi", key="ger_caracteristicas")

        # Aplica filtros (entregues ficam no Histórico)
        df_view = df[df['Status'] != "✅ Entregue"]
        df_view = df_view[df_view['Status'].isin(f_status) & df_view['Pagamento'].isin(f_pagto)]
        for rotulo in f_carac or []:
            coluna, esperado = _CARACTERISTICAS[rotulo]
            if coluna in df_view.columns:
                df_view = df_view[(df_view[coluna] == True) == esperado]
        if busca and busca.strip():
            termo = nome_busca(busca)
            df_view = df_view[df_view['Cliente'].map(nome_busca).str.contains(termo, regex=False, na=False) |
                              df_view['ID_Pedido'].astype(str).str.contains(termo, regex=False, na=False)]
        df_view = _ordenar(_no_periodo(df_view, f_periodo, f_data_especifica), f_ordem)

        # Cartões: quantidades são neutras, dinheiro é verde (vermelho só o que falta receber)
        ativos = df_view[~df_view['Status'].str.contains("Cancelado", na=False)]
        faturamento, a_receber = totais_financeiros(df_view)
        n_cancel = len(df_view) - len(ativos)
        with st.container(key="kpis"):
            k1, k2, k3, k4 = st.columns(4)
            k1.markdown(cartao('sacola', 'laranja', len(ativos), "Pedidos a entregar",
                               f"{n_cancel} cancelado(s)" if n_cancel else ""), unsafe_allow_html=True)
            k2.markdown(cartao('panela', 'neutro', f"{kg(ativos['Caruru'].sum())} kg", "de caruru"), unsafe_allow_html=True)
            k3.markdown(cartao('panela', 'neutro', f"{kg(ativos['Bobo'].sum())} kg", "de bobó"), unsafe_allow_html=True)
            k4.markdown(cartao('R$', 'verde', _reais(faturamento), "Total",
                               f"{formatar_valor_br(a_receber)} a receber" if a_receber > 0 else "Tudo recebido",
                               'vermelho' if a_receber > 0 else 'verde'), unsafe_allow_html=True)

        if df_view.empty:
            st.info("Nenhum pedido encontrado com os filtros aplicados.")
        else:
            with st.container(border=True):
                with st.container(key="cab_tabela"):
                    for col, rotulo in zip(st.columns(_COLUNAS), ["Pedido", "Cliente", "Entrega", "Valor", "Status", "Ações"]):
                        alinhar = ' style="text-align:right"' if rotulo == "Valor" else ''
                        col.markdown(f'<div class="th"{alinhar}>{rotulo}</div>', unsafe_allow_html=True)
                pagina, restantes = paginar(df_view, "ger_limite")
                with st.container(key="lista_gerenciar"):
                    for n, (_, pedido) in enumerate(pagina.iterrows()):
                        _linha(pedido, n)
                mostrar_mais("ger_limite", restantes)

        st.divider()

        # WhatsApp rápido: resumo do pedido mais recente do cliente, com o saldo atualizado
        c1, _c2 = st.columns(2)
        with c1, st.container(border=True):
            st.markdown("**WhatsApp rápido**")
            if not df_view.empty:
                sel_cli = st.selectbox("Cliente", sorted(df_view['Cliente'].unique()), key="zap_cli")
                if sel_cli:
                    d = df_view[df_view['Cliente'] == sel_cli].iloc[-1]
                    _total, _recebido, saldo = resumo_pagamento(d)
                    msg = f"Olá, {sel_cli}! 🦐\n\nSeu pedido:\n"
                    if d['Caruru'] > 0:
                        msg += f"• {kg(d['Caruru'])} kg de caruru\n"
                    if d['Bobo'] > 0:
                        msg += f"• {kg(d['Bobo'])} kg de bobó\n"
                    msg += f"\n💵 Total: {formatar_valor_br(d['Valor'])}"
                    if saldo > 0:
                        if saldo < d['Valor']:
                            msg += f"\n📥 Falta pagar: {formatar_valor_br(saldo)}"
                        msg += f"\n\n📲 Pix: {CHAVE_PIX}"

                    link = gerar_link_whatsapp(d['Contato'], msg)
                    if link:
                        st.link_button("Enviar pelo WhatsApp", link, icon=":material/chat:", use_container_width=True)
                    else:
                        st.warning("Contato inválido ou não cadastrado.")
    else:
        st.info("Nenhum pedido cadastrado.")

    st.divider()

    # Backup
    with st.expander("Backup e restauração", icon=":material/save:"):
        st.markdown("**Fazer backup**")
        # O ZIP é montado só no clique (callable): montá-lo a cada interação da tela
        # relia pedidos, clientes e histórico inteiros do banco em toda busca ou filtro.
        from database import exportar_backup_zip
        st.download_button(
            "Baixar backup completo (ZIP)",
            exportar_backup_zip,
            f"backup_caruru_{hoje_brasil()}.zip",
            "application/zip"
        )

        st.markdown("**Restaurar pedidos**")
        up = st.file_uploader("Arquivo de pedidos (CSV)", type="csv", key="rest_ped")
        if up and st.button("Restaurar pedidos", icon=":material/warning:"):
            try:
                if getattr(up, 'size', 0) > 5 * 1024 * 1024:
                    st.error(f"Arquivo muito grande ({up.size/1024/1024:.1f} MB). Limite: 5 MB.")
                    st.stop()
                from integridade import validar_pedidos
                df_n = validar_pedidos(pd.read_csv(up, dtype=str, keep_default_na=False))
                if len(df_n) > 10_000:
                    st.error(f"CSV com {len(df_n):,} linhas excede o limite de 10.000.")
                    st.stop()

                # Valida schema usando a fonte única (config) — preserva
                # Entrada, Vegano e Delivery na restauração (evita perda de dados).
                colunas_faltantes = set(COLUNAS_PEDIDOS_OBRIGATORIAS) - set(df_n.columns.tolist())
                if colunas_faltantes:
                    st.error(f"CSV inválido. Colunas obrigatórias faltando: {', '.join(sorted(colunas_faltantes))}")
                else:
                    # Adiciona colunas opcionais que faltarem, com seus defaults
                    for col_opcional, default in COLUNAS_PEDIDOS_OPCIONAIS_DEFAULTS.items():
                        if col_opcional not in df_n.columns:
                            df_n[col_opcional] = default

                    # Reordena para a ordem canônica completa
                    df_n = df_n[[c for c in COLUNAS_PEDIDOS if c in df_n.columns]]

                    if not salvar_pedidos(df_n, substituir=True):
                        st.error("Não foi possível restaurar os pedidos. Tente novamente.")
                    else:
                        st.session_state.pedidos = carregar_pedidos()
                        st.toast("Backup restaurado.", icon=":material/check_circle:")
                        st.rerun()
            except Exception as e:
                st.error(f"Erro: {e}")
