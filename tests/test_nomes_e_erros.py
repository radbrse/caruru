"""Mensagem de falha de leitura com o motivo, e nomes de clientes sem diferença de acento."""
import json
import re
from config import hoje_brasil
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / 'app.py')


def _pedido(id_pedido, cliente, data):
    return dict(ID_Pedido=id_pedido, Cliente=cliente, Caruru=1, Bobo=0, Valor=70, Data=data,
                Hora='12:00', Hora_Entrega='', Status='🔴 Pendente', Pagamento='NÃO PAGO', Contato='',
                Desconto=0, Entrada=0, Observacoes='', Extra=False, Vegano=False, Delivery=False)


def _app(tmp_path, monkeypatch, pedidos, clientes):
    """Base local fictícia e o app real, sem Sheets nem rede."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'config.json').write_text(json.dumps({'preco_base': 70}), encoding='utf-8')
    pd.DataFrame(pedidos).to_csv('banco_de_dados_caruru.csv', index=False)
    pd.DataFrame([dict(Nome=n, Contato='', Observacoes='') for n in clientes]).to_csv(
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


@pytest.mark.somente_arquivo
@pytest.mark.parametrize('data,motivo', [
    ('', 'Linha 2: data ausente'),
    ('2026-12-09 00:00:00', "Linha 2: data inválida: '2026-12-09 00:00:00'"),
])
def test_falha_de_leitura_informa_linha_e_motivo(ambiente, data, motivo):
    import config, database
    df = pd.read_csv(config.ARQUIVO_PEDIDOS, dtype=str, keep_default_na=False)
    df.loc[0, 'Data'] = data
    df.to_csv(config.ARQUIVO_PEDIDOS, index=False)
    with pytest.raises(RuntimeError, match=re.escape(motivo)):
        database.carregar_pedidos()


def test_tela_inicial_mostra_qual_linha_impede_abrir(tmp_path, monkeypatch):
    at = _app(tmp_path, monkeypatch, [_pedido(1, 'Ana', '')], ['Ana'])
    at.run()
    assert not at.exception
    assert any('Linha 2: data ausente' in e.value for e in at.error), [e.value for e in at.error]


def test_nome_sem_acento_reusa_o_cadastro(ambiente):
    import database, pedidos
    assert database.salvar_clientes(
        pd.DataFrame([dict(Nome='João Bonfim', Contato='', Observacoes='')]), substituir=True)
    ok, msg, _ = pedidos.sincronizar_dados_cliente('Joao Bonfim', '71955550123', enviar_backup=False)
    assert ok, msg
    base = database.carregar_clientes()
    assert base.Nome.tolist() == ['João Bonfim']
    assert base.Contato.tolist() == ['71955550123']


def test_grafias_duplicadas_usam_o_cadastro_identico(ambiente):
    import database, pedidos
    base = pd.DataFrame([dict(Nome='João Bonfim', Contato='', Observacoes=''),
                         dict(Nome='Joao Bonfim', Contato='', Observacoes='')])
    assert database.salvar_clientes(base, substituir=True)
    # Nome idêntico a um dos cadastros: usa esse, sem erro.
    assert pedidos.sincronizar_dados_cliente('Joao Bonfim', '', enviar_backup=False)[0]
    # Grafia que não bate exatamente com nenhum: ambígua, não escolhe ao acaso.
    ok, msg, _ = pedidos.sincronizar_dados_cliente('Joáo Bonfim', '', enviar_backup=False)
    assert not ok and 'mesmo nome' in msg
    assert len(database.carregar_clientes()) == 2


def test_lista_de_sem_cadastro_ignora_acentos(tmp_path, monkeypatch):
    hoje = str(hoje_brasil())
    at = _app(tmp_path, monkeypatch,
              [_pedido(1, 'Joao Bonfim', hoje), _pedido(2, 'Maria Souza', hoje)], ['João Bonfim'])
    at.run()
    at.radio(key='menu_tela').set_value('cli').run()
    assert not at.exception
    rotulos = [e.label for e in at.expander if 'sem cadastro' in e.label]
    # Só Maria falta; o pedido de "Joao" conta como o cadastro "João".
    assert rotulos == ['Clientes em pedidos sem cadastro (1)']
