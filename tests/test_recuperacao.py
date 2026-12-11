from pathlib import Path
from datetime import date, timedelta

import gspread
import pandas as pd
import pytest
import streamlit as st

import copias_sheets
from integridade import validar_pedidos


class Aba:
    def __init__(self, linhas=()):
        self.linhas = list(linhas)
        self.row_count = 100

    def get_all_values(self):
        return self.linhas

    def update(self, range_name, values, **kwargs):
        self.linhas[:len(values)] = values

    def get(self, faixa):
        return self.linhas[:int(faixa.split(':A')[1])]

    def batch_clear(self, faixas):
        primeira = int(faixas[0].split(':')[0][1:])
        del self.linhas[primeira-1:]

    def append_row(self, row):
        self.linhas.append(row)


class Livro(dict):
    def worksheet(self, nome):
        if nome not in self:
            raise gspread.WorksheetNotFound(nome)
        return self[nome]

    def add_worksheet(self, nome, **kwargs):
        self[nome] = Aba()
        return self[nome]


@pytest.fixture
def nuvem(ambiente, monkeypatch):
    import sheets
    p, c = st.session_state.pedidos, st.session_state.clientes
    livro = Livro(Pedidos=Aba([list(p.columns), *p.astype(str).values.tolist()]),
                  Clientes=Aba([list(c.columns), *c.values.tolist()]), Backups_Log=Aba())
    monkeypatch.setattr(sheets, 'conectar_google_sheets', lambda: object())
    monkeypatch.setattr(sheets, 'obter_ou_criar_planilha', lambda _: livro)
    monkeypatch.setattr(sheets, 'ler_config_negocio', lambda _: {'preco_base':70})
    monkeypatch.setattr(sheets, 'salvar_config_negocio', lambda *args: None)
    return livro


@pytest.mark.somente_arquivo
def test_hibernacao_e_falha_entre_abas(nuvem, monkeypatch):
    import sheets, database, config
    assert sheets.sincronizar_com_sheets()[0]
    p = database.carregar_pedidos()
    p.loc[0,'Observacoes'] = 'Alteração posterior'
    assert database.salvar_pedidos(p)
    def falhar(**kwargs):
        raise OSError('sem rede')
    monkeypatch.setattr(nuvem['Clientes'], 'update', falhar)
    assert not sheets.sincronizar_com_sheets()[0]
    assert 'Alteração posterior' in nuvem['Pedidos'].linhas[1]
    Path(config.ARQUIVO_PEDIDOS).unlink()
    Path(config.ARQUIVO_CLIENTES).unlink()
    ok, msg = sheets.sincronizar_com_sheets('recuperar')
    assert ok, msg
    assert database.carregar_pedidos().iloc[0].Observacoes == ''
    assert len(database.carregar_clientes()) == 1
    assert '1 pedidos' in msg


@pytest.mark.somente_arquivo
def test_ausente_ou_truncado_bloqueia_envio(nuvem):
    import sheets, database, config
    p = Path(config.ARQUIVO_PEDIDOS)
    ant = nuvem['Pedidos'].linhas.copy()
    cab = database.carregar_pedidos().head(0)
    p.unlink()
    assert not sheets.sincronizar_com_sheets()[0]
    cab.to_csv(p, index=False)
    assert not sheets.sincronizar_com_sheets()[0]
    assert nuvem['Pedidos'].linhas == ant
    assert sheets.sincronizar_com_sheets('recuperar')[0]
    assert len(database.carregar_pedidos()) == 1


def test_legado_divergente_e_copia_alterada(nuvem):
    import sheets
    nuvem['Backups_Log'].append_row(['ontem','Backup confirmado','1','3'])
    assert not sheets.sincronizar_com_sheets('recuperar')[0]
    nuvem['Backups_Log'].linhas.clear()
    assert sheets.sincronizar_com_sheets()[0]
    meta = copias_sheets.indice(nuvem)
    nuvem[f"Backup_Dados_{meta['slot']}"].linhas.pop()
    # A base precisa estar à frente da cópia: igual a ela, no banco não há o que restaurar.
    import database
    p = database.carregar_pedidos()
    p.loc[0, 'Observacoes'] = 'depois da cópia'
    assert database.salvar_pedidos(p)
    assert not sheets.sincronizar_com_sheets('receber')[0]


@pytest.mark.somente_arquivo
def test_sobrevivente_e_preservado(nuvem):
    import sheets, database, config
    p = database.carregar_pedidos()
    p.loc[0, 'Observacoes'] = 'Ainda local'
    assert database.salvar_pedidos(p)
    Path(config.ARQUIVO_CLIENTES).unlink()
    assert sheets.sincronizar_com_sheets('recuperar')[0]
    assert database.carregar_pedidos().iloc[0].Observacoes == 'Ainda local'


