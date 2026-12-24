"""21.16: "Falta entregar" separado do "Resumo do dia inteiro" em Pedidos do dia."""
import re
from datetime import datetime, time, timedelta

import pandas as pd
import pytest

from config import hoje_brasil
from test_sessao import _pedido, _sessao, base  # noqa: F401

pytestmark = pytest.mark.usefixtures('base')


def _abrir(linhas, dia=None):
    import database
    assert database.salvar_pedidos(pd.DataFrame(linhas), substituir=True)
    at = _sessao()
    if dia:
        at.session_state['data_pedidos_dia'] = dia
    at.run()
    assert not at.exception
    return at


def _quadros(at):
    """Texto de cada quadro do dia, sem as marcas de HTML."""
    return [re.sub(r'\s+', ' ', re.sub('<[^>]+>', ' ', m.value)).strip()
            for m in at.markdown if '<div class="qd ' in m.value]


def _dia_misto():
    return [_pedido(1, 'Ana') | dict(Hora='09:00', Caruru=1, Valor=100),
            _pedido(2, 'Bia') | dict(Hora='10:00', Congelado=True, Caruru=2, Valor=100),
            _pedido(3, 'Caio') | dict(Hora='11:00', Observacoes='sem pimenta', Caruru=1.5, Valor=100.5),
            _pedido(4, 'Davi') | dict(Status='✅ Entregue', Pagamento='PAGO', Caruru=7, Valor=490),
            _pedido(5, 'Eva') | dict(Status='✅ Entregue', Pagamento='NÃO PAGO', Caruru=1, Valor=70),
            _pedido(6, 'Gil') | dict(Status='🚫 Cancelado', Delivery=True, Caruru=9, Valor=900)]


def test_falta_entregar_nao_se_mistura_com_o_total():
    falta, resumo = _quadros(_abrir(_dia_misto()))
    assert falta.startswith('Falta entregar hoje 3 pedidos 2 de 5 já entregues')
    assert '4,5 kg de caruru em 3 pedidos' in falta and 'de bobó' not in falta
    assert '1 congelado' in falta and '1 com observação' in falta and 'delivery' not in falta   # cancelado fora
    assert '5 Total de pedidos sem contar 1 cancelado' in resumo
    assert 'R$ 860,50 Total vendido' in resumo
    assert 'R$ 370,50 Falta receber de 4 pedidos' in resumo          # entregue sem pagar também conta


def test_quadros_nao_dependem_do_filtro_da_lista():
    at = _abrir(_dia_misto())
    antes = _quadros(at)
    at.pills(key='filtro_pedidos_dia').set_value('Delivery').run()
    assert not at.exception and _quadros(at) == antes


def test_tudo_entregue_e_tudo_pago():
    feito = dict(Status='✅ Entregue', Pagamento='PAGO', Valor=70)
    falta, resumo = _quadros(_abrir([_pedido(1, 'Ana') | feito, _pedido(2, 'Bia') | feito]))
    assert falta == 'Tudo entregue hoje Os 2 pedidos foram entregues.'
    assert 'todos entregues' in resumo and 'R$ 0 Falta receber tudo pago' in resumo


def test_dia_sem_pedido_ativo_nao_mostra_quadro_zerado():
    assert _quadros(_abrir([_pedido(1, 'Ana') | dict(Status='🚫 Cancelado')])) == []


def test_outro_dia_mostra_a_data():
    amanha, ontem = hoje_brasil() + timedelta(days=1), hoje_brasil() - timedelta(days=1)
    linhas = [_pedido(1, 'Ana') | dict(Data=str(amanha), Hora='08:00', Delivery=True),
              _pedido(2, 'Bia') | dict(Data=str(ontem), Hora='23:59')]
    falta, resumo = _quadros(_abrir(linhas, amanha))
    assert falta.startswith(f"Falta entregar em {amanha.strftime('%d/%m')} 1 pedido Nenhum entregue ainda Próximo às 08:00")
    assert '1 delivery (próximo às 08:00)' in falta
    assert resumo.startswith(f"Resumo do dia inteiro ({amanha.strftime('%d/%m')})")
    falta, _ = _quadros(_abrir(linhas, ontem))
    assert 'Próximo' not in falta and '1 com horário já passado' in falta


def test_proximo_horario_ignora_os_que_ja_passaram(monkeypatch):
    from views import pedidos_dia
    agora = datetime(2026, 12, 24, 14, 30, 45)
    monkeypatch.setattr(pedidos_dia, 'agora_brasil', lambda: agora)
    df = pd.DataFrame({'Hora': [time(9), time(14, 30), time(18), None]})
    dia = agora.date()
    assert pedidos_dia._horarios(df, dia) == ('14:30', 1)            # o minuto atual ainda não passou
    assert pedidos_dia._horarios(df[:1], dia) == (None, 1)
    assert pedidos_dia._horarios(df, dia + timedelta(days=1)) == ('09:00', 0)
    assert pedidos_dia._horarios(df, dia - timedelta(days=1)) == (None, 3)
    assert pedidos_dia._horarios(df[:0], dia) == (None, 0)
