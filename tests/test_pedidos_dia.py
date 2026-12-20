"""21.10: marca Congelado, aviso de dia sem pedidos, atalhos e calendário em Pedidos do dia."""
from datetime import date, timedelta

import pandas as pd
import pytest

from config import hoje_brasil
from conftest import MODO, novo_banco, postgres_disponivel
from test_sessao import _pedido, _sessao, base  # noqa: F401  (base é fixture)


def _df(*linhas):
    return pd.DataFrame([dict(Data=d, Status=s) for d, s in linhas])


# ── Funções de dias ────────────────────────────────────────────────────────
def test_dias_com_pedidos_conta_ativos_e_a_entregar():
    from views.pedidos_dia import dias_com_pedidos
    d1, d2, d3 = date(2026, 12, 22), date(2026, 12, 24), date(2026, 12, 26)
    df = _df((d1, '🔴 Pendente'), (d1, '✅ Entregue'), (d2, '✅ Entregue'),
             (d3, '🚫 Cancelado'), (None, '🔴 Pendente'))
    assert dias_com_pedidos(df) == {d1: (2, 1), d2: (1, 0)}
    assert dias_com_pedidos(pd.DataFrame(columns=['Data', 'Status'])) == {}


def test_dia_mais_proximo_prefere_o_futuro():
    from views.pedidos_dia import dia_mais_proximo
    ref = date(2026, 12, 19)
    dias = {date(2026, 12, 10): (1, 0), date(2026, 12, 24): (1, 1), date(2026, 12, 22): (2, 2)}
    assert dia_mais_proximo(dias, ref) == date(2026, 12, 22)
    assert dia_mais_proximo({date(2026, 12, 10): (1, 0), date(2026, 12, 15): (1, 0)}, ref) == date(2026, 12, 15)
    assert dia_mais_proximo({}, ref) is None


# ── Tela ──────────────────────────────────────────────────────────────────
def _base_sem_pedido_hoje():
    import database
    hoje = hoje_brasil()
    a, b = hoje + timedelta(days=3), hoje + timedelta(days=5)
    linhas = [dict(_pedido(1, 'Ana'), Data=a), dict(_pedido(2, 'Bia'), Data=a, Congelado=True),
              dict(_pedido(3, 'Caio'), Data=b)]
    assert database.salvar_pedidos(pd.DataFrame(linhas), substituir=True)
    return a, b


@pytest.mark.usefixtures('base')
def test_dia_sem_pedidos_aponta_o_proximo_e_o_botao_leva_ate_ele():
    a, _ = _base_sem_pedido_hoje()
    at = _sessao()
    at.run()
    assert not at.exception
    aviso = ' '.join(i.value for i in at.info)
    assert 'Nenhum pedido para hoje' in aviso and a.strftime('%d/%m') in aviso
    at.button(key='ir_dia_mais_proximo').click().run()
    assert not at.exception
    assert at.session_state['data_pedidos_dia'] == a
    assert not any('Nenhum pedido para' in i.value for i in at.info)
    # Congelado aparece na linha do pedido.
    assert any('Congelado' in m.value for m in at.markdown)


@pytest.mark.usefixtures('base')
def test_calendario_destaca_dias_e_clique_troca_a_data():
    a, _ = _base_sem_pedido_hoje()
    at = _sessao()
    at.run()
    # Fechado, a grade nem é montada (cliques no resto da tela ficam leves).
    assert not any((getattr(w, 'key', None) or '').startswith('cald_') for w in at.button)
    at.session_state['cal_aberto'] = True
    at.run()
    chaves = {getattr(w, 'key', None) or '' for w in at.button}
    assert any(k.startswith('cald_') for k in chaves)
    hoje = hoje_brasil()
    if a.month == hoje.month:
        assert f'cald_pend_{a.isoformat()}' in chaves
        assert f'cald_sel_hoje_{hoje.isoformat()}' in chaves
        at.button(key=f'cald_pend_{a.isoformat()}').click().run()
        assert not at.exception and at.session_state['data_pedidos_dia'] == a
    # Avança de mês e volta para hoje.
    at.button(key='calnav_prox').click().run()
    assert not at.exception
    at.button(key='calnav_hoje').click().run()
    assert at.session_state['data_pedidos_dia'] == hoje


