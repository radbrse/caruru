"""
Módulo de Diálogos Modais
Contém funções de diálogo reutilizáveis para confirmações e interações.
"""

import streamlit as st
from config import hoje_brasil
from utils import formatar_valor_br, calcular_total, get_whatsapp_link
from financeiro import resumo_pagamento
from pedidos import criar_pedido


def resumo_confirmacao(valor_total, pagamento, entrada):
    """(recebido, falta) para a confirmação do pedido, ou None se nada foi pago.

    Usa financeiro.resumo_pagamento, a mesma conta das outras telas: PAGO quita
    o pedido mesmo com entrada parcial.
    """
    entrada = float(entrada or 0.0)
    if entrada <= 0 and pagamento not in ('PAGO', 'METADE'):
        return None
    _total, recebido, falta = resumo_pagamento({'Valor': valor_total, 'Pagamento': pagamento, 'Entrada': entrada})
    return recebido, falta


def _descartar_pendente():
    """Fechou no X, no Esc ou tocando fora: vale o mesmo que "Corrigir data".

    Sem isso o pedido pendente ficava guardado e a janela reabria no clique
    seguinte com a data antiga, por cima do que a pessoa já tinha corrigido.
    """
    st.session_state.pop('pedido_pendente', None)


@st.dialog("⚠️ CONFIRMAR DATA DO PEDIDO", width="large", on_dismiss=_descartar_pendente)
def confirmar_data_pedido():
    """Dialog modal para confirmação de data antes de salvar pedido."""
    if 'pedido_pendente' not in st.session_state or not st.session_state.pedido_pendente:
        st.error("Erro: Nenhum pedido pendente")
        return

    pedido_temp = st.session_state.pedido_pendente
    dt_temp = pedido_temp['data']

    # Formata a data por extenso
    meses_nome = {
        1: "janeiro", 2: "fevereiro", 3: "março", 4: "abril",
        5: "maio", 6: "junho", 7: "julho", 8: "agosto",
        9: "setembro", 10: "outubro", 11: "novembro", 12: "dezembro"
    }
    dias_semana = {
        0: "segunda-feira", 1: "terça-feira", 2: "quarta-feira",
        3: "quinta-feira", 4: "sexta-feira", 5: "sábado", 6: "domingo"
    }
    dia_semana = dias_semana[dt_temp.weekday()]
    data_formatada = f"{dia_semana}, {dt_temp.day} de {meses_nome[dt_temp.month]} de {dt_temp.year}"

    # Mensagem destacada baseada na data
    if dt_temp == hoje_brasil():
        st.success("### 📅 Data selecionada: **HOJE**")
        st.markdown(f"**{data_formatada}**")
    else:
        dias_diferenca = (dt_temp - hoje_brasil()).days
        if dias_diferenca == 1:
            st.warning("### 📅 Data selecionada: **AMANHÃ**")
        else:
            st.warning(f"### 📅 Data selecionada: **DAQUI A {dias_diferenca} DIAS**")
        st.markdown(f"**{data_formatada}**")

    st.divider()

    # Resumo do pedido
    st.markdown("### 📋 Resumo do Pedido")
    col_resumo1, col_resumo2 = st.columns(2)

    with col_resumo1:
        st.markdown(f"""
        **👤 Cliente:** {pedido_temp['cliente']}
        **⏰ Hora:** {pedido_temp['hora'].strftime('%H:%M')}
        """)
        st.markdown(f"**Contato:** {get_whatsapp_link(pedido_temp['contato'])}", unsafe_allow_html=True)

    with col_resumo2:
        valor_total = calcular_total(pedido_temp['caruru'], pedido_temp['bobo'], pedido_temp['desconto'])
        st.markdown(f"""
        **🥘 Caruru:** {pedido_temp['caruru']} kg
        **🦐 Bobó:** {pedido_temp['bobo']} kg
        **💰 Valor:** {formatar_valor_br(valor_total)}
        """)

    if pedido_temp['desconto'] > 0:
        st.info(f"💸 Desconto aplicado: {pedido_temp['desconto']}%")

    _resumo = resumo_confirmacao(valor_total, pedido_temp.get('pagamento'), pedido_temp.get('entrada', 0.0))
    if _resumo:
        _recebido, _falta = _resumo
        st.success(
            f"💵 Recebido: {formatar_valor_br(_recebido)}  •  "
            f"📥 Falta receber: {formatar_valor_br(_falta)}"
        )

    if pedido_temp['observacoes']:
        st.markdown(f"**📝 Obs:** {pedido_temp['observacoes']}")

    st.divider()
    st.markdown("### ⚠️ A data está correta?")

    col_confirma, col_cancela = st.columns(2)

    with col_confirma:
        if st.button("✅ SIM, SALVAR PEDIDO", use_container_width=True, type="primary", key="btn_confirmar_data_pedido"):
            # Salva o pedido
            id_criado, erros, avisos = criar_pedido(
                cliente=pedido_temp['cliente'],
                caruru=pedido_temp['caruru'],
                bobo=pedido_temp['bobo'],
                data=pedido_temp['data'],
                hora=pedido_temp['hora'],
                status=pedido_temp['status'],
                pagamento=pedido_temp['pagamento'],
                contato=pedido_temp['contato'],
                desconto=pedido_temp['desconto'],
                observacoes=pedido_temp['observacoes'],
                extra=pedido_temp.get('extra', False),
                vegano=pedido_temp.get('vegano', False),
                delivery=pedido_temp.get('delivery', False),
                congelado=pedido_temp.get('congelado', False),
                entrada=pedido_temp.get('entrada', 0.0)
            )

            if erros:
                for erro in erros:
                    st.error(erro)
            else:
                # Limpa o pedido pendente
                del st.session_state.pedido_pendente
                # Seta flag para resetar o cliente na próxima execução
                st.session_state.resetar_cliente_novo = True
                st.session_state.pedido_salvo_id = id_criado  # Guarda ID para toast
                st.rerun()

    with col_cancela:
        if st.button("❌ CORRIGIR DATA", use_container_width=True, key="btn_corrigir_data_pedido"):
            # Fecha o dialog e volta para o formulário, que continua preenchido
            # (o form de novo_pedido.py não usa clear_on_submit justamente para isso)
            del st.session_state.pedido_pendente
            st.rerun()
