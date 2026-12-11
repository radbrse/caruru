"""Outra sessão (outro aparelho) gravou: a tela recarrega sozinha, no arquivo e no banco."""
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from conftest import MODO, novo_banco, postgres_disponivel

APP = str(Path(__file__).resolve().parents[1] / 'app.py')


def _pedido(id_pedido, cliente):
    return dict(ID_Pedido=id_pedido, Cliente=cliente, Caruru=1, Bobo=0, Valor=70, Data=date.today(),
                Hora='12:00', Hora_Entrega='', Status='🔴 Pendente', Pagamento='NÃO PAGO', Contato='',
                Desconto=0, Entrada=0, Observacoes='', Extra=False, Vegano=False, Delivery=False)


@pytest.fixture
def base(tmp_path, monkeypatch):
    import banco, config, database, requests, sheets
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('SUPABASE_DB_URL', raising=False)
    banco.resetar()
    if MODO == 'banco':
        if not postgres_disponivel():
            pytest.skip('sem Postgres para teste')
        monkeypatch.setenv('SUPABASE_DB_URL', novo_banco())
        banco.gravar_meta('migrado', True)
        banco.resetar()
        assert config.salvar_config({'preco_base': 70.0})
    else:
        (tmp_path / 'config.json').write_text(json.dumps({'preco_base': 70}), encoding='utf-8')
    yield_ok = database.salvar_pedidos(pd.DataFrame([_pedido(1, 'Ana')]), substituir=True)
    assert yield_ok and database.salvar_clientes(
        pd.DataFrame([dict(Nome='Ana', Contato='', Observacoes='')]), substituir=True)

    def sem_rede(*a, **k):
        raise AssertionError('Rede real proibida')
    monkeypatch.setattr(requests.sessions.Session, 'request', sem_rede)
    monkeypatch.setattr(sheets, 'verificar_status_sheets', lambda: (False, 'Ambiente de teste'))
    monkeypatch.setattr(sheets, 'conectar_google_sheets', lambda: None)
    yield
    banco.resetar()


def _sessao():
    at = AppTest.from_file(APP, default_timeout=30)
    at.secrets['password'] = 'teste-local'
    at.session_state['password_correct'] = True
    return at


def test_pedido_criado_em_outro_aparelho_aparece_sem_recarregar_a_pagina(base):
    import database
    celular, pc = _sessao(), _sessao()
    celular.run(), pc.run()
    assert not pc.exception and list(pc.session_state['pedidos'].Cliente) == ['Ana']

    df = database.carregar_pedidos()  # o celular grava um pedido novo e um cliente
    df = pd.concat([df, pd.DataFrame([_pedido(2, 'Bia')])], ignore_index=True).pipe(
        lambda d: d.__setattr__('attrs', database.carregar_pedidos().attrs) or d)
    assert database.salvar_pedidos(df)
    cli = database.carregar_clientes()
    cli2 = pd.concat([cli, pd.DataFrame([dict(Nome='Bia', Contato='', Observacoes='')])], ignore_index=True)
    cli2.attrs = cli.attrs
    assert database.salvar_clientes(cli2)

    pc.run()  # qualquer clique no PC
    assert not pc.exception
    assert list(pc.session_state['pedidos'].Cliente) == ['Ana', 'Bia']
    assert list(pc.session_state['clientes'].Nome) == ['Ana', 'Bia']
    # Revisão atualizada: a próxima gravação do PC não é recusada como desatualizada.
    assert pc.session_state['pedidos'].attrs['revisao_arquivo'] == database.revisao_atual('pedidos')


@pytest.mark.skipif(MODO != 'banco', reason='aviso exclusivo do modo banco')
def test_baixar_do_sheets_no_banco_avisa_o_que_sera_perdido(base, monkeypatch):
    import database
    import views.manutencao as manutencao
    from storage import registrar_resultado_backup
    monkeypatch.setattr(manutencao, 'verificar_status_sheets', lambda: (True, 'Sheets fictício'))
    registrar_resultado_backup(True)
    at = _sessao()
    at.run()
    at.radio(key='menu_tela').set_value('man').run()
    at.button(key='preparar_restore').click().run()
    assert not at.exception
    assert any('igual ao banco' in i.value for i in at.info)  # nada a restaurar
    assert not any(b.key == 'confirmar_restore_exec' for b in at.button)

    df = database.carregar_pedidos()
    df.loc[0, 'Pagamento'] = 'PAGO'
    assert database.salvar_pedidos(df)  # banco à frente da cópia
    at.run()
    assert any('será perdido' in e.value for e in at.error), [e.value for e in at.error]
    assert at.button(key='confirmar_restore_exec').disabled  # só depois de marcar a confirmação
