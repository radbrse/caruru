"""Supabase (Postgres) como base principal: migração, transações e cópia no Sheets."""
import os
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st

from conftest import MODO, novo_banco, postgres_disponivel

pytestmark = [
    pytest.mark.banco,
    pytest.mark.skipif(not postgres_disponivel(), reason='sem Postgres para teste'),
    # Partem da base em arquivo (modo padrão) e ligam o banco durante o teste.
    pytest.mark.skipif(MODO == 'banco', reason='roda uma vez, no modo arquivo'),
]


def _csv(df):
    return df.to_csv(index=False)


@pytest.fixture
def com_banco(ambiente, monkeypatch):
    """Base em arquivo + banco configurado, ainda sem migração."""
    import banco
    monkeypatch.setenv('SUPABASE_DB_URL', novo_banco())
    banco.resetar()
    return ambiente


@pytest.fixture
def migrado(com_banco):
    import database
    ok, msg = database.migrar_para_banco()
    assert ok, msg
    st.session_state.pedidos = database.carregar_pedidos()
    st.session_state.clientes = database.carregar_clientes()
    return com_banco


def test_configurado_sem_migrar_continua_nos_arquivos(com_banco):
    import banco, database
    assert banco.configurado() and not banco.ativo()
    df = database.carregar_pedidos()
    df.loc[0, 'Cliente'] = 'Alterado no arquivo'
    assert database.salvar_pedidos(df)
    assert 'Alterado no arquivo' in Path('banco_de_dados_caruru.csv').read_text(encoding='utf-8')
    assert banco.status()['pedidos'] == 0


def test_migracao_copia_tudo_confere_e_ativa(com_banco):
    import banco, config, database
    from integridade import atualizar_meta
    df = database.carregar_pedidos()
    extra = {**com_banco[1], 'ID_Pedido': 2, 'Cliente': 'Maria', 'Entrada': 30.0, 'Extra': True,
             'Delivery': True, 'Hora_Entrega': '15:40', 'Observacoes': 'sem pimenta', 'Contato': '79999990000'}
    df = pd.concat([df, pd.DataFrame([extra])], ignore_index=True)
    df.attrs = database.carregar_pedidos().attrs
    assert database.salvar_pedidos(df)
    assert database.registrar_alteracao('CRIAR', 2, 'pedido_completo', None, 'Maria')
    atualizar_meta(ultimo_id=10)  # número 10 já foi usado e excluído
    antes_p, antes_c = _csv(database.carregar_pedidos()), _csv(database.carregar_clientes())

    ok, msg = database.migrar_para_banco()
    assert ok, msg
    assert banco.ativo()
    assert _csv(database.carregar_pedidos()) == antes_p
    assert _csv(database.carregar_clientes()) == antes_c
    assert config.obter_preco_base() == 70.0
    assert len(database.carregar_historico()) == 1
    assert banco.ultimo_id() == 10

    # Depois de migrar, o arquivo não é mais lido nem escrito.
    arquivo = Path('banco_de_dados_caruru.csv').read_bytes()
    st.session_state.pedidos = database.carregar_pedidos()
    from pedidos import criar_pedido
    nid, erros, _ = criar_pedido('Ana', 1, 0, date.today() + timedelta(days=3), '12:00', '🔴 Pendente',
                                 'NÃO PAGO', '', 0, '')
    assert not erros and nid == 11
    assert Path('banco_de_dados_caruru.csv').read_bytes() == arquivo
    assert banco.status()['pedidos'] == 3


def test_migrar_duas_vezes_e_recusado(migrado):
    import database
    ok, msg = database.migrar_para_banco()
    assert not ok and 'antes' in msg


def test_migracao_invalida_nao_ativa_nem_grava(com_banco):
    import banco, database
    df = database.carregar_pedidos()
    df.loc[0, 'Entrada'] = 500.0  # maior que o valor: o banco não aceita
    assert database.salvar_pedidos(df)
    ok, msg = database.migrar_para_banco()
    assert not ok and '#1' in msg
    banco.resetar()
    assert not banco.ativo()
    assert banco.status()['pedidos'] == 0 and banco.status()['clientes'] == 0


