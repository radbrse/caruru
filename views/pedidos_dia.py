"""Página de Pedidos do Dia."""

import calendar as _calendario_py
import streamlit as st
import pandas as pd
from datetime import date, time
import time as time_module

from config import logger, hoje_brasil, agora_brasil, OPCOES_STATUS, OPCOES_PAGAMENTO
from utils import (formatar_valor_br, get_status_badge, get_saldo_html, get_whatsapp_link,
                   limpar_telefone, cliente_html, campo_kg, get_obs_icon)
from database import carregar_pedidos
from integridade import busca_pedido
from pedidos import (atualizar_pedido, excluir_pedido, pedir_exclusao, foto_exclusao, esquecer_exclusao,
                     foto_edicao, esquecer_edicao, campos_alterados, fechar_por_conflito, mostrar_conflito,
                     MUDOU_EM_OUTRA_SESSAO)
from telegram_format import kg
from financeiro import resumo_pagamento, totais_financeiros
from ui import cabecalho, quadro_dia, quadro_entregas, zebra

_DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
_DIAS_CURTOS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
_MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
          "outubro", "novembro", "dezembro"]

# Filtros da lista. "A entregar" é o padrão: é o que a cozinha acompanha no dia.
_FILTROS = {
    "A entregar": lambda d: d[~d['Status'].str.contains("Entregue|Cancelado", na=False)],
    "A receber": lambda d: d[d.apply(_tem_saldo, axis=1)] if not d.empty else d,
    "Delivery": lambda d: d[(d['Delivery'] == True) & ~d['Status'].str.contains("Entregue|Cancelado", na=False)],
    "Todos": lambda d: d,
}

# Marcas que podem ir para o início da lista ("Mostrar primeiro").
_MARCAS = {
    "Delivery": lambda d: d['Delivery'] == True,
    "Congelado": lambda d: d['Congelado'] == True,
    "Vegano": lambda d: d['Vegano'] == True,
    "Extra": lambda d: d['Extra'] == True,
    "Com observação": lambda d: d['Observacoes'].apply(lambda o: bool(get_obs_icon(o))),
}

_TODAS = "Todas as marcas"

_ORDENS = ["Hora (mais cedo)", "Hora (mais tarde)", "Valor (maior)", "Valor (menor)",
           "Cliente (A-Z)", "Cliente (Z-A)", "Status", "Número (maior)", "Número (menor)"]

# Proporções das colunas da lista: número, cliente, horário, valor, status, ações.
_COLUNAS = [0.62, 2.3, 0.65, 1.2, 1.4, 1.95]


def _tem_saldo(pedido):
    return "Cancelado" not in str(pedido['Status']) and resumo_pagamento(pedido)[2] > 0


def _hora(pedido):
    return pedido['Hora'].strftime('%H:%M') if isinstance(pedido['Hora'], time) else str(pedido['Hora'])[:5]


def _reais(valor):
    """Valor para o quadro do dia: os centavos só aparecem quando existem."""
    return formatar_valor_br(valor).removesuffix(",00")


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


def separar_marcados(df, marcas):
    """(com alguma das marcas, demais), cada parte na ordem em que veio.

    Cancelados nunca sobem: não pedem atenção de quem está preparando o dia.
    """
    if df.empty or not marcas:
        return df.iloc[0:0], df
    tem = pd.Series(False, index=df.index)
    for marca in marcas:
        tem |= _MARCAS[marca](df)
    tem &= ~df['Status'].str.contains("Cancelado", na=False)
    return df[tem], df[~tem]


def _contar_marcas(df):
    """[(ícone, quantidade, texto)] das marcas que aparecem nos pedidos."""
    contagens = [(icone, int(_MARCAS[marca](df).sum()), um, varios) for marca, icone, um, varios in (
        ("Delivery", "moto", "delivery", "delivery"), ("Congelado", "floco", "congelado", "congelados"),
        ("Vegano", "folha", "vegano", "veganos"), ("Extra", "estrela", "extra", "extras"),
        ("Com observação", "nota", "com observação", "com observação"))]
    return [(icone, n, um if n == 1 else varios) for icone, n, um, varios in contagens if n]


def _plural(n, um, varios):
    return f"{n} {um if n == 1 else varios}"


