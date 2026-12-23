"""Correções da 21.11: um teste (ou mais) por bug encontrado na revisão de 21/12/2026."""
from datetime import timedelta

import pandas as pd
import pytest

from config import hoje_brasil
from test_sessao import _gravar_em_outro_aparelho, _pedido, _sessao, base  # noqa: F401

pytestmark = pytest.mark.usefixtures('base')


def _gravar(pedidos, clientes=(('Ana', ''),)):
    import database
    assert database.salvar_pedidos(pd.DataFrame(pedidos), substituir=True)
    assert database.salvar_clientes(pd.DataFrame(
        [dict(Nome=n, Contato=c, Observacoes='') for n, c in clientes]), substituir=True)


def _pedido_1():
    import database
    df = database.carregar_pedidos()
    return df[df.ID_Pedido == 1].iloc[0]


def _telefones():
    import database
    return {n: str(c) for n, c in database.carregar_clientes()[['Nome', 'Contato']].itertuples(index=False)}


def _campo(widgets, rotulo):
    return next(w for w in widgets if w.label == rotulo)


def _editar(tela):
    """Abre a edição do pedido 1 no Gerenciar ('ger') ou em Pedidos do dia ('dia')."""
    at = _sessao()
    at.run()
    if tela == 'ger':
        at.radio(key='menu_tela').set_value('gerenciar').run()
        at.session_state['pedido_em_edicao_id'] = 1
    else:
        at.session_state['pedido_em_edicao_dia_id'] = 1
    at.run()
    assert not at.exception
    return at


def _salvar(at):
    next(b for b in at.button if b.label in ('Salvar', 'Salvar alterações')).click().run()
    assert not at.exception
    return at


# ── 1. Nome do pedido diferente do cadastro ───────────────────────────────────

def test_editar_pedido_com_nome_fora_do_cadastro_nao_troca_o_cliente():
    _gravar([_pedido(1, 'Joao') | dict(Contato='79999990001')],
            [('Ana', '79999990002'), ('João', '79999990001')])
    at = _editar('ger')
    assert _campo(at.selectbox, 'Cliente').value == 'Joao'
    _campo(at.text_area, 'Observações').set_value('sem pimenta')
    _salvar(at)
    assert (_pedido_1().Cliente, _pedido_1().Observacoes) == ('Joao', 'sem pimenta')
    assert _telefones()['Ana'] == '79999990002'


# ── 2. Telefone de um cliente indo para outro ─────────────────────────────────

def test_trocar_o_cliente_usa_o_telefone_do_cadastro_dele():
    _gravar([_pedido(1, 'Ana') | dict(Contato='79999990001')], [('Ana', '79999990001'), ('Bia', '79999990002')])
    at = _editar('ger')
    _campo(at.selectbox, 'Cliente').set_value('Bia')
    _salvar(at)
    assert (_pedido_1().Cliente, str(_pedido_1().Contato)) == ('Bia', '79999990002')
    assert _telefones() == {'Ana': '79999990001', 'Bia': '79999990002'}


def test_trocar_o_cliente_e_digitar_telefone_vale_o_digitado():
    _gravar([_pedido(1, 'Ana') | dict(Contato='79999990001')], [('Ana', '79999990001'), ('Bia', '79999990002')])
    at = _editar('ger')
    _campo(at.selectbox, 'Cliente').set_value('Bia')
    _campo(at.text_input, 'Contato').set_value('79999990003')
    _salvar(at)
    assert _telefones() == {'Ana': '79999990001', 'Bia': '79999990003'}


def test_novo_cliente_nao_herda_o_telefone_do_selecionado():
    _gravar([_pedido(1, 'Ana')], [('Ana', '79999990001')])
    at = _sessao()
    at.run()
    at.radio(key='menu_tela').set_value('novo').run()
    at.selectbox(key='sel_cliente_novo').set_value('Ana').run()
    assert at.text_input(key='np_contato_0').value == '79999990001'
    at.toggle(key='toggle_novo_cliente').set_value(True).run()
    assert at.text_input(key='np_contato_0').value == ''
    at.text_input(key='input_novo_cliente').set_value('Carla').run()
    at.text_input(key='np_contato_0').set_value('79999990009')         # o que a pessoa digita fica
    next(b for b in at.button if 'SALVAR' in b.label.upper()).click().run()
    assert at.text_input(key='np_contato_0').value == '79999990009'


