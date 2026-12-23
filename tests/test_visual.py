"""Novo visual: selos, saldo na linha do pedido, tela do dia, menu com contagem e Sair."""
import json
from config import hoje_brasil
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / 'app.py')


def _pedido(id_pedido, cliente, status, pagamento='NÃO PAGO', entrada=0, hora='12:00', delivery=False):
    return dict(ID_Pedido=id_pedido, Cliente=cliente, Caruru=3, Bobo=0, Valor=210, Data=str(hoje_brasil()),
                Hora=hora, Hora_Entrega='15:40' if 'Entregue' in status else '', Status=status,
                Pagamento=pagamento, Contato='71955550123', Desconto=0, Entrada=entrada, Observacoes='',
                Extra=False, Vegano=False, Delivery=delivery)


def _app(tmp_path, monkeypatch, pedidos, logado=True):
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
    if logado:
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
    assert '<b>6 kg</b><span>Caruru a produzir</span>' in texto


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


# Cor = estado ou dinheiro; ícone = característica. Cada cor com um único significado.
_VERMELHO, _AZUL, _VERDE, _AMARELO, _NEUTRO = '#B3263A', '#1756B0', '#1F6A2C', '#8A5A00', '#6B5A50'


def test_cores_tem_um_significado():
    from utils import (get_status_badge, get_pagamento_badge, get_saldo_html,
                       get_delivery_badge, get_vegano_badge, get_extra_badge, get_obs_icon)
    # Nenhum estado normal do pedido usa vermelho; Pendente é azul ("aguardando").
    for status in ('🔴 Pendente', '🟡 Em Produção', '✅ Entregue', '🚫 Cancelado'):
        assert _VERMELHO not in get_status_badge(status), status
    assert _AZUL in get_status_badge('🔴 Pendente')
    assert _AMARELO in get_status_badge('🟡 Em Produção') and _VERDE in get_status_badge('✅ Entregue')
    # Vermelho fica para dinheiro devido.
    assert _VERMELHO in get_pagamento_badge('NÃO PAGO')
    assert _VERMELHO in get_saldo_html({'Valor': 70, 'Status': '🔴 Pendente', 'Pagamento': 'NÃO PAGO', 'Entrada': 0})
    # Características são neutras: não podem parecer estado.
    for marca in (get_delivery_badge(True), get_vegano_badge(True), get_extra_badge(True), get_obs_icon('sem pimenta')):
        assert _NEUTRO in marca
        assert not any(cor in marca for cor in (_VERMELHO, _AZUL, _VERDE, _AMARELO)), marca


def test_entrar_com_senha_certa_e_errada(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch, [_pedido(1, 'Marcos Bonfim', '🔴 Pendente')], logado=False)
    at.run()
    assert [t.label for t in at.text_input] == ['Senha']
    entrar = lambda: next(b for b in at.button if b.label == 'Entrar')
    at.text_input(key='password').input('errada')
    entrar().click().run()
    assert not at.exception
    assert any('Senha incorreta' in e.value for e in at.error)
    assert at.session_state['auth_tentativas'] == 1   # uma tentativa por envio

    at = _app(tmp_path, monkeypatch, [_pedido(1, 'Marcos Bonfim', '🔴 Pendente')], logado=False)
    at.run()
    at.text_input(key='password').input('teste-local')
    entrar().click().run()
    assert not at.exception
    assert at.session_state['password_correct'] is True
    assert at.radio(key='menu_tela').value == 'dia'    # entrou no app


def test_itens_em_kg_com_desconto():
    from utils import descrever_itens
    assert descrever_itens({'Caruru': 2, 'Bobo': 1, 'Desconto': 0}) == '2 kg de caruru e 1 kg de bobó'
    assert descrever_itens({'Caruru': 0, 'Bobo': 3, 'Desconto': 10}) == '3 kg de bobó, 10% de desconto'
    assert descrever_itens({'Caruru': 'x', 'Bobo': None}) == 'Sem itens'


def test_gerenciar_mostra_kg_saldo_e_listras(tmp_path, monkeypatch):
    pedidos = [_pedido(1, 'Ana', '🔴 Pendente', entrada=100), _pedido(2, 'Bia', '🟡 Em Produção', pagamento='PAGO'),
               _pedido(3, 'Caio', '✅ Entregue', pagamento='PAGO')]
    at = _app(tmp_path, monkeypatch, pedidos)
    at.run()
    at.radio(key='menu_tela').set_value('gerenciar').run()
    assert not at.exception
    texto = _texto(at)
    assert '3 kg de caruru' in texto and 'Falta R$ 110,00' in texto
    assert 'Caio' not in texto  # entregues ficam no Histórico
    assert at.button(key='ver_all_1') and at.button(key='edit_all_2')
    at.button(key='ver_all_1').click().run()
    assert any(e.label == 'Pedido #1 de Ana' for e in at.expander)
    assert any('**Itens:** 3 kg de caruru' in m.value for m in at.markdown)

    from ui import zebra
    assert [zebra(n) for n in range(3)] == ['', '_listra', '']


