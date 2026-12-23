"""21.14: a data escolhida em Novo pedido nunca é trocada pelo app."""
from datetime import date, timedelta

import pytest

from config import hoje_brasil
from test_sessao import _sessao, base  # noqa: F401

pytestmark = pytest.mark.usefixtures('base')


def _novo(at=None):
    at = at or _sessao()
    at.run()
    at.radio(key='menu_tela').set_value('novo').run()
    assert not at.exception
    return at


def _salvar(at, data, cliente='Ana'):
    """Preenche e clica em SALVAR PEDIDO (abre a confirmação se a data servir)."""
    v = at.session_state['np_form_v']
    at.selectbox(key='sel_cliente_novo').set_value(cliente).run()
    at.date_input(key=f'np_data_{v}').set_value(data)
    at.number_input(key=f'np_caruru_{v}').set_value(2)
    at.selectbox(key=f'np_pagamento_{v}').set_value('❌ NÃO PAGO')
    next(b for b in at.button if b.label == '💾 SALVAR PEDIDO').click().run()
    assert not at.exception
    return at


def _confirmacao_aberta(at):
    return any(b.key == 'btn_confirmar_data_pedido' for b in at.button)


def _pedidos():
    import database
    return database.carregar_pedidos()


def _criar(data):
    from pedidos import criar_pedido
    return criar_pedido('Ana', 1, 0, data, '12:00', '🔴 Pendente', 'NÃO PAGO', '', 0, '')


# ── 1. Data que não serve é recusada, nunca trocada ───────────────────────────

@pytest.mark.parametrize('dias,motivo', [(-1, 'já passou'), (-352, 'já passou'), (800, 'mais de um ano')])
def test_data_que_nao_serve_e_recusada_com_a_data_na_mensagem(dias, motivo):
    data = hoje_brasil() + timedelta(days=dias)
    at = _salvar(_novo(), data)
    assert not _confirmacao_aberta(at) and len(_pedidos()) == 1
    assert any(motivo in e.value and data.strftime('%d/%m/%Y') in e.value for e in at.error)
    at.run()  # o clique seguinte também não troca a data por hoje
    assert at.date_input(key='np_data_0').value == data


def test_o_campo_aceita_data_passada_para_o_app_poder_recusar():
    """Com mínimo em hoje, o navegador mandava a última data válida em silêncio."""
    campo = _novo().date_input(key='np_data_0')
    assert campo.min == date.min and campo.max == date.max
    assert campo.value == hoje_brasil()  # começa em hoje...
    assert not campo.proto.default       # ...mas o padrão é vazio: nada vira "hoje" sozinho


def test_data_apagada_e_recusada():
    at = _salvar(_novo(), None)
    assert not _confirmacao_aberta(at) and len(_pedidos()) == 1
    assert any('Escolha a data' in e.value for e in at.error)


@pytest.mark.parametrize('dias', [0, 1, 13, 200])
def test_data_valida_e_gravada_como_escolhida(dias):
    data = hoje_brasil() + timedelta(days=dias)
    at = _salvar(_novo(), data)
    at.button(key='btn_confirmar_data_pedido').click().run()
    assert not at.exception
    assert _pedidos().iloc[-1].Data == data


@pytest.mark.parametrize('data', [None, date(27, 1, 5), date(2020, 1, 5), date(2099, 1, 5)])
def test_criar_pedido_tambem_recusa(data):
    nid, erros, _ = _criar(data)
    assert nid is None and erros and len(_pedidos()) == 1


def test_29_de_fevereiro_nao_impede_nem_troca_a_data(monkeypatch):
    import utils
    monkeypatch.setattr(utils, 'hoje_brasil', lambda: date(2028, 2, 29))
    assert utils.problema_data_entrega(date(2028, 3, 5)) is None
    assert utils.validar_data_pedido(date(2028, 3, 5)) == (date(2028, 3, 5), None)
    assert utils.problema_data_entrega(date(2029, 3, 1))


# ── 2. Fechar a confirmação no X descarta o pedido pendente ───────────────────

def test_fechar_no_x_descarta_o_pedido_pendente(monkeypatch):
    import dialogs
    import streamlit as st
    at = _salvar(_novo(), hoje_brasil() + timedelta(days=3))
    assert _confirmacao_aberta(at)
    estado = {'pedido_pendente': at.session_state['pedido_pendente']}
    monkeypatch.setattr(st, 'session_state', estado)
    dialogs._descartar_pendente()  # o que o Streamlit chama no X, no Esc e no toque fora
    monkeypatch.undo()
    assert estado == {}


def test_janela_de_confirmacao_avisa_quando_e_fechada():
    """O Streamlit só avisa o app (e chama _descartar_pendente) se a janela pedir."""
    at = _salvar(_novo(), hoje_brasil() + timedelta(days=3))
    janelas = []

    def procurar(bloco):
        proto = getattr(bloco, 'proto', None)
        if proto is not None and hasattr(proto, 'dialog') and proto.WhichOneof('type') == 'dialog':
            janelas.append(proto.dialog)
        for filho in getattr(bloco, 'children', {}).values():
            procurar(filho)
    procurar(at._tree)
    assert len(janelas) == 1 and janelas[0].id


# ── 3. Sem data por extenso desatualizada ao lado do campo ────────────────────

def test_sem_data_por_extenso_no_formulario():
    at = _novo()
    assert not [c.value for c in at.caption if ' de 20' in c.value]


# ── 4. Histórico guarda a data confirmada ─────────────────────────────────────

def test_historico_registra_a_data_do_cadastro():
    import database
    data = hoje_brasil() + timedelta(days=9)
    nid, erros, _ = _criar(data)
    assert not erros
    linha = [h for h in database.carregar_historico().astype(str).to_dict('records')
             if h['Tipo'] == 'CRIAR' and h['ID_Pedido'] == str(nid)]
    assert len(linha) == 1 and f"entrega {data.strftime('%d/%m/%Y')}" in linha[0]['Valor_Novo']


# ── 5. O cliente anterior sai da tela ─────────────────────────────────────────

@pytest.mark.parametrize('como', ['salvar', 'limpar'])
def test_cliente_e_limpo_tambem_no_navegador(como):
    at = _salvar(_novo(), hoje_brasil() + timedelta(days=2))
    if como == 'salvar':
        at.button(key='btn_confirmar_data_pedido').click().run()
    else:
        at.button(key='btn_corrigir_data_pedido').click().run()
        at.button(key='btn_limpar_novo_pedido').click().run()
    assert not at.exception
    campo = at.selectbox(key='sel_cliente_novo')
    assert campo.value == '-- Selecione --'
    assert campo.proto.set_value  # manda o navegador trocar o texto exibido