def test_sessao_desatualizada_nao_sobrescreve(migrado):
    import database
    sessao_a = database.carregar_pedidos()
    sessao_b = database.carregar_pedidos()
    sessao_b.loc[0, 'Cliente'] = 'Gravado pela sessão B'
    assert database.salvar_pedidos(sessao_b)
    sessao_a.loc[0, 'Cliente'] = 'Sessão A desatualizada'
    assert not database.salvar_pedidos(sessao_a)
    assert database.carregar_pedidos().loc[0, 'Cliente'] == 'Gravado pela sessão B'


def test_restauracao_e_tudo_ou_nada(migrado, monkeypatch):
    import banco, config, database
    antes_p, antes_c = _csv(database.carregar_pedidos()), _csv(database.carregar_clientes())

    def falha(*a, **k):
        raise RuntimeError('falha simulada nos clientes')
    monkeypatch.setattr(banco, '_escrever_clientes', falha)
    ok, msg = database.restaurar_conjunto(pd.DataFrame([{**migrado[1], 'ID_Pedido': 99}]),
                                          pd.DataFrame([dict(Nome='Novo', Contato='', Observacoes='')]),
                                          {'preco_base': 90})
    assert not ok
    assert _csv(database.carregar_pedidos()) == antes_p
    assert _csv(database.carregar_clientes()) == antes_c
    assert config.obter_preco_base() == 70.0


def test_clique_nao_chama_o_sheets(migrado, monkeypatch):
    import sheets
    from pedidos import atualizar_pedido

    def proibido(*a, **k):
        raise AssertionError('o clique não deve esperar o Google Sheets')
    monkeypatch.setattr(sheets, 'sincronizar_com_sheets', proibido)
    st.session_state['sync_automatico_habilitado'] = True
    ok, msg = atualizar_pedido(1, {'Pagamento': 'PAGO'})
    assert ok, msg
    assert st.session_state['sync_stats']['ultimo_status'] == '🗄️ BANCO'


def test_numero_excluido_nao_volta(migrado):
    from pedidos import criar_pedido, excluir_pedido
    dia = date.today() + timedelta(days=2)
    nid, erros, _ = criar_pedido('Bia', 1, 0, dia, '12:00', '🔴 Pendente', 'NÃO PAGO', '', 0, '')
    assert not erros and nid == 2
    assert excluir_pedido(nid)[0]
    nid2, erros, _ = criar_pedido('Caio', 1, 0, dia, '12:00', '🔴 Pendente', 'NÃO PAGO', '', 0, '')
    assert not erros and nid2 == 3


def test_preco_no_banco_sem_sheets(migrado, monkeypatch):
    import config, sheets
    monkeypatch.setattr(sheets, 'conectar_google_sheets', lambda: None)
    ok, msg = config.atualizar_preco_base(80)
    assert ok, msg
    assert config.obter_preco_base() == 80


def test_estado_do_backup_no_banco(migrado):
    import banco, database
    from storage import estado_backup, registrar_resultado_backup
    nivel, msg = estado_backup()
    assert nivel == 'warning' and 'ainda não' in msg
    registrar_resultado_backup(True)
    assert estado_backup()[0] == 'success'
    df = database.carregar_pedidos()
    df.loc[0, 'Pagamento'] = 'PAGO'
    assert database.salvar_pedidos(df)
    assert estado_backup()[0] == 'success'  # salvo no banco; cópia recente
    estado = banco.ler_meta('backup_sheets')
    banco.gravar_meta('backup_sheets', {**estado, 'data': '01/01/2026 08:00:00'})
    nivel, msg = estado_backup()
    assert nivel == 'warning' and 'atrasada' in msg
    registrar_resultado_backup(True)
    registrar_resultado_backup(False, 'sem rede')
    nivel, msg = estado_backup()
    assert nivel == 'error' and 'Última cópia boa' in msg


