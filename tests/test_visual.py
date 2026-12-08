"""Novo visual: selos, saldo na linha do pedido, tela do dia, menu com contagem e Sair."""
import json
from datetime import date
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / 'app.py')


def _pedido(id_pedido, cliente, status, pagamento='NÃO PAGO', entrada=0, hora='12:00', delivery=False):
    return dict(ID_Pedido=id_pedido, Cliente=cliente, Caruru=3, Bobo=0, Valor=210, Data=str(date.today()),
                Hora=hora, Hora_Entrega='15:40' if 'Entregue' in status else '', Status=status,
                Pagamento=pagamento, Contato='71955550123', Desconto=0, Entrada=entrada, Observacoes='',
                Extra=False, Vegano=False, Delivery=delivery)


def _app(tmp_path, monkeypatch, pedidos):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'config.json').write_text(json.dumps({'preco_base': 70}), encoding='utf-8')
    pd.DataFrame(pedidos).to_csv('banco_de_dados_caruru.csv', index=False)
    nomes = sorted({p['Cliente'] for p in pedidos})
    pd.DataFrame([dict(Nome=n, Contato='', Observacoes='') for n in nomes]).to_csv(
        'banco_de_dados_clientes.csv', index=False)
    import requests
    import sheets

    def sem_rede(*a, **k):
        raise AssertionError('Rede real proibida')
    monkeypatch.setattr(requests.sessions.Session, 'request', sem_rede)
    monkeypatch.setattr(sheets, 'verificar_status_sheets', lambda: (False, 'Ambiente de teste'))
    monkeypatch.setattr(sheets, 'conectar_google_sheets', lambda: None)
    at = AppTest.from_file(APP, default_timeout=15)
    at.secrets['password'] = 'teste-local'
    at.session_state['password_correct'] = True
    return at


def _texto(at):
    return ' '.join(m.value for m in at.markdown)


def test_saldo_desconta_entrada_e_usa_cor_do_estado():
    from utils import get_saldo_html
    base = dict(Valor=210, Status='🔴 Pendente')
    parcial = get_saldo_html({**base, 'Pagamento': 'NÃO PAGO', 'Entrada': 100})
    assert 'Falta R$ 110,00' in parcial and '#8A5A00' in parcial
    nada = get_saldo_html({**base, 'Pagamento': 'NÃO PAGO', 'Entrada': 0})
    assert 'Falta R$ 210,00' in nada and '#B3263A' in nada
    assert '>Pago<' in get_saldo_html({**base, 'Pagamento': 'PAGO', 'Entrada': 0})
    assert 'Cancelado' in get_saldo_html({**base, 'Status': '🚫 Cancelado', 'Pagamento': 'NÃO PAGO', 'Entrada': 0})


def test_selos_trocam_emoji_por_icone():
    from utils import get_status_badge, get_pagamento_badge, get_delivery_badge
    selo = get_status_badge('🟡 Em Produção')
    assert 'Em produção' in selo and '<svg' in selo and '🟡' not in selo
    assert 'Não pago' in get_pagamento_badge('NÃO PAGO')
    assert 'Delivery' in get_delivery_badge(True) and get_delivery_badge(False) == ''
    # Status desconhecido aparece escapado, nunca como HTML cru
    assert '&lt;b&gt;' in get_status_badge('<b>')


def test_tela_do_dia_esconde_entregues_e_resume_o_dia(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch, [
        _pedido(1, 'Marcos Bonfim', '🔴 Pendente', entrada=100, hora='10:30'),
        _pedido(2, 'Ana Paula', '🟡 Em Produção', pagamento='PAGO', hora='09:00', delivery=True),
        _pedido(3, 'Tiago Reis', '✅ Entregue', pagamento='PAGO'),
    ])
    at.run()
    assert not at.exception
    texto = _texto(at)
    assert 'Marcos Bonfim' in texto and 'Ana Paula' in texto
    assert 'Tiago Reis' not in texto              # entregue fica fora do filtro "A entregar"
    assert '2 a entregar' in texto                # cartão de pedidos
    assert 'R$ 110,00 a receber' in texto         # entrada descontada do que falta receber
    assert 'Próximo às 10:30' in texto            # único pendente
    assert 'A produzir: <b>6 kg de caruru</b>' in texto


def test_menu_mostra_contagem_e_navega_por_chave(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch, [_pedido(1, 'Marcos Bonfim', '🔴 Pendente'),
                                      _pedido(2, 'Tiago Reis', '✅ Entregue', pagamento='PAGO')])
    at.run()
    menu = at.radio(key='menu_tela')
    assert menu.value == 'dia'
    assert ':orange-badge[1]' in menu.options[0]  # um pedido ainda a entregar
    menu.set_value('cli').run()
    assert not at.exception
    assert 'Clientes' in _texto(at)


def test_sair_volta_para_a_tela_de_senha(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch, [_pedido(1, 'Marcos Bonfim', '🔴 Pendente')])
    at.run()
    at.button(key='btn_sair').click().run()
    assert not at.exception
    assert 'password_correct' not in at.session_state
    assert [t.label for t in at.text_input] == ['Senha']
    assert not at.error                            # sair não conta como senha errada