def _horarios(a_entregar, dia):
    """(próximo horário, quantos já passaram do horário) dos pedidos que faltam entregar no dia."""
    horas = [h for h in a_entregar['Hora'] if isinstance(h, time)]
    agora = agora_brasil()
    if dia < agora.date():
        return None, len(horas)
    if dia == agora.date():
        futuras = [h for h in horas if h >= time(agora.hour, agora.minute)]
    else:
        futuras = horas
    return (min(futuras).strftime('%H:%M') if futuras else None), len(horas) - len(futuras)


def _resumo_do_dia(ativos, a_entregar, dia, eh_hoje, cancelados=0):
    """Dois quadros separados: o que falta entregar (destaque) e os números do dia inteiro."""
    quando = "hoje" if eh_hoje else f"em {dia.strftime('%d/%m')}"
    total, falta = len(ativos), len(a_entregar)
    itens = [(icone, f"{kg(a_entregar[campo].sum())} kg", nome,
              f"em {_plural(int((a_entregar[campo] > 0).sum()), 'pedido', 'pedidos')}")
             for campo, icone, nome in (('Caruru', 'panela', "de caruru"), ('Bobo', 'camarao', "de bobó"))
             if a_entregar[campo].sum() > 0]
    proximo, passados = _horarios(a_entregar, dia)
    marcas = _contar_marcas(a_entregar)
    h_delivery = _horarios(a_entregar[a_entregar['Delivery'] == True], dia)[0]
    if h_delivery:
        marcas = [(i, n, f"{t} (próximo às {h_delivery})" if i == 'moto' else t) for i, n, t in marcas]
    st.markdown(quadro_entregas(quando, total, falta, itens, marcas, proximo, passados),
                unsafe_allow_html=True)

    vendido, a_receber = totais_financeiros(ativos)
    devendo = int(ativos.apply(_tem_saldo, axis=1).sum())
    st.markdown(quadro_dia(f"Resumo do dia inteiro{'' if eh_hoje else dia.strftime(' (%d/%m)')}", [
        ('sacola', 'neutro', total, "Total de pedidos",
         f"sem contar {_plural(cancelados, 'cancelado', 'cancelados')}" if cancelados
         else "entregues e a entregar" if falta else "todos entregues"),
        ('R$', 'verde', _reais(vendido), "Total vendido", "pago e a receber"),
        ('R$', 'vermelho' if a_receber > 0 else 'verde', _reais(a_receber), "Falta receber",
         f"de {_plural(devendo, 'pedido', 'pedidos')}" if a_receber > 0 else "tudo pago"),
    ]), unsafe_allow_html=True)


def _titulo_grupo(nome, df):
    """Título de um grupo da lista: quantos pedidos e quantos quilos (sem cancelados)."""
    ativos = df[~df['Status'].str.contains("Cancelado", na=False)]
    itens = [f"{kg(ativos[coluna].sum())} kg de {rotulo}"
             for coluna, rotulo in (("Caruru", "caruru"), ("Bobo", "bobó")) if ativos[coluna].sum() > 0]
    qtd = f"{len(df)} pedido{'s' if len(df) != 1 else ''}"
    st.markdown(f'<p class="grupo"><b>{nome}</b> {" · ".join([qtd] + itens)}</p>', unsafe_allow_html=True)


# ── Dias com pedidos: aviso de dia vazio, atalhos e calendário do mês ─────────
def dias_com_pedidos(df):
    """{data: (pedidos, a entregar)} de todos os dias com pedido; cancelados não contam."""
    if df.empty:
        return {}
    validos = df[df['Data'].apply(lambda d: isinstance(d, date))]
    ativos = validos[~validos['Status'].str.contains("Cancelado", na=False)]
    if ativos.empty:
        return {}
    total = ativos.groupby('Data').size()
    pend = ativos[~ativos['Status'].str.contains("Entregue", na=False)].groupby('Data').size()
    return {d: (int(n), int(pend.get(d, 0))) for d, n in total.items()}


def dia_mais_proximo(dias, referencia):
    """Próximo dia com pedidos depois de `referencia`; sem nenhum adiante, o último antes. None se não há."""
    adiante = [d for d in dias if d > referencia]
    if adiante:
        return min(adiante)
    antes = [d for d in dias if d < referencia]
    return max(antes) if antes else None


