"""21.12: "Mostrar primeiro" em Pedidos do dia (Delivery, Congelado, Vegano, Extra, observação)."""
import re

import pandas as pd
import pytest

from test_sessao import _pedido, _sessao, base  # noqa: F401

pytestmark = pytest.mark.usefixtures('base')


@pytest.fixture
def dia():
    import database
    linhas = [_pedido(1, 'Ana') | dict(Hora='09:00'),
              _pedido(2, 'Bia') | dict(Hora='10:00', Congelado=True, Caruru=2),
              _pedido(3, 'Caio') | dict(Hora='11:00', Observacoes='sem pimenta'),
              _pedido(4, 'Davi') | dict(Hora='12:00', Delivery=True, Caruru=1.5),
              _pedido(5, 'Eva') | dict(Hora='08:00', Delivery=True, Status='🚫 Cancelado')]
    assert database.salvar_pedidos(pd.DataFrame(linhas), substituir=True)
    at = _sessao()
    at.run()
    assert not at.exception
    return at


def _ordem(at):
    """Números dos pedidos, na ordem da tela."""
    return [int(m[1]) for m in (re.search(r'class="idp">#(\d+)', x.value) for x in at.markdown) if m]


def _grupos(at):
    return [re.sub('<[^>]+>', '', m.value) for m in at.markdown if 'class="grupo"' in m.value]


def _marcar(at, *marcas):
    at.pills(key='primeiro_pedidos_dia').set_value(list(marcas)).run()
    assert not at.exception
    return at


def test_sem_escolha_a_lista_fica_como_antes(dia):
    assert _ordem(dia) == [1, 2, 3, 4]
    assert _grupos(dia) == []
    assert not [t for t in dia.toggle if t.key == 'so_marcados_pedidos_dia']


def test_marca_escolhida_vai_para_o_inicio(dia):
    _marcar(dia, 'Delivery')
    assert _ordem(dia) == [4, 1, 2, 3]
    assert _grupos(dia) == ['Delivery 1 pedido · 1,5 kg de caruru', 'Demais pedidos 3 pedidos · 4 kg de caruru']
    assert _ordem(_marcar(dia)) == [1, 2, 3, 4]       # desmarcar volta ao normal


def test_duas_marcas_mantem_a_ordenacao_escolhida(dia):
    _marcar(dia, 'Delivery', 'Congelado')
    assert _ordem(dia) == [2, 4, 1, 3]                # por hora dentro de cada grupo
    dia.selectbox(key='ordem_pedidos_dia_v2').set_value('Número (maior)').run()
    assert _ordem(dia) == [4, 2, 3, 1]


def test_todas_as_marcas_de_uma_vez(dia):
    _marcar(dia, 'Todas as marcas')
    assert _ordem(dia) == [2, 3, 4, 1]
    assert [g.split(' ')[0] for g in _grupos(dia)] == ['Com', 'Demais']
    assert _ordem(_marcar(dia, 'Todas as marcas', 'Delivery')) == [2, 3, 4, 1]   # "Todas" prevalece
    dia.toggle(key='so_marcados_pedidos_dia').set_value(True).run()
    assert _ordem(dia) == [2, 3, 4]


def test_observacao_e_marca_ausente(dia):
    assert _ordem(_marcar(dia, 'Com observação')) == [3, 1, 2, 4]
    assert _ordem(_marcar(dia, 'Vegano')) == [1, 2, 3, 4]
    assert any('tem a marca Vegano' in c.value for c in dia.caption)


def test_so_estes_esconde_os_demais(dia):
    _marcar(dia, 'Congelado')
    dia.toggle(key='so_marcados_pedidos_dia').set_value(True).run()
    assert _ordem(dia) == [2]
    _marcar(dia, 'Vegano')
    assert _ordem(dia) == [] and any('(Vegano)' in i.value for i in dia.info)
    assert _ordem(_marcar(dia)) == [1, 2, 3, 4]       # sem marca, nada fica escondido


def test_cancelado_nao_sobe(dia):
    dia.pills(key='filtro_pedidos_dia').set_value('Todos').run()
    assert _ordem(_marcar(dia, 'Delivery')) == [4, 5, 1, 2, 3]


def _cartoes(at):
    return ' | '.join(re.sub('<[^>]+>', ' ', m.value) for m in at.markdown if 'class="kc"' in m.value)


def test_cartoes_de_producao_so_com_o_que_falta_entregar(dia):
    texto = re.sub(' +', ' ', _cartoes(dia))
    assert '5,5 kg Caruru a produzir em 4 pedidos' in texto    # sem o cancelado
    assert '0 kg Bobó a produzir Nenhum pedido' in texto
    assert '1 delivery' in texto and '1 congelado' in texto and '1 com observação' in texto
    assert 'vegano' not in texto
    dia.pills(key='filtro_pedidos_dia').set_value('Delivery').run()
    assert '5,5 kg Caruru a produzir' in re.sub(' +', ' ', _cartoes(dia))   # não depende do filtro


def test_sem_nada_a_entregar_os_cartoes_de_producao_somem(base):  # noqa: F811
    import database
    assert database.salvar_pedidos(pd.DataFrame([_pedido(1, 'Ana') | dict(Status='✅ Entregue')]), substituir=True)
    at = _sessao()
    at.run()
    assert not at.exception
    assert 'a produzir' not in _cartoes(at) and 'Pedidos de hoje' in _cartoes(at)


def test_botoes_da_linha_funcionam_com_destaque(dia):
    import database
    _marcar(dia, 'Delivery')
    dia.button(key='edit_4').click().run()
    next(w for w in dia.text_area if w.label == 'Observações').set_value('portaria')
    next(b for b in dia.button if b.label == 'Salvar').click().run()
    assert not dia.exception
    df = database.carregar_pedidos()
    assert df[df.ID_Pedido == 4].iloc[0].Observacoes == 'portaria'
    assert _ordem(dia) == [4, 1, 2, 3]                # o destaque continua depois de salvar
