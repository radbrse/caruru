import streamlit as st

from ui import cabecalho
import pandas as pd
from datetime import date, time

from config import logger, hoje_brasil, OPCOES_STATUS, obter_preco_base
from integridade import contem_busca
from utils import calcular_total, problema_data_entrega

_SEM_CLIENTE = "-- Selecione --"
_DATA_MINIMA, _DATA_MAXIMA = date.min, date.max


def _nomes_clientes(termo=""):
    nomes = pd.Series(sorted(st.session_state.clientes['Nome'].astype(str).unique()), dtype=object)
    return (nomes[contem_busca(nomes, termo)] if termo.strip() else nomes).tolist()


def _ao_buscar():
    """Mantém o cliente escolhido se ele combina com a busca; com um só resultado, já
    escolhe. Grava sempre: a lista de opções mudou e o Streamlit perderia a escolha."""
    nomes = _nomes_clientes(st.session_state.get('busca_cliente_novo') or "")
    atual = st.session_state.get('sel_cliente_novo')
    st.session_state['sel_cliente_novo'] = (
        atual if atual in nomes else nomes[0] if len(nomes) == 1 else _SEM_CLIENTE)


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

    def _limpar_form():
        # Incrementar a versão torna todas as chaves versioned obsoletas →
        # Streamlit cria novos componentes com os value= defaults.
        st.session_state.np_form_v = st.session_state.np_form_v + 1

    def _limpar_cliente():
        # Gravar o valor vazio (e não só apagar a chave) é o que limpa o campo no
        # navegador: apagando, a tela seguia com o cliente anterior escrito, sem
        # nenhum selecionado de fato.
        st.session_state['sel_cliente_novo'] = _SEM_CLIENTE
        st.session_state['toggle_novo_cliente'] = False
        st.session_state['input_novo_cliente'] = ""
        st.session_state['busca_cliente_novo'] = ""
        st.session_state.pop('np_cliente_anterior', None)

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

    st.markdown("### Cliente")

    col_cliente, col_novo = st.columns([4, 1])
    with col_novo:
        eh_novo = st.toggle("✍️ Novo", key="toggle_novo_cliente", help="Ativar para digitar um nome que não está cadastrado")

    contato_cliente = busca = ""
    clis = []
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
            # O filtro da própria lista compara letra por letra ("joao" não acha "JOÃO").
            busca = (st.text_input(
                "🔎 Buscar cliente",
                placeholder="Parte do nome, com ou sem acento",
                key="busca_cliente_novo", on_change=_ao_buscar
            ) or "").strip()
            try:
                clis = _nomes_clientes(busca)
            except Exception as e:
                logger.warning(f"Erro ao carregar lista de clientes: {e}")
            # Selectbox do cliente FORA do form para poder buscar o contato
            c_sel = st.selectbox(
                "👤 Nome do Cliente",
                [_SEM_CLIENTE] + clis,
                key="sel_cliente_novo"
            )

        # Busca o contato do cliente selecionado
        if c_sel and c_sel != _SEM_CLIENTE:
            try:
                res = st.session_state.clientes[st.session_state.clientes['Nome'] == c_sel]
                if not res.empty:
                    contato_cliente = str(res.iloc[0]['Contato']) if pd.notna(res.iloc[0]['Contato']) else ""
            except Exception as e:
                logger.warning(f"Erro ao buscar contato do cliente '{c_sel}': {e}")
                contato_cliente = ""
        else:
            c_sel = ""  # Reseta para vazio se for "-- Selecione --"

    if not c_sel and busca and not clis:
        st.warning(f"Nenhum cliente encontrado para “{busca}”. Confira o nome ou ative '✍️ Novo' para cadastrar.")
    elif not c_sel and busca:
        st.info(f"💡 {len(clis)} clientes encontrados para “{busca}”. Escolha na lista acima.")
    elif not c_sel:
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

    # A data nunca pode virar "hoje" sozinha. O Streamlit troca em silêncio o que não
    # aceita: no navegador, data abaixo do mínimo manda a última válida; no servidor,
    # data que ele não entende volta para o value= do campo. Por isso o campo não tem
    # mínimo em hoje, o value= é None e "hoje" é só o preenchimento inicial. O que a
    # pessoa digitou (ou None) chega até aqui e problema_data_entrega recusa.
    st.session_state.setdefault(f'np_data_{_v}', hoje_brasil())

    # Form SEM clear_on_submit: os valores precisam sobreviver ao submit para que
    # "CORRIGIR DATA" no dialog devolva o formulário preenchido. O reset é feito
    # incrementando np_form_v (_limpar_form), que troca as chaves dos widgets e
    # força reinicialização pelo React na próxima renderização.
    with st.form(f"form_novo_pedido_{_v}"):
        c1, c2, c3 = st.columns(3)
        with c1:
            cont = st.text_input("📱 WhatsApp", placeholder="79999999999", key=f"np_contato_{_v}")
        with c2:
            dt = st.date_input("📅 Data Entrega", value=None, min_value=_DATA_MINIMA, max_value=_DATA_MAXIMA,
                               format="DD/MM/YYYY", key=f"np_data_{_v}")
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
            cliente_final = c_sel if c_sel and c_sel != _SEM_CLIENTE else ""
            pg = _PAGAMENTO_VALOR[pg_display]
            problema_data = problema_data_entrega(dt)

            if problema_data:
                st.error(problema_data)
            elif pg is None:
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