def test_backup_sheets_registra_a_copia_enviada(migrado, monkeypatch):
    """A assinatura gravada é a da cópia lida, mesmo se alguém salvar durante o envio."""
    import database, sheets
    from storage import estado_backup
    enviados = {}

    class Livro:
        def worksheet(self, nome):
            raise RuntimeError('sem log')

    def publicar(planilha, p, c, config, anterior=None):
        enviados['pedidos'] = len(p)
        # Outra sessão grava enquanto a cópia sobe.
        df = database.carregar_pedidos()
        df.loc[0, 'Observacoes'] = 'mudou durante o backup'
        assert database.salvar_pedidos(df)
        return {'ultimo_id': 1}

    monkeypatch.setattr(sheets, 'conectar_google_sheets', lambda: object())
    monkeypatch.setattr(sheets, '_livro_da_sincronizacao', lambda c: _Ctx(Livro()))
    monkeypatch.setattr(sheets.copias, 'indice', lambda planilha: {'ultimo_id': 1})
    monkeypatch.setattr(sheets.copias, 'publicar', publicar)
    monkeypatch.setattr(sheets, 'salvar_no_sheets', lambda c, a, df: (True, 'ok'))
    monkeypatch.setattr(sheets, 'salvar_config_negocio', lambda c, cfg: None)
    ok, msg = sheets.sincronizar_com_sheets('enviar')
    assert ok, msg
    assert enviados['pedidos'] == 1
    import banco
    assert banco.ler_meta('backup_sheets')['assinatura'] != banco.assinatura()


class _Ctx:
    def __init__(self, valor):
        self.valor = valor

    def __enter__(self):
        return self.valor

    def __exit__(self, *a):
        return False


def test_banco_fora_do_ar_avisa_sem_trocar_de_base(ambiente, monkeypatch):
    import banco, database
    monkeypatch.setattr(banco, 'ESPERA_CONEXAO', 2)
    monkeypatch.setenv('SUPABASE_DB_URL', 'postgresql://postgres:segredo123@127.0.0.1:9/postgres')
    banco.resetar()
    with pytest.raises(banco.BancoIndisponivel) as erro:
        banco.ativo()
    # A causa real aparece (não só "PoolTimeout"), sem a senha.
    assert '127.0.0.1' in str(erro.value) and 'segredo123' not in str(erro.value)
    assert not database.salvar_pedidos(st.session_state.pedidos)  # erro claro, nada vai para o CSV
    assert banco.status()['conectado'] is False


def test_backup_agendado_so_copia_quando_muda(migrado, monkeypatch):
    import backup_sheets, database, sheets
    from storage import registrar_resultado_backup
    chamadas = []

    def copiar(modo):
        chamadas.append(modo)
        registrar_resultado_backup(True)
        return True, 'ok'
    monkeypatch.setattr(sheets, 'sincronizar_com_sheets', copiar)
    monkeypatch.setenv('GCP_SERVICE_ACCOUNT', '{}')
    assert backup_sheets.main() == 0 and chamadas == ['enviar']
    assert backup_sheets.main() == 0 and chamadas == ['enviar']  # nada mudou: não copia
    df = database.carregar_pedidos()
    df.loc[0, 'Pagamento'] = 'PAGO'
    assert database.salvar_pedidos(df)
    monkeypatch.setattr(sheets, 'sincronizar_com_sheets', lambda modo: (False, 'Sheets fora do ar'))
    assert backup_sheets.main() == 1  # falha aparece no GitHub


def test_backup_agendado_antes_da_migracao_nao_faz_nada(com_banco, monkeypatch):
    import backup_sheets, sheets
    monkeypatch.setattr(sheets, 'sincronizar_com_sheets', lambda modo: pytest.fail('não deveria copiar'))
    assert backup_sheets.main() == 0


def test_notificador_le_do_banco_e_volta_ao_sheets(migrado, monkeypatch):
    import banco, notificador
    alvo = date.today() + timedelta(days=7)  # data do pedido do ambiente
    pedidos = notificador.carregar_pedidos_do_banco(alvo)
    assert [p['Cliente'] for p in pedidos] == ['Cliente Teste'] and pedidos[0]['Data'] == alvo.isoformat()
    assert notificador.carregar_pedidos_do_banco(alvo + timedelta(days=1)) == []
    monkeypatch.setattr(banco, 'ESPERA_CONEXAO', 2)
    monkeypatch.setenv('SUPABASE_DB_URL', 'postgresql://postgres:x@127.0.0.1:9/postgres')
    banco.resetar()
    assert notificador.carregar_pedidos_do_banco(alvo) is None  # cai para a cópia do Sheets