def test_telefone_compartilhado_e_id_excluido(ambiente):
    import pedidos, database
    for nome in ['Pessoa A','Pessoa B']:
        assert pedidos.sincronizar_dados_cliente(nome,'11999990000')[0]
    assert {'Pessoa A','Pessoa B'} <= set(database.carregar_clientes().Nome)
    antigo = st.session_state.pedidos.copy()
    assert pedidos.excluir_pedido(1)[0]
    novo, erros, _ = pedidos.criar_pedido('Pessoa C',1,0,date.today()+timedelta(days=2),
        '12:00','🔴 Pendente','NÃO PAGO','',0,'')
    assert not erros and novo > 1
    st.session_state.pedidos = antigo
    assert not pedidos.excluir_pedido(1)[0]
    assert list(database.carregar_pedidos().ID_Pedido) == [novo]


def test_data_valor_e_id(ambiente):
    row = dict(ambiente[1], Data='07/12/2026')
    assert validar_pedidos(pd.DataFrame([row])).Data.iloc[0] == date(2026,12,7)
    with pytest.raises(ValueError, match='Linha 3'):
        validar_pedidos(pd.DataFrame([row,row]))
    with pytest.raises(ValueError, match='Valor'):
        validar_pedidos(pd.DataFrame([dict(row,Valor='ilegível')]))


def test_cadastro_pendente_pode_ser_concluido(ambiente, monkeypatch):
    import database, pedidos
    with monkeypatch.context() as falha:
        falha.setattr(pedidos, 'salvar_clientes', lambda df:False)
        numero, erros, avisos = pedidos.criar_pedido('Pessoa sem cadastro',1,0,
            date.today()+timedelta(days=2),'12:00','🔴 Pendente','NÃO PAGO','',0,'')
    assert numero and not erros and any('pendente' in msg for msg in avisos)
    assert pedidos.sincronizar_dados_cliente(*st.session_state.cliente_pendente)[0]
    assert len(database.carregar_pedidos()) == 2
    assert 'Pessoa sem cadastro' in set(database.carregar_clientes().Nome)


@pytest.mark.somente_arquivo
def test_boot_pela_tela(nuvem, monkeypatch):
    import config, sheets
    from streamlit.testing.v1 import AppTest
    assert sheets.sincronizar_com_sheets()[0]
    for arquivo in [config.ARQUIVO_PEDIDOS, config.ARQUIVO_CLIENTES,
                    config.ARQUIVO_CONFIG, '.caruru-integridade.json', '.backup-confirmado.json']:
        Path(arquivo).unlink()
    monkeypatch.setattr(sheets, 'verificar_status_sheets', lambda:(False, 'teste'))
    # Streamlit AppTest cria o próprio session_state na thread da aplicação.
    from streamlit.runtime.state import SessionStateProxy
    monkeypatch.setattr(st, 'session_state', SessionStateProxy())
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'))
    at.secrets['password'] = 'teste'
    at.session_state['password_correct'] = True
    at.run()
    assert not at.exception
    assert len(at.session_state['clientes']) == len(at.session_state['pedidos']) == 1
    assert any('Base disponível' in item.value for item in at.info)


@pytest.mark.somente_arquivo
def test_backup_lista_as_abas_uma_vez_e_continua_recuperavel(nuvem, monkeypatch):
    """Cada planilha.worksheet() custa uma ida ao Google; o backup lista as abas uma vez só."""
    import sheets, database, config
    buscas = []
    monkeypatch.setattr(Livro, 'worksheets', lambda self: list(self.values()), raising=False)
    original = Livro.worksheet
    monkeypatch.setattr(Livro, 'worksheet', lambda self, nome: buscas.append(nome) or original(self, nome))
    for aba in nuvem.values():
        aba.title = next(n for n, a in nuvem.items() if a is aba)
    _add = Livro.add_worksheet

    def add(self, nome, **kwargs):
        ws = _add(self, nome, **kwargs)
        ws.title = nome
        return ws
    monkeypatch.setattr(Livro, 'add_worksheet', add)

    for _ in range(2):
        p = database.carregar_pedidos()
        p.loc[0, 'Observacoes'] = f'Alteração {_}'
        assert database.salvar_pedidos(p)
        ok, msg = sheets.sincronizar_com_sheets()
        assert ok, msg
    assert buscas == []
    Path(config.ARQUIVO_PEDIDOS).unlink()
    Path(config.ARQUIVO_CLIENTES).unlink()
    assert sheets.sincronizar_com_sheets('recuperar')[0]
    assert database.carregar_pedidos().iloc[0].Observacoes == 'Alteração 1'


def test_preco_igual_nao_regrava_config(ambiente, monkeypatch):
    import sheets
    escritas = []

    class WS:
        rows = [{'Chave': 'preco_base', 'Valor': '70'}]
        def get_all_records(self): return self.rows
        def update_cell(self, linha, col, valor):
            escritas.append((linha, col, valor))
            self.rows[linha - 2]['Valor'] = valor
        def append_row(self, row): escritas.append(row)

    class Book:
        def worksheet(self, name): return WS()
    monkeypatch.setattr(sheets, 'obter_ou_criar_planilha', lambda *a: Book())
    sheets.salvar_config_negocio(object(), {'preco_base': 70})
    assert escritas == []
    sheets.salvar_config_negocio(object(), {'preco_base': 75})
    assert escritas == [(2, 2, '75.0')]