def _ir_para(dia):
    """Callback: troca o dia exibido (roda antes do seletor de data ser criado)."""
    st.session_state['data_pedidos_dia'] = dia
    st.session_state['cal_mes'] = (dia.year, dia.month)


def _mudar_mes(passo):
    ano, mes = st.session_state['cal_mes']
    mes += passo
    if mes < 1:
        ano, mes = ano - 1, 12
    elif mes > 12:
        ano, mes = ano + 1, 1
    st.session_state['cal_mes'] = (ano, mes)


def _rotulo_dia(d, dias):
    return f"{_DIAS_CURTOS[d.weekday()]} {d.strftime('%d/%m')} · {dias[d][1]}"


def _proximos_dias(dias, selecionado):
    """Atalho: próximos dias (de hoje em diante) com pedidos a entregar."""
    hoje = hoje_brasil()
    proximos = sorted(d for d, (_, pend) in dias.items() if d >= hoje and pend and d != selecionado)[:5]
    if not proximos:
        return
    rotulos = {_rotulo_dia(d, dias): d for d in proximos}

    def _escolher():
        escolha = st.session_state.get('atalho_proximos_dias')
        if escolha in rotulos:
            _ir_para(rotulos[escolha])
        st.session_state['atalho_proximos_dias'] = None

    st.pills("Próximos dias com pedidos a entregar", list(rotulos), key="atalho_proximos_dias",
             on_change=_escolher, help="Número depois do ponto: pedidos a entregar no dia")


def _calendario(dias, selecionado):
    """Mês em grade; cada dia é um botão. Cor = estado: azul com entregas pendentes,
    verde com tudo entregue, laranja o dia escolhido; hoje tem contorno."""
    hoje = hoje_brasil()
    if st.session_state.get('cal_ref') != selecionado or 'cal_mes' not in st.session_state:
        st.session_state['cal_ref'] = selecionado
        st.session_state['cal_mes'] = (selecionado.year, selecionado.month)
    ano, mes = st.session_state['cal_mes']
    # Com on_change="rerun" o expander guarda se está aberto: fechado, a grade
    # (uns 100 elementos) não é montada e os cliques no resto da tela ficam leves.
    caixa = st.expander(":material/calendar_month: Calendário de pedidos", key="cal_aberto", on_change="rerun")
    if not caixa.open:
        return
    with caixa:
        with st.container(key="cal_topo"):
            n1, n2, n3, n4 = st.columns([1, 4, 1, 1.6], vertical_alignment="center")
            n1.button("", icon=":material/chevron_left:", key="calnav_ant", on_click=_mudar_mes, args=(-1,),
                      help="Mês anterior", use_container_width=True)
            n2.markdown(f'<div class="cal-mes">{_MESES[mes - 1].capitalize()} {ano}</div>', unsafe_allow_html=True)
            n3.button("", icon=":material/chevron_right:", key="calnav_prox", on_click=_mudar_mes, args=(1,),
                      help="Próximo mês", use_container_width=True)
            n4.button("Hoje", key="calnav_hoje", on_click=_ir_para, args=(hoje,), use_container_width=True)
        with st.container(key="calendario"):
            for col, nome in zip(st.columns(7), ["dom", "seg", "ter", "qua", "qui", "sex", "sáb"]):
                col.markdown(f'<div class="cal-sem">{nome}</div>', unsafe_allow_html=True)
            for semana in _calendario_py.Calendar(firstweekday=6).monthdatescalendar(ano, mes):
                for col, d in zip(st.columns(7), semana):
                    if d.month != mes:
                        col.markdown('<div class="cal-fora"></div>', unsafe_allow_html=True)
                        continue
                    total, pend = dias.get(d, (0, 0))
                    estado = 'sel' if d == selecionado else 'pend' if pend else 'feito' if total else 'livre'
                    dica = (f"{total} pedido(s)" + (f", {pend} a entregar" if pend else ", todos entregues")
                            if total else None)
                    col.button(str(d.day), key=f"cald_{estado}{'_hoje' if d == hoje else ''}_{d.isoformat()}",
                               on_click=_ir_para, args=(d,), help=dica, type="tertiary", use_container_width=True)
        no_mes = sum(1 for d in dias if (d.year, d.month) == (ano, mes))
        st.markdown(
            '<div class="cal-legenda"><span class="pend"></span>entregas pendentes'
            '<span class="feito"></span>tudo entregue<span class="hoje"></span>hoje'
            f'<em>{no_mes} dia(s) com pedidos neste mês</em></div>', unsafe_allow_html=True)