def test_historico_mostra_kg_e_reverte(tmp_path, monkeypatch):
    pedidos = [_pedido(1, 'Ana', '✅ Entregue', pagamento='PAGO'), _pedido(2, 'Bia', '✅ Entregue', pagamento='PAGO')]
    at = _app(tmp_path, monkeypatch, pedidos)
    at.run()
    at.radio(key='menu_tela').set_value('hist').run()
    assert not at.exception
    texto = _texto(at)
    assert '3 kg de caruru' in texto and 'entregue às 15:40' in texto and '6 kg' in texto
    at.button(key='reverter_hist_1').click().run()
    at.button(key='sim_reverter_1').click().run()
    assert not at.exception
    assert at.session_state['pedidos'].set_index('ID_Pedido').loc[1, 'Status'] == '🔴 Pendente'


def test_listas_longas_em_paginas(tmp_path, monkeypatch):
    pedidos = [_pedido(i, f'Cliente {i}', '🔴 Pendente') for i in range(1, 41)]
    pedidos += [_pedido(100 + i, f'Antigo {i}', '✅ Entregue', pagamento='PAGO') for i in range(35)]
    at = _app(tmp_path, monkeypatch, pedidos)
    at.run()
    at.radio(key='menu_tela').set_value('gerenciar').run()
    assert len([b for b in at.button if b.key and b.key.startswith('ver_all_')]) == 30
    at.button(key='ger_limite_mais').click().run()
    assert len([b for b in at.button if b.key and b.key.startswith('ver_all_')]) == 40
    assert not [b for b in at.button if b.key == 'ger_limite_mais']

    at.radio(key='menu_tela').set_value('hist').run()
    assert len(at.checkbox) == 30
    at.button(key='btn_sel_todos_hist').click().run()
    assert sum(c.value for c in at.checkbox) == 30  # só as linhas exibidas
    assert any('Excluir 30 selecionado(s)' in b.label for b in at.button)


def test_tela_nova_com_modulo_antigo_em_memoria(tmp_path, monkeypatch):
    """Streamlit Cloud ao publicar com o app aberto: views/historico.py novo, ui.py antigo."""
    import sys
    import types
    import ui
    antigo = types.ModuleType('ui')
    antigo.__dict__.update({k: v for k, v in vars(ui).items() if k not in ('paginar', 'mostrar_mais')})
    monkeypatch.setitem(sys.modules, 'ui', antigo)
    monkeypatch.delitem(sys.modules, 'views.historico', raising=False)
    at = _app(tmp_path, monkeypatch, [_pedido(1, 'Ana', '✅ Entregue', pagamento='PAGO')])
    at.run()
    at.radio(key='menu_tela').set_value('hist').run()
    assert not at.exception
    assert '3 kg de caruru' in _texto(at)
    assert hasattr(sys.modules['ui'], 'paginar')


def test_linhas_no_celular_sem_sobreposicao_e_listra_visivel():
    """Android/Chrome: o margin-bottom:-16px do Streamlit fazia um bloco subir sobre o outro.
    A listra precisa se distinguir do fundo do tema (antes: contraste 1,02, invisível)."""
    import re
    import ui
    for chave in ('linha_', 'clirow_'):
        regra = f'[class*="st-key-{chave}"] [data-testid="stMarkdownContainer"]'
        assert re.search(re.escape(regra) + r'[^{]*\{margin-bottom:0\}', ui._CSS), chave
    css = ui._CSS.replace(' ', '')

    def lum(hexa):
        canais = [int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        canais = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in canais]
        return .2126 * canais[0] + .7152 * canais[1] + .0722 * canais[2]
    listra = re.search(r'_listra"\]\{background:(#[0-9A-Fa-f]{6})', css).group(1)
    tema = Path(__file__).resolve().parents[1].joinpath('.streamlit', 'config.toml').read_text(encoding='utf-8')
    fundo = re.search(r'^backgroundColor = "(#[0-9A-Fa-f]{6})"', tema, re.M).group(1)
    assert (lum(fundo) + .05) / (lum(listra) + .05) >= 1.08