def test_trocar_de_tela_nao_consulta_o_banco(migrado, monkeypatch):
    """Preço e estado da cópia ficam em memória; gravações deste processo invalidam na hora."""
    import banco, config, database, psycopg
    from storage import estado_backup, registrar_resultado_backup
    contagem = []
    original = banco.transacao

    def contar(*a, **k):
        contagem.append(1)
        return original(*a, **k)
    monkeypatch.setattr(banco, 'transacao', contar)
    registrar_resultado_backup(True)
    config.carregar_config(), estado_backup()  # aquece
    contagem.clear()
    for _ in range(3):  # o que cada troca de tela lê
        config.carregar_config(), estado_backup(), estado_backup()
    assert contagem == []

    ok, _ = config.atualizar_preco_base(85.0)
    assert ok and config.carregar_config()['preco_base'] == 85.0  # vale na hora
    assert estado_backup()[1].startswith('Dados salvos no banco. Última cópia')  # preço mudou a assinatura
    registrar_resultado_backup(True)
    df = database.carregar_pedidos()
    df.loc[0, 'Pagamento'] = 'PAGO'
    assert database.salvar_pedidos(df)
    assert 'Última cópia' in estado_backup()[1]  # gravação invalidou a assinatura em memória

    # Quem grava de fora (cópia agendada no GitHub) aparece depois do prazo.
    with psycopg.connect(banco.url(), autocommit=True) as conn:
        conn.execute("update app_meta set valor = '{\"preco_base\": 90.0}' where chave = 'config'")
    assert config.carregar_config()['preco_base'] == 85.0
    monkeypatch.setattr(banco, 'CACHE_META_SEGUNDOS', 0)
    assert config.carregar_config()['preco_base'] == 90.0


def test_baixar_do_sheets_nao_sobrescreve_banco_com_copia_igual(migrado, monkeypatch):
    import database, sheets
    from storage import copia_sheets_do_banco, registrar_resultado_backup
    monkeypatch.setattr(sheets, 'conectar_google_sheets', lambda: object())
    monkeypatch.setattr(sheets, 'obter_ou_criar_planilha', lambda c: pytest.fail('não deveria ler o Sheets'))
    registrar_resultado_backup(True)
    assert copia_sheets_do_banco()[0]
    ok, msg = sheets.sincronizar_com_sheets('receber')
    assert ok and 'nada foi alterado' in msg
    df = database.carregar_pedidos()
    df.loc[0, 'Pagamento'] = 'PAGO'
    assert database.salvar_pedidos(df)
    igual, data = copia_sheets_do_banco()
    assert not igual and data  # a tela avisa: alterações depois de <data> seriam perdidas
    registrar_resultado_backup(False, 'Sheets fora do ar')
    assert copia_sheets_do_banco() == (False, data)  # o Sheets ainda guarda a última cópia boa


def test_leitura_de_pedidos_e_clientes_e_uma_foto_so(migrado, monkeypatch):
    import banco
    modos = []
    original = banco.transacao

    def espiar(somente_leitura=False):
        modos.append(somente_leitura)
        return original(somente_leitura)
    monkeypatch.setattr(banco, 'transacao', espiar)
    banco.ler_pedidos(), banco.ler_clientes()
    assert modos == [True, True]  # repeatable read: linhas e revisão da mesma foto


def test_copia_no_sheets_nao_roda_duas_vezes_ao_mesmo_tempo(migrado, monkeypatch):
    import backup_sheets, banco, sheets
    token = banco.reservar_copia()
    assert token and banco.reservar_copia() is None
    falhas = []
    monkeypatch.setattr(sheets, 'registrar_resultado_backup', lambda *a, **k: falhas.append(a))
    monkeypatch.setattr(sheets, 'conectar_google_sheets', lambda: pytest.fail('não deveria copiar'))
    assert sheets.sincronizar_com_sheets('enviar') == (False, sheets.COPIA_EM_ANDAMENTO)
    assert falhas == []  # esperar a outra cópia não é falha de backup
    monkeypatch.setenv('GCP_SERVICE_ACCOUNT', '{}')
    banco.gravar_meta('backup_sheets', {'sucesso': False})
    assert backup_sheets.main() == 0  # o job agendado não acusa erro: o app está copiando
    banco.liberar_copia(token)
    outro = banco.reservar_copia()
    assert outro
    banco.liberar_copia(outro)
    assert banco.reservar_copia(segundos=-1)  # reserva vencida (quem copiava caiu) ...
    assert banco.reservar_copia()  # ... pode ser tomada


