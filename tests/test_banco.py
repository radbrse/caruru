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