def _cliente_html(pedido, pid):
    return cliente_html(pedido, f"#{pid} às {_hora(pedido)}")


def render():
    df = st.session_state.pedidos

    # Tela aberta na virada do dia: quem estava em "hoje" passa para o novo hoje.
    hoje, visto = hoje_brasil(), st.session_state.get('hoje_pedidos_dia')
    if 'data_pedidos_dia' not in st.session_state or (visto != hoje and st.session_state['data_pedidos_dia'] == visto):
        st.session_state['data_pedidos_dia'] = hoje
    st.session_state['hoje_pedidos_dia'] = hoje
    dias = dias_com_pedidos(df)

    col_tit, col_data = st.columns([3, 1], vertical_alignment="bottom")
    with col_data:
        dt_filter = st.date_input("Data", format="DD/MM/YYYY", key="data_pedidos_dia")
    eh_hoje = dt_filter == hoje_brasil()
    with col_tit:
        if eh_hoje:
            hora = agora_brasil().hour
            cabecalho("Bom dia!" if hora < 12 else "Boa tarde!" if hora < 18 else "Boa noite!",
                      "Bem-vindo ao Cantinho do Caruru")
        else:
            cabecalho("Pedidos do dia", f"{_DIAS[dt_filter.weekday()].capitalize()}, {dt_filter.strftime('%d/%m/%Y')}")

    _proximos_dias(dias, dt_filter)
    _calendario(dias, dt_filter)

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
    if ativos.empty:
        proximo = dia_mais_proximo(dias, dt_filter)
        if proximo is not None:
            total, pend = dias[proximo]
            quando = "Próximo dia com pedidos" if proximo > dt_filter else "Último dia com pedidos"
            detalhe = f"{total} pedido(s)" + (f", {pend} a entregar" if pend else "")
            c_av, c_ir = st.columns([3, 1], vertical_alignment="center")
            c_av.info(f"Nenhum pedido para {'hoje' if eh_hoje else dt_filter.strftime('%d/%m/%Y')}. "
                      f"{quando}: **{_DIAS[proximo.weekday()]}, {proximo.strftime('%d/%m')}** ({detalhe}).",
                      icon=":material/event:")
            c_ir.button(f"Ver {proximo.strftime('%d/%m')}", key="ir_dia_mais_proximo", on_click=_ir_para,
                        args=(proximo,), type="primary", icon=":material/arrow_forward:", use_container_width=True)
    a_entregar = ativos[~ativos['Status'].str.contains("Entregue", na=False)]

    if not ativos.empty:
        _resumo_do_dia(ativos, a_entregar, dt_filter, eh_hoje, cancelados=len(df_dia) - len(ativos))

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

        c_m, c_so = st.columns([3.6, 1.3], vertical_alignment="bottom")
        with c_m:
            escolhidas = st.pills("Mostrar primeiro", [_TODAS, *_MARCAS], selection_mode="multi", key="primeiro_pedidos_dia",
                                  help="Os pedidos com a marca escolhida vão para o início da lista. Pode "
                                       "escolher mais de uma, ou todas de uma vez.")
        todas = _TODAS in (escolhidas or [])
        marcas = [m for m in _MARCAS if todas or m in (escolhidas or [])]
        so_marcados = False
        if marcas:
            with c_so:
                so_marcados = st.toggle("Só estes", key="so_marcados_pedidos_dia",
                                        help="Esconde os pedidos sem as marcas escolhidas")

        df_lista = _FILTROS[filtro](df_dia)
        if busca and busca.strip():
            df_lista = busca_pedido(df_lista, busca)
        df_lista = _ordenar(df_lista, ordem)

        nome_marcas = "Com alguma marca" if todas else " ou ".join(marcas)
        primeiros, demais = separar_marcados(df_lista, marcas)
        if so_marcados:
            df_lista = demais = primeiros

        if df_lista.empty:
            st.info(f"Nenhum pedido em \"{filtro}\"{f' ({nome_marcas})' if so_marcados else ''} "
                    f"para {dt_filter.strftime('%d/%m/%Y')}.")
        else:
            with st.container(key="cab_tabela"):
                for col, rotulo in zip(st.columns(_COLUNAS), ["Pedido", "Cliente", "Horário", "Valor", "Status", "Ações"]):
                    alinhar = ' style="text-align:right"' if rotulo == "Valor" else ''
                    col.markdown(f'<div class="th"{alinhar}>{rotulo}</div>', unsafe_allow_html=True)
            with st.container(key="lista_dia"):
                if not marcas:
                    grupos = [("", df_lista)]
                elif so_marcados:
                    grupos = [(nome_marcas, primeiros)]
                else:
                    grupos = [(nome_marcas, primeiros), ("Demais pedidos", demais)]
                n = 0
                for nome, grupo in grupos:
                    if nome == nome_marcas and marcas and grupo.empty:
                        st.caption("Nenhum pedido desta lista tem "
                                   + ("alguma marca." if todas else f"a marca {nome_marcas}."))
                        continue
                    if grupo.empty:
                        continue
                    if nome:
                        _titulo_grupo(nome, grupo)
                    for _, pedido in grupo.iterrows():
                        _linha(pedido, n)
                        n += 1

    with st.expander(":material/bug_report: Diagnóstico de dados", expanded=False):
        st.write(f"**Total de pedidos em sessão:** {len(df)}")
        st.write(f"**Tipo da coluna Data:** `{df['Data'].dtype}`")
        st.write(f"**Filtro selecionado:** `{dt_filter}` (tipo: `{type(dt_filter).__name__}`)")
        st.write("**Amostra de valores na coluna Data:**")
        for val in df['Data'].dropna().head(5):
            st.write(f"  - `{val}` → tipo: `{type(val).__name__}`")
        st.write(f"**Comparação direta (==):** {int((df['Data'] == dt_filter).sum())} match(es)")
        st.write(f"**Comparação type-safe (str):** {int(df['Data'].apply(_data_eq).sum())} match(es)")


