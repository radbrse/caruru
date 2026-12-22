import streamlit as st

from ui import cabecalho
import pandas as pd
from datetime import time

from config import logger, hoje_brasil, OPCOES_STATUS, obter_preco_base
from utils import calcular_total


def render():
    cabecalho("Novo pedido", "Cliente, itens e pagamento. A data é confirmada antes de salvar.")
    if 'cliente_pendente' in st.session_state:
        nome, contato = st.session_state['cliente_pendente']
        st.warning(f'Pedido já salvo. Falta concluir o cadastro de {nome}.')
        if st.button('Concluir cadastro pendente'):
            from pedidos import sincronizar_dados_cliente
            ok, mensagem, _ = sincronizar_dados_cliente(nome, contato)
            if ok:
                del st.session_state['cliente_pendente']
                st.rerun()
            st.error(mensagem)

    # Versão do formulário: incrementar força TODOS os widgets do form a reinicializar
    # com seus valores default. É o único mecanismo confiável no Streamlit para reset de
    # form — deletar chaves do session_state não garante que o React frontend descarte
    # o estado do componente na mesma passagem de renderização.
    if 'np_form_v' not in st.session_state:
        st.session_state.np_form_v = 0

    _v = st.session_state.np_form_v  # versão atual; só lê UMA vez por render

    # Keys do bloco "Cliente" (fora do form) que precisam ser resetadas após salvar.
    _CLIENTE_KEYS = [
        'toggle_novo_cliente', 'input_novo_cliente',
        'sel_cliente_novo', 'cliente_novo_index', 'np_cliente_anterior',
    ]

    def _limpar_form():
        # Incrementar a versão torna todas as chaves versioned obsoletas →
        # Streamlit cria novos componentes com os value= defaults.
        st.session_state.np_form_v = st.session_state.np_form_v + 1

    def _limpar_cliente():
        for k in _CLIENTE_KEYS:
            st.session_state.pop(k, None)

    # Botão para limpar o formulário
    col_titulo, col_limpar = st.columns([4, 1])
    with col_limpar:
        if st.button("🔄 Limpar", help="Limpar todos os campos do formulário", key="btn_limpar_novo_pedido"):
            st.session_state.pop('resetar_cliente_novo', None)
            _limpar_cliente()
            _limpar_form()
            st.rerun()

    # Verifica se deve resetar (após salvar pedido com sucesso via dialog)
    if st.session_state.get('resetar_cliente_novo', False):
        _limpar_cliente()
        _limpar_form()
        st.session_state.resetar_cliente_novo = False
        logger.info("Formulário de novo pedido resetado com sucesso")
        # Atualiza _v para refletir a nova versão gerada por _limpar_form()
        _v = st.session_state.np_form_v

    # Inicializa índice do cliente (sempre volta para 0 = "-- Selecione --")
    if 'cliente_novo_index' not in st.session_state:
        st.session_state.cliente_novo_index = 0

    # Carrega lista de clientes
    try:
        clis = sorted(st.session_state.clientes['Nome'].astype(str).unique().tolist())
    except Exception as e:
        logger.warning(f"Erro ao carregar lista de clientes: {e}")
        clis = []

    lista_clientes = ["-- Selecione --"] + clis

    st.markdown("### Cliente")

    col_cliente, col_novo = st.columns([4, 1])
    with col_novo:
        eh_novo = st.toggle("✍️ Novo", key="toggle_novo_cliente", help="Ativar para digitar um nome que não está cadastrado")

    contato_cliente = ""
    if eh_novo:
        with col_cliente:
            c_sel = st.text_input(
                "👤 Nome do Novo Cliente",
                placeholder="Digite o nome completo...",
                key="input_novo_cliente"
            ).strip()
        if c_sel:
            st.info("💡 Este cliente será cadastrado automaticamente ao salvar o pedido.")
    else:
        with col_cliente:
            # Selectbox do cliente FORA do form para poder buscar o contato
            c_sel = st.selectbox(
                "👤 Nome do Cliente",
                lista_clientes,
                index=st.session_state.cliente_novo_index,
                key="sel_cliente_novo"
            )

        # Busca o contato do cliente selecionado
        if c_sel and c_sel != "-- Selecione --":
            try:
                res = st.session_state.clientes[st.session_state.clientes['Nome'] == c_sel]
                if not res.empty:
                    contato_cliente = str(res.iloc[0]['Contato']) if pd.notna(res.iloc[0]['Contato']) else ""
            except Exception as e:
                logger.warning(f"Erro ao buscar contato do cliente '{c_sel}': {e}")
                contato_cliente = ""
        else:
            c_sel = ""  # Reseta para vazio se for "-- Selecione --"

    if not c_sel:
        st.info("💡 Selecione um cliente cadastrado ou ative '✍️ Novo' para digitar um nome novo.")
    else:
        st.success(f"📱 Contato encontrado: **{contato_cliente}**" if contato_cliente else "⚠️ Cliente sem telefone cadastrado")

    st.markdown("### Dados do pedido")

    # Auto-preenche o WhatsApp quando o cliente selecionado muda (antes do form instanciar o widget).
    # Usa a chave versionada para que o pré-preenchimento funcione independente da versão do form.
    if not eh_novo and st.session_state.get('np_cliente_anterior') != c_sel:
        st.session_state['np_cliente_anterior'] = c_sel
        st.session_state[f'np_contato_{_v}'] = contato_cliente
    elif eh_novo and st.session_state.get('np_cliente_anterior'):
        # Saiu de um cliente cadastrado para digitar um nome novo: o telefone que
        # estava preenchido é do outro cliente e não pode ir para este cadastro.
        st.session_state['np_cliente_anterior'] = ''
        st.session_state[f'np_contato_{_v}'] = ''

    # Tela aberta na virada do dia: a data guardada ficaria antes do mínimo e o
    # Streamlit derrubaria a tela.
    _data_guardada = st.session_state.get(f'np_data_{_v}')
    if _data_guardada is not None and _data_guardada < hoje_brasil():
        st.session_state[f'np_data_{_v}'] = hoje_brasil()

    # Form SEM clear_on_submit: os valores precisam sobreviver ao submit para que
    # "CORRIGIR DATA" no dialog devolva o formulário preenchido. O reset é feito
    # incrementando np_form_v (_limpar_form), que troca as chaves dos widgets e
    # força reinicialização pelo React na próxima renderização.
    with st.form(f"form_novo_pedido_{_v}"):
        c1, c2, c3 = st.columns(3)
        with c1:
            cont = st.text_input("📱 WhatsApp", placeholder="79999999999", key=f"np_contato_{_v}")
        with c2:
            dt = st.date_input("📅 Data Entrega", min_value=hoje_brasil(), format="DD/MM/YYYY", key=f"np_data_{_v}")
            # Mostra a data por extenso para confirmação visual
            meses = {
                1: "janeiro", 2: "fevereiro", 3: "março", 4: "abril",
                5: "maio", 6: "junho", 7: "julho", 8: "agosto",
                9: "setembro", 10: "outubro", 11: "novembro", 12: "dezembro"
            }
            dias_semana = {
                0: "segunda-feira", 1: "terça-feira", 2: "quarta-feira",
                3: "quinta-feira", 4: "sexta-feira", 5: "sábado", 6: "domingo"
            }
            dia_semana = dias_semana[dt.weekday()]
            data_extenso = f"{dia_semana}, {dt.day} de {meses[dt.month]} de {dt.year}"
            st.caption(f"📆 **{data_extenso}**")
        with c3:
            h_ent = st.time_input("⏰ Hora Retirada", value=time(12, 0), help="Horário que o cliente vai retirar o pedido", key=f"np_hora_{_v}")

        st.markdown("### Itens do pedido")
        c3, c4, c5 = st.columns(3)
        with c3:
            qc = st.number_input("🥘 Caruru (qtd)", min_value=0, max_value=999, step=1, value=0, key=f"np_caruru_{_v}")
        with c4:
            qb = st.number_input("🦐 Bobó (qtd)", min_value=0, max_value=999, step=1, value=0, key=f"np_bobo_{_v}")
        with c5:
            dc = st.number_input("💸 Desconto %", min_value=0, max_value=100, step=5, value=0, key=f"np_desconto_{_v}")

        # Preview do valor (dentro do form não atualiza em tempo real, mas mostra o cálculo)
        preco_atual = obter_preco_base()
        st.caption(f"💵 Preço unitário: R$ {preco_atual:.2f} | Cálculo: (Caruru + Bobó) × R$ {preco_atual:.2f} - Desconto%")

        ent = st.number_input(
            "💵 Entrada (R$)", min_value=0.0, step=10.0, value=0.0, format="%.2f",
            key=f"np_entrada_{_v}",
            help="Valor pago antecipadamente pelo cliente. O restante a receber é calculado automaticamente."
        )

        obs = st.text_area("📝 Observações", placeholder="Ex: Sem pimenta, entregar na portaria...", key=f"np_obs_{_v}")

        _PAGAMENTO_DISPLAY = ["💳 SELECIONAR", "✅ PAGO", "❌ NÃO PAGO", "🔸 METADE"]
        _PAGAMENTO_VALOR  = {"💳 SELECIONAR": None, "✅ PAGO": "PAGO", "❌ NÃO PAGO": "NÃO PAGO", "🔸 METADE": "METADE"}

        c6, c7 = st.columns(2)
        with c6:
            pg_display = st.selectbox("💳 Pagamento", _PAGAMENTO_DISPLAY, key=f"np_pagamento_{_v}")
        with c7:
            stt = st.selectbox("📊 Status", OPCOES_STATUS, key=f"np_status_{_v}")
        c8, c9 = st.columns(2)
        with c8:
            eh_extra = st.checkbox("⚡ Extra", help="Pedido fora da programação habitual", key=f"np_extra_{_v}")
            eh_delivery = st.checkbox("🛵 Delivery", help="Pedido será entregue (em vez de retirada)", key=f"np_delivery_{_v}")
        with c9:
            eh_vegano = st.checkbox("🌿 Vegano", help="Pedido sem ingredientes de origem animal", key=f"np_vegano_{_v}")
            eh_congelado = st.checkbox("❄️ Congelado", help="Pedido entregue congelado", key=f"np_congelado_{_v}")

        # Botão de salvar
        submitted = st.form_submit_button("💾 SALVAR PEDIDO", use_container_width=True, type="primary")

        if submitted:
            # Usa o cliente selecionado FORA do form
            cliente_final = c_sel if c_sel and c_sel != "-- Selecione --" else ""
            pg = _PAGAMENTO_VALOR[pg_display]

            if pg is None:
                st.error("❌ Selecione a forma de pagamento antes de salvar.")
            else:
                st.session_state.pedido_pendente = {
                    'cliente': cliente_final,
                    'caruru': qc,
                    'bobo': qb,
                    'data': dt,
                    'hora': h_ent,
                    'status': stt,
                    'pagamento': pg,
                    'contato': cont,
                    'desconto': dc,
                    'entrada': ent,
                    'observacoes': obs,
                    'extra': eh_extra,
                    'vegano': eh_vegano,
                    'delivery': eh_delivery,
                    'congelado': eh_congelado,
                }
                st.rerun()

    # Mostra toast de sucesso se pedido foi salvo
    if 'pedido_salvo_id' in st.session_state:
        st.toast(f"✅ Pedido #{st.session_state.pedido_salvo_id} criado com sucesso!", icon="✅")
        del st.session_state.pedido_salvo_id

    # Abre dialog modal de confirmação se há pedido pendente
    if 'pedido_pendente' in st.session_state and st.session_state.pedido_pendente:
        from dialogs import confirmar_data_pedido
        confirmar_data_pedido()

    # Mostrar valor estimado fora do form (para referência)
    st.divider()
    st.markdown("### Calculadora de valor")
    calc_c1, calc_c2, calc_c3, calc_c4 = st.columns(4)
    with calc_c1:
        calc_car = st.number_input("Caruru", min_value=0, max_value=999, step=1, value=0, key="calc_car")
    with calc_c2:
        calc_bob = st.number_input("Bobó", min_value=0, max_value=999, step=1, value=0, key="calc_bob")
    with calc_c3:
        calc_desc = st.number_input("Desc %", min_value=0, max_value=100, step=5, value=0, key="calc_desc")
    with calc_c4:
        valor_calc = calcular_total(calc_car, calc_bob, calc_desc)
        st.metric("Total", f"R$ {valor_calc:.2f}")
