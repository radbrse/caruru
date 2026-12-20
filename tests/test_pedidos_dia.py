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
    chaves = {getattr(w, 'key', None) or '' for w in at.button}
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