def _linha(pedido, n=0):
    pid = int(pedido['ID_Pedido'])
    status = pedido['Status']
    encerrado = status in ("✅ Entregue", "🚫 Cancelado")
    with st.container(key=f"linha_{pid}{'_feito' if encerrado else ''}{zebra(n)}"):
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
                        esquecer_edicao('dia')
                        st.session_state['pedido_em_edicao_dia_id'] = None if aberto else pid
                        st.rerun()
                    telefone = limpar_telefone(pedido.get('Contato', ''))
                    if len(telefone) >= 10:
                        st.link_button("WhatsApp", f"https://wa.me/55{telefone}", icon=":material/chat:",
                                       use_container_width=True)
                    if st.button("Excluir", icon=":material/delete:", key=f"excluir_{pid}", use_container_width=True):
                        pedir_exclusao(pid, f"confirmar_exclusao_{pid}")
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
                linhas = [f"**Caruru:** {kg(pedido['Caruru'])} kg", f"**Bobó:** {kg(pedido['Bobo'])} kg",
                          f"**Desconto:** {pedido['Desconto']:.0f}%", f"**Valor total:** {formatar_valor_br(pedido['Valor'])}"]
                _ent_det = float(pedido.get('Entrada', 0.0) or 0.0)
                if _ent_det > 0:
                    linhas += [f"**Entrada:** {formatar_valor_br(_ent_det)}"]
                if _tem_saldo(pedido):
                    linhas += [f"**Falta receber:** {formatar_valor_br(resumo_pagamento(pedido)[2])}"]
                linhas += [f"**Pagamento:** {pedido['Pagamento']}"]
                st.markdown("  \n".join(linhas))
                st.markdown(get_status_badge(pedido['Status']), unsafe_allow_html=True)
            if pedido['Observacoes']:
                st.markdown("**Observações:**")
                st.info(pedido['Observacoes'])
            if st.button("Fechar", icon=":material/close:", key=f"fechar_vis_{pid}", use_container_width=True):
                st.session_state[f"visualizar_{pid}"] = False
                st.rerun()

    mostrar_conflito(pid, 'dia')

    if st.session_state.get('pedido_em_edicao_dia_id') == pid:
        with st.expander("Editar pedido", expanded=True, icon=":material/edit:"):
            id_em_edicao_dia = st.session_state['pedido_em_edicao_dia_id']
            _match_dia = st.session_state.pedidos[st.session_state.pedidos['ID_Pedido'] == id_em_edicao_dia]
            if _match_dia.empty:
                st.warning(f"Pedido #{id_em_edicao_dia} não está mais disponível.")
                st.session_state['pedido_em_edicao_dia_id'] = None
                esquecer_edicao('dia')
                st.stop()
            pedido_atual = foto_edicao(id_em_edicao_dia, 'dia')
            if not pedido_atual.equals(_match_dia.iloc[0]):
                st.warning("Este pedido mudou depois que você abriu a edição (outro aparelho ou outra tela). "
                           "Só os campos que você alterar serão gravados.", icon=":material/sync_problem:")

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
                    novo_caruru = st.number_input("Caruru (kg)", **campo_kg(pedido_atual['Caruru']),
                                                  key=f"car_{pid}")
                with edit_col5:
                    novo_bobo = st.number_input("Bobó (kg)", **campo_kg(pedido_atual['Bobo']),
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
                    novo_congelado = st.checkbox("Congelado", value=bool(pedido_atual.get('Congelado', False)), key=f"congelado_edit_{pid}")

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
                            "Congelado": novo_congelado,
                        }
                        campos = campos_alterados(pedido_atual, campos)
                        if alterar_hora_ent:
                            campos["Hora_Entrega"] = nova_hora_ent
                        sucesso, msg = (atualizar_pedido(id_em_edicao_dia, campos, esperado=pedido_atual) if campos
                                        else (True, ""))
                        if sucesso:
                            st.toast(f"Pedido #{id_em_edicao_dia} atualizado!" if campos else "Nada mudou no pedido.", icon="✅")
                            st.session_state['pedido_em_edicao_dia_id'] = None
                            esquecer_edicao('dia')
                            st.rerun()
                        else:
                            if MUDOU_EM_OUTRA_SESSAO in msg:
                                fechar_por_conflito(id_em_edicao_dia, 'dia', 'pedido_em_edicao_dia_id', msg)
                            st.error(msg)

                if cancelar:
                    st.session_state['pedido_em_edicao_dia_id'] = None
                    esquecer_edicao('dia')
                    st.rerun()

                if excluir:
                    pedir_exclusao(id_em_edicao_dia, f"confirmar_exclusao_{id_em_edicao_dia}")
                    st.rerun()

    if st.session_state.get(f"confirmar_exclusao_{pid}", False):
        st.warning(f"Excluir o pedido #{pid} de {pedido['Cliente']}? Ele fica 30 dias na lixeira (Manutenção → Lixeira).", icon=":material/warning:")
        col_conf_del1, col_conf_del2 = st.columns(2)
        with col_conf_del1:
            if st.button("Sim, excluir", icon=":material/delete:", key=f"confirmar_sim_{pid}", use_container_width=True, type="primary"):
                foto = foto_exclusao(pid)
                if foto is None:
                    sucesso, msg = False, "Abra a confirmação de exclusão de novo."
                else:
                    sucesso, msg = excluir_pedido(pid, "Excluído via interface", esperado=foto)
                esquecer_exclusao(pid)
                if sucesso:
                    for key in [f"editando_{pid}", f"visualizar_{pid}", f"confirmar_exclusao_{pid}", f"form_edit_{pid}"]:
                        st.session_state.pop(key, None)
                    if st.session_state.get('pedido_em_edicao_dia_id') == pid:
                        st.session_state['pedido_em_edicao_dia_id'] = None
                    time_module.sleep(0.5)
                    st.session_state.pedidos = carregar_pedidos()
                    st.toast(f"Pedido #{pid} excluído. Fica 30 dias na lixeira.", icon="🗑️")
                    logger.info(f"✅ Pedido {pid} excluído via Pedidos do Dia - Total restante: {len(st.session_state.pedidos)}")
                    st.rerun()
                else:
                    st.error(msg)
                    logger.error(f"❌ Falha ao excluir pedido {pid}: {msg}")
                    st.session_state.pop(f"confirmar_exclusao_{pid}", None)
        with col_conf_del2:
            if st.button("Cancelar", key=f"confirmar_nao_{pid}", use_container_width=True):
                esquecer_exclusao(pid, f"confirmar_exclusao_{pid}")
                st.rerun()