# ── 3. Formulário aberto enquanto outro aparelho grava ────────────────────────

@pytest.mark.parametrize('tela', ['dia', 'ger'])
def test_edicao_aberta_nao_desfaz_o_pagamento_de_outro_aparelho(tela):
    at = _editar(tela)
    _gravar_em_outro_aparelho(Pagamento='PAGO', Entrada=70.0)
    at.run()
    assert any('mudou depois que você abriu a edição' in w.value for w in at.warning)
    _campo(at.text_area, 'Observações').set_value('sem pimenta')
    _salvar(at)
    p = _pedido_1()
    assert (p.Pagamento, float(p.Entrada), p.Observacoes) == ('PAGO', 70.0, 'sem pimenta')


@pytest.mark.parametrize('tela', ['dia', 'ger'])
def test_mesmo_campo_alterado_nos_dois_aparelhos_e_recusado(tela):
    at = _editar(tela)
    _campo(at.text_area, 'Observações').set_value('do PC')
    _gravar_em_outro_aparelho(Observacoes='do celular')
    _salvar(at)
    assert any('mudou em outra sessão' in e.value for e in at.error)
    assert _pedido_1().Observacoes == 'do celular'
    chave = 'pedido_em_edicao_id' if tela == 'ger' else 'pedido_em_edicao_dia_id'
    assert at.session_state[chave] is None            # fecha; reabrir traz os dados atuais
    if tela == 'dia':
        at.button(key='edit_1').click().run()
    else:
        at.session_state[chave] = 1
        at.run()
    assert _campo(at.text_area, 'Observações').value == 'do celular'


# ── 4. Pedido com 0 kg ────────────────────────────────────────────────────────

@pytest.mark.parametrize('tela', ['dia', 'ger'])
def test_edicao_recusa_pedido_sem_itens(tela):
    at = _editar(tela)
    _campo(at.number_input, 'Caruru (kg)').set_value(0)
    _salvar(at)
    assert any('pelo menos 1 item' in e.value for e in at.error)
    assert (float(_pedido_1().Caruru), float(_pedido_1().Valor)) == (1.0, 70.0)


# ── 5. Cancelados fora do total do relatório ──────────────────────────────────

def test_relatorio_nao_soma_cancelados(monkeypatch):
    import pdf
    _gravar([_pedido(1, 'Ana'), _pedido(2, 'Bia') | dict(Status='🚫 Cancelado', Caruru=5, Valor=350)])
    at = _sessao()
    at.run()
    at.radio(key='menu_tela').set_value('rel').run()
    assert not at.exception
    total = next(m.value for m in at.markdown if '**Total:**' in m.value)
    assert '**1** pedidos' in total and '**1** kg Caruru' in total and '70,00' in total
    assert any('1 pedido(s) cancelado(s)' in c.value for c in at.caption)

    textos = []
    original = pdf.canvas.Canvas.drawString
    monkeypatch.setattr(pdf.canvas.Canvas, 'drawString',
                        lambda self, x, y, t, *a, **k: textos.append(t) or original(self, x, y, t, *a, **k))
    import database
    assert pdf.gerar_relatorio_pdf(database.carregar_pedidos(), 'Teste') is not None
    assert 'TOTAL GERAL: R$ 70,00' in textos and 'Caruru: 1 kg' in textos
    assert 'Pedidos: 1 (+1 cancelado(s) fora dos totais)' in textos


# ── 6. "Falta receber" em pedido quitado ──────────────────────────────────────

@pytest.mark.parametrize('pagamento,falta', [('PAGO', False), ('METADE', True)])
def test_falta_receber_so_aparece_quando_falta(pagamento, falta):
    _gravar([_pedido(1, 'Ana') | dict(Pagamento=pagamento, Entrada=30)])
    at = _sessao()
    at.session_state['visualizar_1'] = True
    at.run()
    assert not at.exception
    detalhes = next(m.value for m in at.markdown if '**Valor total:**' in m.value)
    assert ('**Falta receber:** R$ 40,00' in detalhes) is falta
    assert ('Falta receber' in detalhes) is falta