@pytest.mark.usefixtures('base')
def test_atalho_dos_proximos_dias():
    _, b = _base_sem_pedido_hoje()
    at = _sessao()
    at.run()
    atalho = at.pills(key='atalho_proximos_dias')
    rotulo = next(o for o in atalho.options if b.strftime('%d/%m') in o)
    atalho.set_value(rotulo).run()
    assert not at.exception
    assert at.session_state['data_pedidos_dia'] == b
    assert at.pills(key='atalho_proximos_dias').value is None


# ── Congelado ─────────────────────────────────────────────────────────────
def test_congelado_criado_gravado_e_exibido(ambiente):
    import database, telegram_format
    from pedidos import criar_pedido
    from utils import cliente_html
    nid, erros, _ = criar_pedido('Dora', 1, 0, date.today() + timedelta(days=2), '12:00', '🔴 Pendente',
                                 'NÃO PAGO', '', 0, '', congelado=True)
    assert not erros
    df = database.carregar_pedidos()
    pedido = df[df.ID_Pedido == nid].iloc[0]
    assert pedido['Congelado'] is True or pedido['Congelado'] == True  # noqa: E712
    assert not bool(df[df.ID_Pedido == 1].iloc[0]['Congelado'])
    assert 'Congelado' in cliente_html(pedido, '')
    assert 'Congelado' not in cliente_html(df[df.ID_Pedido == 1].iloc[0], '')
    assert '❄️ Congelado' in telegram_format.formatar_mensagem([pedido], pedido['Data'])


@pytest.mark.skipif(not postgres_disponivel(), reason='sem Postgres para teste')
@pytest.mark.skipif(MODO == 'banco', reason='roda uma vez, no modo arquivo')
def test_tabela_antiga_ganha_coluna_congelado(ambiente, monkeypatch):
    import psycopg
    import banco, database
    url = novo_banco()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(banco.ESQUEMA.split('-- 21.10')[0])  # app_meta + pedidos de antes da 21.10
        conn.execute("insert into pedidos (id_pedido, cliente, data, status, pagamento) "
                     "values (1, 'Ana', '2026-12-22', '🔴 Pendente', 'NÃO PAGO')")
    monkeypatch.setenv('SUPABASE_DB_URL', url)
    banco.resetar()
    banco.gravar_meta('migrado', True)
    df = database.carregar_pedidos()
    assert list(df.Cliente) == ['Ana'] and not bool(df.iloc[0]['Congelado'])
    df.loc[0, 'Congelado'] = True
    assert database.salvar_pedidos(df)
    assert bool(database.carregar_pedidos().iloc[0]['Congelado'])


# ── Dados de antes da 21.10 (sem a coluna Congelado) ──────────────────────
def _antigo(id_pedido, cliente, **extra):
    """Pedido no formato gravado pela 21.9: 17 colunas, sem Congelado."""
    return dict(ID_Pedido=id_pedido, Cliente=cliente, Caruru=1.0, Bobo=0.5, Valor=105.0,
                Data=str(date.today() + timedelta(days=4)), Hora='10:30', Hora_Entrega='',
                Status='🔴 Pendente', Pagamento='METADE', Contato='71999990000', Desconto=0.0,
                Entrada=20.0, Observacoes='sem pimenta', Extra='True', Vegano='False', Delivery='True', **extra)


