"""Outra sessão (outro aparelho) gravou: a tela recarrega sozinha, no arquivo e no banco."""
import json
from config import hoje_brasil
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from conftest import MODO, novo_banco, postgres_disponivel

APP = str(Path(__file__).resolve().parents[1] / 'app.py')


def _pedido(id_pedido, cliente):
    return dict(ID_Pedido=id_pedido, Cliente=cliente, Caruru=1, Bobo=0, Valor=70, Data=hoje_brasil(),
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


# ── Auditoria 21.8: confirmações abertas enquanto outro aparelho grava ─────────

def _gravar_em_outro_aparelho(**campos):
    import database
    df = database.carregar_pedidos()
    for coluna, valor in campos.items():
        df.loc[df.ID_Pedido == 1, coluna] = valor
    assert database.salvar_pedidos(df)


def test_exclusao_cancelada_se_o_pedido_foi_pago_em_outro_aparelho(base):
    import database
    pc = _sessao()
    pc.run()
    pc.button(key='excluir_1').click().run()          # abre a confirmação
    assert any('Excluir o pedido #1' in w.value for w in pc.warning)

    _gravar_em_outro_aparelho(Pagamento='PAGO')       # celular registra o pagamento

    pc.button(key='confirmar_sim_1').click().run()    # PC confirma a exclusão
    assert not pc.exception
    assert list(database.carregar_pedidos().ID_Pedido) == [1]
    assert database.carregar_pedidos().Pagamento.iloc[0] == 'PAGO'
    assert any('mudou desde que a confirmação foi aberta' in e.value for e in pc.error)


def test_exclusao_sem_mudanca_continua_funcionando(base):
    import database
    pc = _sessao()
    pc.run()
    pc.button(key='excluir_1').click().run()
    pc.button(key='confirmar_sim_1').click().run()
    assert not pc.exception
    assert database.carregar_pedidos().empty
    assert 'foto_exclusao_1' not in pc.session_state


def _historico(pedidos):
    import database
    assert database.salvar_pedidos(pd.DataFrame(pedidos), substituir=True)
    pc = _sessao()
    pc.run()
    pc.radio(key='menu_tela').set_value('hist').run()
    assert not pc.exception
    return pc


def _entregue(id_pedido, cliente, pagamento, valor=110):
    return dict(_pedido(id_pedido, cliente), Status='✅ Entregue', Pagamento=pagamento, Valor=valor)


def test_limpar_historico_mantem_pedidos_com_saldo(base):
    import database
    pc = _historico([_entregue(1, 'Ana', 'PAGO'), _entregue(2, 'Bia', 'NÃO PAGO'),
                     _entregue(3, 'Caio', 'NÃO PAGO', valor=210) | dict(Entrada=100)])
    next(b for b in pc.button if b.label == 'Limpar histórico').click().run()
    assert any('1 pedido(s) entregue(s) e quitado(s)' in e.value for e in pc.error)
    assert any('2 pedido(s) entregue(s) com saldo' in c.value for c in pc.caption)
    pc.button(key='confirmar_limpar_hist').click().run()
    assert not pc.exception
    assert sorted(database.carregar_pedidos().ID_Pedido) == [2, 3]


def test_excluir_selecionados_mantem_pedidos_com_saldo(base):
    import database
    pc = _historico([_entregue(1, 'Ana', 'PAGO'), _entregue(2, 'Bia', 'NÃO PAGO')])
    pc.checkbox(key='sel_hist_1').check().run()
    pc.checkbox(key='sel_hist_2').check().run()
    pc.button(key='btn_del_sel_hist').click().run()
    assert any('1 selecionado(s) ainda têm saldo' in c.value for c in pc.caption)
    pc.button(key='confirmar_del_sel_hist').click().run()
    assert not pc.exception
    assert list(database.carregar_pedidos().ID_Pedido) == [2]


def test_historico_so_com_saldo_nao_oferece_exclusao(base):
    import database
    pc = _historico([_entregue(2, 'Bia', 'NÃO PAGO')])
    next(b for b in pc.button if b.label == 'Limpar histórico').click().run()
    assert not [b for b in pc.button if b.key == 'confirmar_limpar_hist']
    assert list(database.carregar_pedidos().ID_Pedido) == [2]


def test_edicao_de_cliente_nao_sobrescreve_outro_aparelho(base):
    import database
    pc = _sessao()
    pc.run()
    pc.radio(key='menu_tela').set_value('cli').run()
    pc.button(key='edit_cli_0').click().run()        # PC abre a edição de Ana

    cli = database.carregar_clientes()                # celular muda o telefone de Ana
    cli.loc[cli.Nome == 'Ana', 'Contato'] = '71988887777'
    assert database.salvar_clientes(cli)

    pc.text_area[-1].set_value('Prefere entrega cedo')
    next(b for b in pc.button if b.label == 'Salvar').click().run()
    assert not pc.exception
    atual = database.carregar_clientes().set_index('Nome').loc['Ana']
    assert atual.Contato == '71988887777' and not atual.Observacoes
    assert any('alterado em outro aparelho' in w.value for w in pc.warning)
    assert 'cli_editando' not in pc.session_state      # fecha: o formulário tinha o telefone antigo

    # Reabre com o cadastro atual e grava sem perder o telefone novo.
    pc.button(key='edit_cli_0').click().run()
    assert any(t.value == '71988887777' for t in pc.text_input)
    pc.text_area[-1].set_value('Prefere entrega cedo')
    next(b for b in pc.button if b.label == 'Salvar').click().run()
    atual = database.carregar_clientes().set_index('Nome').loc['Ana']
    assert atual.Observacoes == 'Prefere entrega cedo' and atual.Contato == '71988887777'



def test_limpeza_apaga_so_a_lista_mostrada_na_confirmacao(base):
    import database
    pc = _historico([_entregue(1, 'Ana', 'PAGO'), _entregue(2, 'Bia', 'NÃO PAGO'), _entregue(3, 'Caio', 'PAGO')])
    next(b for b in pc.button if b.label == 'Limpar histórico').click().run()
    assert any('2 pedido(s) entregue(s) e quitado(s)' in e.value for e in pc.error)

    df = database.carregar_pedidos()                     # outro aparelho, com a confirmação aberta:
    df.loc[df.ID_Pedido == 2, 'Pagamento'] = 'PAGO'      # paga o #2 (não estava na lista)
    df.loc[df.ID_Pedido == 3, 'Observacoes'] = 'trocar'  # e anota algo no #3
    assert database.salvar_pedidos(df)

    pc.button(key='confirmar_limpar_hist').click().run()
    assert not pc.exception
    assert sorted(database.carregar_pedidos().ID_Pedido) == [2, 3]
    assert [i['ID_Pedido'] for i in database.listar_lixeira()] == [1]


def test_pedido_excluido_volta_da_lixeira(base):
    import database
    original = database.carregar_pedidos()
    pc = _sessao()
    pc.run()
    pc.button(key='excluir_1').click().run()
    pc.button(key='confirmar_sim_1').click().run()
    assert database.carregar_pedidos().empty
    item, = database.listar_lixeira()
    assert item['ID_Pedido'] == 1 and item['Cliente'] == 'Ana'

    pc.radio(key='menu_tela').set_value('man').run()
    pc.button(key='abrir_lixeira').click().run()
    pc.button(key=f"restaurar_lix_{item['chave']}").click().run()
    assert not pc.exception
    volta = database.carregar_pedidos()
    pd.testing.assert_frame_equal(volta.reset_index(drop=True), original.reset_index(drop=True))
    assert database.listar_lixeira() == []
    assert not [b for b in pc.button if (b.key or '').startswith('restaurar_lix_')]