# ── 7. Valor por extenso ──────────────────────────────────────────────────────

@pytest.mark.parametrize('valor,texto', [
    (69.90, 'SESSENTA E NOVE REAIS E NOVENTA CENTAVOS'),
    (70, 'SETENTA REAIS'),
    (1.5, 'UM REAL E CINQUENTA CENTAVOS'),
    (0.5, 'CINQUENTA CENTAVOS'),
    (0, 'ZERO REAIS'),
    (1050.01, 'MIL E CINQUENTA REAIS E UM CENTAVO'),
    (69.999, 'SETENTA REAIS'),
])
def test_valor_por_extenso(valor, texto):
    from pdf import _valor_por_extenso
    assert _valor_por_extenso(valor) == texto


# ── 8. Tela aberta na virada do dia ───────────────────────────────────────────

def test_novo_pedido_aberto_na_virada_do_dia(monkeypatch):
    import views.novo_pedido as tela
    at = _sessao()
    at.run()
    at.radio(key='menu_tela').set_value('novo').run()
    amanha = hoje_brasil() + timedelta(days=1)
    monkeypatch.setattr(tela, 'hoje_brasil', lambda: amanha)
    at.run()
    assert not at.exception
    # 21.14: a data não é trocada sozinha; se ficou para trás, o salvar recusa.
    assert at.date_input(key='np_data_0').value == amanha - timedelta(days=1)


@pytest.mark.parametrize('dias,esperado', [(0, 1), (3, 3)])
def test_pedidos_do_dia_acompanha_a_virada(monkeypatch, dias, esperado):
    """Quem estava em "hoje" passa para o novo hoje; quem escolheu outro dia fica nele."""
    import views.pedidos_dia as tela
    hoje = hoje_brasil()
    at = _sessao()
    at.run()
    at.date_input(key='data_pedidos_dia').set_value(hoje + timedelta(days=dias)).run()
    monkeypatch.setattr(tela, 'hoje_brasil', lambda: hoje + timedelta(days=1))
    at.run()
    assert not at.exception
    assert at.date_input(key='data_pedidos_dia').value == hoje + timedelta(days=esperado)


# ── 9. Histórico acompanha entregas novas ─────────────────────────────────────

def test_historico_aberto_mostra_entrega_nova():
    import database
    hoje = hoje_brasil()
    _gravar([_pedido(1, 'Ana') | dict(Status='✅ Entregue', Data=hoje - timedelta(days=2)), _pedido(2, 'Bia')])
    at = _sessao()
    at.run()
    at.radio(key='menu_tela').set_value('hist').run()
    assert at.date_input(key='hist_data_ate').value == hoje - timedelta(days=2)

    df = database.carregar_pedidos()
    df.loc[df.ID_Pedido == 2, 'Status'] = '✅ Entregue'
    assert database.salvar_pedidos(df)
    at.run()
    assert not at.exception
    assert at.date_input(key='hist_data_ate').value == hoje
    assert any('Bia' in m.value for m in at.markdown)

    at.date_input(key='hist_data_ate').set_value(hoje - timedelta(days=1)).run()   # escolha da pessoa fica
    at.run()
    assert at.date_input(key='hist_data_ate').value == hoje - timedelta(days=1)


# ── 10. Quilos com fração ─────────────────────────────────────────────────────

def test_kg_com_fracao_nas_mensagens():
    from telegram_format import kg
    from utils import descrever_itens
    assert [kg(v) for v in (2, 1.5, 1.25, 0, None, 10)] == ['2', '1,5', '1,25', '0', '0', '10']
    assert descrever_itens(dict(Caruru=1.5, Bobo=0)) == '1,5 kg de caruru'


@pytest.mark.parametrize('tela', ['dia', 'ger'])
def test_editar_preserva_a_fracao(tela):
    _gravar([_pedido(1, 'Ana') | dict(Caruru=1.25, Valor=87.5)])
    at = _editar(tela)
    assert _campo(at.number_input, 'Caruru (kg)').value == 1.25
    _campo(at.text_area, 'Observações').set_value('sem pimenta')
    _salvar(at)
    p = _pedido_1()
    assert (float(p.Caruru), float(p.Valor), p.Observacoes) == (1.25, 87.5, 'sem pimenta')