def test_notificador_registra_execucoes_no_banco(migrado, monkeypatch):
    import banco, notificador
    from storage import estado_notificador
    assert estado_notificador()[0] == 'warning'                     # nada registrado ainda

    monkeypatch.setenv('GITHUB_EVENT_NAME', 'workflow_dispatch')
    monkeypatch.setenv('AGENDADO', 'true')
    notificador.registrar_execucao(True, '📨 2 pedido(s) enviados', enviado=True)
    reg = banco.ler_meta('notificador')
    assert reg['sucesso'] and reg['agendada'] == reg['data'] == reg['ultimo_envio']
    assert estado_notificador()[0] == 'success'

    monkeypatch.delenv('AGENDADO')                                  # botão manual do GitHub
    monkeypatch.setattr(notificador, 'datetime', type('D', (), {
        'now': staticmethod(lambda tz=None: __import__('datetime').datetime(2030, 1, 1, 9, tzinfo=tz))}))
    notificador.registrar_execucao(True, '📭 Nenhum pedido', enviado=False)
    novo = banco.ler_meta('notificador')
    assert novo['data'] == '01/01/2030 09:00:00' and novo['manual']
    assert novo['agendada'] == reg['agendada'] and novo['ultimo_envio'] == reg['ultimo_envio']

    notificador.registrar_execucao(False, 'Erro: RuntimeError')
    assert estado_notificador()[0] == 'error'


def test_notificador_sem_banco_nao_registra_nem_falha(ambiente, monkeypatch):
    import notificador
    monkeypatch.setenv('SUPABASE_DB_URL', 'postgresql://ninguem:x@127.0.0.1:1/nada')
    notificador.registrar_execucao(True, 'ok')                      # banco fora do ar: só anota no log


def test_sql_do_agendador_roda_e_dispara_com_a_chave_do_vault(ambiente):
    """docs/agendador.sql com Vault, pg_net e pg_cron simulados (existem só no Supabase)."""
    import psycopg
    sql = (Path(__file__).resolve().parents[1] / 'docs' / 'agendador.sql').read_text(encoding='utf-8')
    assert 'ghp_' not in sql and 'github_pat_' not in sql           # nenhuma chave no arquivo
    sql = '\n'.join(l for l in sql.splitlines() if not l.startswith('create extension'))
    simulacao = """
    do $$ begin create role anon; exception when duplicate_object then null; end $$;
    do $$ begin create role authenticated; exception when duplicate_object then null; end $$;
    create schema vault;
    create table vault.decrypted_secrets(name text, decrypted_secret text);
    insert into vault.decrypted_secrets values ('github_disparo', 'chave-de-teste');
    create schema net;
    create table net.chamadas(id bigserial, url text, body jsonb, headers jsonb, timeout int);
    create table net._http_response(id bigint, status_code int, error_msg text, headers jsonb);
    create function net.http_post(url text, body jsonb, headers jsonb, timeout_milliseconds int)
      returns bigint language sql as
      'insert into net.chamadas (url, body, headers, timeout) values (url, body, headers, timeout_milliseconds)
       returning id';
    create table app_meta (chave text primary key, valor jsonb not null);
    create schema cron;
    create table cron.job(jobname text primary key, schedule text, command text, active bool default true);
    create function cron.schedule(n text, s text, c text) returns bigint language sql as
      'insert into cron.job(jobname, schedule, command) values (n, s, c)
         on conflict (jobname) do update set schedule = excluded.schedule, command = excluded.command
       returning 1::bigint';
    """
    with psycopg.connect(novo_banco(), autocommit=True) as conn:
        conn.execute(simulacao)
        conn.execute(sql)
        conn.execute(sql)                                            # rodar de novo não duplica
        jobs = conn.execute("select jobname, schedule from cron.job order by 1").fetchall()
        assert jobs == [('caruru-copia-sheets', '23 * * * *'), ('caruru-registro', '*/15 * * * *'),
                        ('caruru-telegram', '5 7-15 * * *')]
        conn.execute("select agendador.disparar('notificar_pedidos.yml')")
        url, body, headers, _ = conn.execute("select url, body, headers, timeout from net.chamadas").fetchone()
        assert url == 'https://api.github.com/repos/radbrse/caruru/actions/workflows/notificar_pedidos.yml/dispatches'
        assert body == {'ref': 'main', 'inputs': {'agendado': 'true'}}
        assert headers['Authorization'] == 'Bearer chave-de-teste' and headers['User-Agent']
        conn.execute("delete from vault.decrypted_secrets")
        with pytest.raises(psycopg.errors.RaiseException, match='github_disparo'):
            conn.execute("select agendador.disparar('backup_sheets.yml')")