def test_restaurar_copia_antiga_preserva_todos_os_campos(ambiente):
    import database
    antigos = pd.DataFrame([_antigo(1, 'Ana'), _antigo(2, 'Bia')])
    assert 'Congelado' not in antigos.columns
    ok, msg = database.restaurar_conjunto(antigos, pd.DataFrame([dict(Nome='Ana', Contato='', Observacoes='')]),
                                          {'preco_base': 70.0})
    assert ok, msg
    df = database.carregar_pedidos()
    assert list(df.ID_Pedido) == [1, 2]
    p = df.iloc[0]
    assert (p.Cliente, p.Caruru, p.Bobo, p.Valor, p.Entrada, p.Pagamento, p.Observacoes, p.Contato) == \
        ('Ana', 1.0, 0.5, 105.0, 20.0, 'METADE', 'sem pimenta', '71999990000')
    assert bool(p.Extra) and bool(p.Delivery) and not bool(p.Vegano) and not bool(p.Congelado)


def test_copia_do_sheets_antiga_le_e_restaura(ambiente):
    """Cópia em JSON gravada pela 21.9 (cabeçalho de 17 colunas) volta inteira."""
    import json
    import copias_sheets, database
    pedidos = pd.DataFrame([_antigo(1, 'Ana')])
    clientes = pd.DataFrame([dict(Nome='Ana', Contato='', Observacoes='')])
    linhas = []
    for tabela in (pedidos, clientes):
        dados = tabela.fillna('').astype(str)
        for row in [list(dados.columns), *dados.values.tolist()]:
            linhas.append([json.dumps(row, ensure_ascii=False)])

    class Aba:
        def get(self, faixa):
            return linhas

    class Planilha:
        def worksheet(self, nome):
            return Aba()

    meta = dict(slot=0, pedidos=1, clientes=1, hash=copias_sheets.resumo(linhas))
    df_p, df_c = copias_sheets.ler(Planilha(), meta)
    ok, msg = database.restaurar_conjunto(df_p, df_c, {'preco_base': 70.0})
    assert ok, msg
    p = database.carregar_pedidos().iloc[0]
    assert p.Cliente == 'Ana' and p.Entrada == 20.0 and bool(p.Delivery) and not bool(p.Congelado)


def test_importar_csv_antigo_sem_congelado(ambiente):
    import io
    import database
    csv = pd.DataFrame([_antigo(5, 'Caio')]).to_csv(index=False).encode('utf-8')
    arquivo = io.BytesIO(csv)
    arquivo.name, arquivo.size = 'antigo.csv', len(csv)
    ok, msg, df = database.importar_csv_externo(arquivo, 'Pedidos')
    assert ok, msg
    assert 'Congelado' in df.columns
    assert not df['Congelado'].astype(str).str.lower().eq('true').any()


def test_pedido_da_lixeira_antiga_volta_sem_perder_nada(ambiente):
    """Item excluído na 21.9 (sem Congelado) é restaurado com todos os campos."""
    import time
    import banco, database
    dados = _antigo(9, 'Dora')
    if banco.ativo():
        from psycopg.types.json import Jsonb
        with banco.transacao() as cur:
            cur.execute("insert into pedidos_lixeira (id_pedido, dados, motivo) values (%s, %s, %s)",
                        (9, Jsonb(dados), 'teste'))
    else:
        database._gravar_lixeira_arquivo([dict(chave='k9', dados=dados, motivo='teste', quando=time.time())])
    item = database.listar_lixeira()[0]
    import streamlit as st
    st.session_state.pedidos = database.carregar_pedidos()
    ok, msg = database.restaurar_da_lixeira(item['chave'])
    assert ok, msg
    df = database.carregar_pedidos()
    p = df[df.ID_Pedido == 9].iloc[0]
    assert (p.Cliente, p.Valor, p.Entrada, p.Observacoes) == ('Dora', 105.0, 20.0, 'sem pimenta')
    assert bool(p.Delivery) and not bool(p.Congelado)
    assert 1 in set(df.ID_Pedido)  # o pedido que já existia continua lá
