"""21.15: buscas que não dependem de acento."""
import pandas as pd
import pytest

from config import hoje_brasil
from integridade import busca_pedido, contem_busca
from test_sessao import _pedido, _sessao, base  # noqa: F401

pytestmark = pytest.mark.usefixtures('base')

SEM = '-- Selecione --'


def _gravar(pedidos, clientes):
    import database
    assert database.salvar_pedidos(pd.DataFrame(pedidos), substituir=True)
    assert database.salvar_clientes(pd.DataFrame(
        [dict(Nome=n, Contato=c, Observacoes='') for n, c in clientes]), substituir=True)


def _abrir(tela):
    at = _sessao()
    at.run()
    at.radio(key='menu_tela').set_value(tela).run()
    assert not at.exception
    return at


@pytest.fixture
def novo():
    _gravar([_pedido(1, 'Ana')], [('JOÃO SILVA', '79999990001'), ('JOAO SOUZA', '79999990002'),
                                  ('ANA LÚCIA', '79999990003'), ('CONCEIÇÃO', '')])
    return _abrir('novo')


def _buscar(at, termo):
    at.text_input(key='busca_cliente_novo').set_value(termo).run()
    assert not at.exception
    return at.selectbox(key='sel_cliente_novo')


# ── Funções ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('termo,achados', [
    ('joao', [0, 1]), ('João', [0, 1]), ('JOÃO sil', [0]), ('lucia ana', [2]), ('  conceicao ', [3]), ('xyz', [])])
def test_contem_busca(termo, achados):
    nomes = pd.Series(['JOÃO SILVA', 'JOAO SOUZA', 'ANA LÚCIA', 'CONCEIÇÃO'])
    assert list(nomes[contem_busca(nomes, termo)].index) == achados


def test_busca_pedido_por_nome_ou_numero_e_em_lista_vazia():
    df = pd.DataFrame([dict(ID_Pedido=12, Cliente='João'), dict(ID_Pedido=7, Cliente='Bia')])
    assert list(busca_pedido(df, 'joao').ID_Pedido) == [12]
    assert list(busca_pedido(df, '#7').ID_Pedido) == [7]
    assert busca_pedido(df.iloc[0:0], 'joao').empty


# ── Novo pedido ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize('termo', ['joao', 'joão'])
def test_novo_pedido_acha_com_e_sem_acento_nos_dois_sentidos(novo, termo):
    campo = _buscar(novo, termo)
    assert campo.options == [SEM, 'JOAO SOUZA', 'JOÃO SILVA'] and campo.value == SEM
    assert any('2 clientes encontrados' in i.value for i in novo.info)
    campo.set_value('JOÃO SILVA').run()
    assert novo.selectbox(key='sel_cliente_novo').value == 'JOÃO SILVA'
    assert novo.text_input(key='np_contato_0').value == '79999990001'


def test_novo_pedido_com_um_resultado_ja_escolhe(novo):
    assert _buscar(novo, 'lucia').value == 'ANA LÚCIA'
    assert novo.text_input(key='np_contato_0').value == '79999990003'
    campo = _buscar(novo, '')  # apagar a busca devolve a lista e mantém o escolhido
    assert campo.value == 'ANA LÚCIA' and len(campo.options) == 5


def test_novo_pedido_sem_resultado_nao_deixa_cliente_antigo_escolhido(novo):
    _buscar(novo, 'lucia')
    campo = _buscar(novo, 'xyz')
    assert campo.value == SEM and campo.options == [SEM]
    assert novo.text_input(key='np_contato_0').value == ''
    assert any('Nenhum cliente encontrado' in w.value for w in novo.warning)


def test_buscar_cliente_nao_mexe_na_data_e_o_pedido_sai_com_o_nome_do_cadastro(novo):
    import database
    from datetime import timedelta
    data = hoje_brasil() + timedelta(days=4)
    _buscar(novo, 'conceicao')
    novo.date_input(key='np_data_0').set_value(data)
    novo.number_input(key='np_caruru_0').set_value(1)
    novo.selectbox(key='np_pagamento_0').set_value('✅ PAGO')
    next(b for b in novo.button if b.label == '💾 SALVAR PEDIDO').click().run()
    novo.button(key='btn_confirmar_data_pedido').click().run()
    assert not novo.exception
    salvo = database.carregar_pedidos().iloc[-1]
    assert (salvo.Cliente, salvo.Data) == ('CONCEIÇÃO', data)
    assert novo.text_input(key='busca_cliente_novo').value == ''  # pronto para o próximo
    assert len(novo.selectbox(key='sel_cliente_novo').options) == 5


# ── Histórico, Pedidos do dia e alterações ────────────────────────────────────

def _linhas(at, chave='sel_hist_'):
    return sorted(int(c.key.removeprefix(chave)) for c in at.checkbox if (c.key or '').startswith(chave))


def test_historico_busca_por_nome_e_numero():
    entregue = dict(Status='✅ Entregue')
    _gravar([_pedido(1, 'JOÃO') | entregue, _pedido(2, 'BIA') | entregue, _pedido(3, 'JOÃO')], [('JOÃO', '')])
    at = _abrir('hist')
    assert _linhas(at) == [1, 2]
    for termo, esperado in (('joao', [1]), ('#2', [2]), ('xyz', []), ('', [1, 2])):
        at.text_input(key='busca_historico').set_value(termo).run()
        assert not at.exception and _linhas(at) == esperado, termo
        assert any('xyz' in i.value for i in at.info) == (termo == 'xyz')


def test_selecionar_todos_no_historico_so_marca_o_que_a_busca_mostra():
    entregue = dict(Status='✅ Entregue')
    _gravar([_pedido(1, 'JOÃO') | entregue, _pedido(2, 'BIA') | entregue], [('JOÃO', '')])
    at = _abrir('hist')
    at.text_input(key='busca_historico').set_value('joao').run()
    at.button(key='btn_sel_todos_hist').click().run()
    at.text_input(key='busca_historico').set_value('').run()
    assert [c.key for c in at.checkbox if (c.key or '').startswith('sel_hist_') and c.value] == ['sel_hist_1']


def test_pedidos_do_dia_busca_sem_acento():
    _gravar([_pedido(1, 'JOÃO'), _pedido(2, 'BIA')], [('JOÃO', '')])
    at = _abrir('dia')
    at.text_input(key='busca_pedidos_dia').set_value('joao').run()
    assert not at.exception
    tela = ' '.join(m.value for m in at.markdown)
    assert '#1 às' in tela and '#2 às' not in tela


def test_historico_de_alteracoes_por_numero_e_por_texto():
    from views.manutencao import _buscar_alteracoes
    df = pd.DataFrame([('t', 'CRIAR', 1, 'pedido_completo', None, 'JOÃO - R$70'),
                       ('t', 'EDITAR', 12, 'Data', '2026-12-24', '2026-12-26')],
                      columns=['Timestamp', 'Tipo', 'ID_Pedido', 'Campo', 'Valor_Antigo', 'Valor_Novo'])
    assert list(_buscar_alteracoes(df, '1').ID_Pedido) == [1]
    assert list(_buscar_alteracoes(df.astype(str), '#12').ID_Pedido) == ['12']
    assert list(_buscar_alteracoes(df, 'joao').ID_Pedido) == [1]
    assert list(_buscar_alteracoes(df, 'editar data').ID_Pedido) == [12]