def _notificador_no_banco(monkeypatch, pedido, envio=None):
    import notificador
    monkeypatch.setenv('GITHUB_EVENT_NAME', 'workflow_dispatch')
    monkeypatch.setenv('AGENDADO', 'true')
    monkeypatch.setattr(notificador, 'validar_secrets', lambda: ('FAKE', 'FAKE', 'FAKE'))
    monkeypatch.setattr(notificador, 'conectar_sheets', lambda c: object())
    monkeypatch.setattr(notificador, 'obter_hora_notificacao', lambda c: 0)
    monkeypatch.setattr(notificador, 'carregar_pedidos_do_banco', lambda *a: [pedido])
    monkeypatch.setattr(notificador, 'obter_ultima_data_envio', lambda c: None)   # Sheets fora do ar
    monkeypatch.setattr(notificador, 'salvar_ultima_data_envio', lambda *a: None)
    enviados = []
    def enviar(*a):
        enviados.append(a)
        if envio:
            envio()
        return {'result': {'message_id': 7}}
    monkeypatch.setattr(notificador, 'enviar_telegram', enviar)
    return notificador, enviados


def test_envio_diario_controlado_pelo_banco_mesmo_com_sheets_fora(migrado, monkeypatch):
    import banco
    notificador, enviados = _notificador_no_banco(monkeypatch, migrado[1])
    notificador.executar()
    assert len(enviados) == 1 and banco.estado_envio_telegram()['estado'] == 'enviado'
    notificador.executar()                                     # próxima hora: Sheets ilegível, mas o banco sabe
    assert len(enviados) == 1
    assert banco.ler_meta('notificador')['sucesso']


def test_envio_incerto_nao_e_repetido_sozinho(migrado, monkeypatch, capsys):
    import banco
    from telegram_envio import EnvioTelegramParcial
    def sem_resposta():
        raise EnvioTelegramParcial('0/1 partes confirmadas.', confirmadas=0, incerto=True)
    notificador, enviados = _notificador_no_banco(monkeypatch, migrado[1], envio=sem_resposta)
    with pytest.raises(SystemExit):
        notificador.executar()
    assert banco.estado_envio_telegram()['estado'] == 'incerto'
    notificador, enviados = _notificador_no_banco(monkeypatch, migrado[1])
    with pytest.raises(SystemExit):
        notificador.executar()
    assert enviados == [] and 'não confirmou' in capsys.readouterr().out
    reg = banco.ler_meta('notificador')
    assert not reg['sucesso'] and 'Confira o Telegram' in reg['resultado']


def test_envio_recusado_tenta_de_novo_na_proxima_hora(migrado, monkeypatch):
    import banco
    from telegram_envio import EnvioTelegramParcial
    def recusado():
        raise EnvioTelegramParcial('0/1 partes confirmadas.', confirmadas=0, incerto=False)
    notificador, _ = _notificador_no_banco(monkeypatch, migrado[1], envio=recusado)
    with pytest.raises(SystemExit):
        notificador.executar()
    assert banco.estado_envio_telegram()['estado'] == 'falhou'
    notificador, enviados = _notificador_no_banco(monkeypatch, migrado[1])
    notificador.executar()
    assert len(enviados) == 1 and banco.estado_envio_telegram()['estado'] == 'enviado'


