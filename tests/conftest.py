import os
import sys
import uuid
from pathlib import Path
from datetime import date, timedelta
from urllib.parse import urlsplit
import pytest
import pandas as pd
import streamlit as st
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# CARURU_MODO_TESTE=banco roda a suíte inteira contra um Postgres de verdade:
# TEST_DATABASE_URL (CI) ou um servidor local descartável (pacote pgserver).
MODO = os.environ.get('CARURU_MODO_TESTE', 'arquivo')
_PG = {}


def pytest_configure(config):
    config.addinivalue_line('markers', 'somente_arquivo: cenário que só existe no modo CSV + Sheets')
    config.addinivalue_line('markers', 'banco: precisa de um Postgres (pgserver ou TEST_DATABASE_URL)')


def postgres_disponivel():
    if os.environ.get('TEST_DATABASE_URL'):
        return True
    try:
        import pgserver  # noqa: F401
        return True
    except ImportError:
        return False


def novo_banco():
    """Endereço de um banco vazio, só deste teste."""
    import psycopg
    if 'uri' not in _PG:
        uri = os.environ.get('TEST_DATABASE_URL')
        if not uri:
            import pgserver
            import tempfile
            _PG['srv'] = pgserver.get_server(tempfile.mkdtemp(prefix='caruru-pg-'), cleanup_mode='stop')
            uri = _PG['srv'].get_uri()
        _PG['uri'] = uri
    nome = 't' + uuid.uuid4().hex[:16]
    with psycopg.connect(_PG['uri'], autocommit=True) as conn:
        conn.execute(f'create database {nome}')
    return urlsplit(_PG['uri'])._replace(path='/' + nome).geturl()


class State(dict):
    __getattr__ = dict.__getitem__
    __setattr__ = dict.__setitem__


@pytest.fixture
def ambiente(tmp_path, monkeypatch, request):
    import banco
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv('SUPABASE_DB_URL', raising=False)
    monkeypatch.delenv('GCP_SERVICE_ACCOUNT', raising=False)
    banco.resetar()
    request.addfinalizer(banco.resetar)
    if MODO == 'banco':
        if request.node.get_closest_marker('somente_arquivo'):
            pytest.skip('cenário exclusivo do modo arquivo')
        monkeypatch.setenv('SUPABASE_DB_URL', novo_banco())
        banco.gravar_meta('migrado', True)
        banco.resetar()
    monkeypatch.setattr(st, 'secrets', {})
    monkeypatch.setattr(st, 'session_state', State(sync_automatico_habilitado=False))
    monkeypatch.setattr(st, 'toast', lambda *a, **k: None)
    def sem_rede(*a, **k):
        raise AssertionError('Rede real proibida nos testes')
    monkeypatch.setattr(requests.sessions.Session, 'request', sem_rede)
    import config, database, sheets
    monkeypatch.setattr(sheets, 'conectar_google_sheets', lambda: None)
    assert config.salvar_config({'preco_base': 70.0})
    row = dict(ID_Pedido=1, Cliente='Cliente Teste', Caruru=1., Bobo=0., Valor=70.,
               Data=date.today()+timedelta(days=7), Hora='12:00', Hora_Entrega='',
               Status='🔴 Pendente', Pagamento='NÃO PAGO', Contato='', Desconto=0.,
               Entrada=0., Observacoes='', Extra=False, Vegano=False, Delivery=False)
    assert database.salvar_pedidos(pd.DataFrame([row]), substituir=True)
    assert database.salvar_clientes(pd.DataFrame([dict(Nome='Cliente Teste', Contato='', Observacoes='')]), substituir=True)
    st.session_state.pedidos = database.carregar_pedidos()
    st.session_state.clientes = database.carregar_clientes()
    return tmp_path, row