def test_duas_execucoes_ao_mesmo_tempo_reservam_uma_vez(migrado):
    import banco
    assert banco.reservar_envio_telegram('2026-12-18', 'agora')[0] == 'reservado'
    situacao, valor = banco.reservar_envio_telegram('2026-12-18', 'depois')
    assert situacao == 'incerto' and valor['desde'] == 'agora'
    assert banco.reservar_envio_telegram('2026-12-19', 'amanhã')[0] == 'reservado'


def test_agendador_registra_resposta_e_vencimento_da_chave_sem_segredo(ambiente):
    """agendador.registrar() resume disparos e respostas do GitHub em app_meta.agendador."""
    import psycopg
    from storage import _estado_agendador
    sql = (Path(__file__).resolve().parents[1] / 'docs' / 'agendador.sql').read_text(encoding='utf-8')
    sql = '\n'.join(l for l in sql.splitlines() if not l.startswith('create extension'))
    simulacao = """
    do $$ begin create role anon; exception when duplicate_object then null; end $$;
    do $$ begin create role authenticated; exception when duplicate_object then null; end $$;
    create schema vault;
    create table vault.decrypted_secrets(name text, decrypted_secret text);
    insert into vault.decrypted_secrets values ('github_disparo', 'chave-secreta-xyz');
    create schema net;
    create sequence net.ids;
    create table net._http_response(id bigint, status_code int, error_msg text, headers jsonb);
    create function net.http_post(url text, body jsonb, headers jsonb, timeout_milliseconds int)
      returns bigint language sql as 'select nextval(''net.ids'')';
    create schema cron;
    create table cron.job(jobname text primary key, schedule text, command text, active bool default true);
    create function cron.schedule(n text, s text, c text) returns bigint language sql as
      'insert into cron.job(jobname, schedule, command) values (n, s, c)
         on conflict (jobname) do update set schedule = excluded.schedule returning 1::bigint';
    create table app_meta (chave text primary key, valor jsonb not null);
    """
    with psycopg.connect(novo_banco(), autocommit=True) as conn:
        conn.execute(simulacao)
        conn.execute(sql)
        conn.execute("select agendador.disparar('backup_sheets.yml')")         # id 1: GitHub aceitou
        conn.execute("select agendador.disparar('notificar_pedidos.yml')")     # id 2: chave recusada
        conn.execute("""insert into net._http_response values
            (1, 204, null, '{"GitHub-Authentication-Token-Expiration": "2099-12-17 10:00:00 UTC"}'),
            (2, 401, null, '{}')""")
        conn.execute("select agendador.registrar()")
        resumo = conn.execute("select valor from app_meta where chave = 'agendador'").fetchone()[0]
    assert 'chave-secreta-xyz' not in str(resumo)
    assert resumo['backup_sheets.yml']['status'] == 204 and resumo['notificar_pedidos.yml']['status'] == 401
    assert resumo['chave_expira'] == '2099-12-17 10:00:00 UTC'
    niveis = dict((m.split(':')[0], n) for n, m in _estado_agendador(resumo))
    assert niveis['Cópia no Sheets'] == 'success' and niveis['Telegram'] == 'error'
    assert any('válida até 17/12/2099' in m for _, m in _estado_agendador(resumo))


def test_lixeira_entra_na_mesma_transacao_da_exclusao(migrado):
    import banco, database
    df = database.carregar_pedidos()
    velho = df.copy()
    outro = df.copy()                                    # outro aparelho grava antes
    outro.loc[0, 'Observacoes'] = 'mudou'
    assert database.salvar_pedidos(outro)
    sai = velho['ID_Pedido'] == 1
    assert not database.salvar_pedidos(velho[~sai], lixeira=velho[sai], motivo='teste')   # revisão velha
    assert database.listar_lixeira() == []               # nada foi para a lixeira
    assert list(database.carregar_pedidos().ID_Pedido) == [1]
    assert banco.listar_lixeira() == []


def test_lixeira_no_banco_esquece_depois_de_30_dias(migrado):
    import banco, database
    df = database.carregar_pedidos()
    sai = df['ID_Pedido'] == 1
    assert database.salvar_pedidos(df[~sai], lixeira=df[sai], motivo='teste')
    assert len(database.listar_lixeira()) == 1
    with banco.transacao() as cur:
        cur.execute("update pedidos_lixeira set excluido_em = now() - interval '31 days'")
    assert database.listar_lixeira() == []
