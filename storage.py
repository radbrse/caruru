"""Serialização entre sessões/processos e revisões dos arquivos locais."""
import hashlib
import json
import os
from functools import lru_cache, wraps
from pathlib import Path

from filelock import FileLock


@lru_cache(maxsize=8)
def _lock(diretorio):
    # Uma instância por diretório; reentrante na mesma thread.
    return FileLock(str(Path(diretorio) / '.caruru-transacao.lock'), timeout=60)


def transacao_dados():
    return _lock(str(Path.cwd().resolve()))


def transacional(func):
    @wraps(func)
    def wrapped(*args, **kwargs):
        with transacao_dados():
            return func(*args, **kwargs)
    return wrapped


def revisao(arquivo):
    path = Path(arquivo)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def com_revisao(df, arquivo):
    df.attrs['revisao_arquivo'] = revisao(arquivo)
    return df


def conferir_revisao(df, arquivo, substituir=False):
    if substituir:
        return
    atual = revisao(arquivo)
    if (('revisao_arquivo' in df.attrs and df.attrs['revisao_arquivo'] != atual)
            or (atual is not None and 'revisao_arquivo' not in df.attrs)):
        raise ValueError('Os dados mudaram em outra sessão. Recarregue os dados e repita a alteração.')


def escrever_json(arquivo, dados):
    temp = str(arquivo) + '.tmp'
    with open(temp, 'w', encoding='utf-8') as handle:
        json.dump(dados, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, arquivo)


@transacional
def assinatura_dados():
    import banco
    if banco.ativo():
        return banco.assinatura()
    from config import ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES, ARQUIVO_CONFIG
    partes = [revisao(p) for p in (ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES, ARQUIVO_CONFIG, '.config-recuperar')]
    return hashlib.sha256(json.dumps(partes).encode()).hexdigest()


@transacional
def registrar_resultado_backup(sucesso, erro=None, assinatura=None):
    """assinatura: a da cópia enviada (lida junto com os dados); sem ela, a atual."""
    import banco
    from config import agora_brasil
    estado = {
        'sucesso': bool(sucesso),
        'assinatura': (assinatura or assinatura_dados()) if sucesso else None,
        'data': agora_brasil().strftime('%d/%m/%Y %H:%M:%S'), 'erro': erro,
    }
    if banco.ativo():
        anterior = banco.ler_meta('backup_sheets') or {}
        if not sucesso and anterior.get('sucesso'):
            # Guarda quando foi a última cópia boa, para o aviso dizer há quanto tempo.
            estado['ultima_ok'] = anterior.get('data')
        elif not sucesso:
            estado['ultima_ok'] = anterior.get('ultima_ok')
        banco.gravar_meta('backup_sheets', estado)
        return
    escrever_json('.backup-confirmado.json', estado)


@transacional
def estado_backup(habilitado=True):
    import banco
    if banco.ativo():
        return _estado_backup_banco(banco.ler_meta('backup_sheets'), banco.assinatura())
    if not habilitado:
        return 'warning', 'Backup automático desativado. Faça um backup manual.'
    try:
        estado = json.loads(Path('.backup-confirmado.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 'warning', 'Backup ainda não confirmado nesta execução.'
    if not estado.get('sucesso'):
        return 'error', 'Falha no último backup. Consulte o diagnóstico e tente novamente.'
    if estado.get('assinatura') != assinatura_dados():
        return 'warning', 'Há alterações locais aguardando confirmação de backup.'
    return 'success', f"Backup confirmado em {estado['data']}."


def estado_notificador():
    """Modo banco: (nível, mensagem) do aviso automático no Telegram; None no modo arquivo.

    Lê app_meta.notificador, gravado pelo notificador a cada execução (memória do
    banco, sem consulta extra). Serve para perceber quando o agendamento parou.
    """
    import banco
    if not banco.ativo():
        return None
    return _estado_notificador(banco.ler_meta('notificador'))


def _estado_notificador(estado, horas_tolerancia=26):
    from datetime import datetime
    from config import agora_brasil, FUSO_BRASIL
    if not estado:
        return 'warning', 'Aviso do Telegram: nenhuma execução automática registrada ainda.'
    if not estado.get('sucesso'):
        return 'error', f"Aviso do Telegram falhou em {estado.get('data', '?')}: {estado.get('resultado', '')}"
    agendada = estado.get('agendada')
    try:
        momento = datetime.strptime(agendada, '%d/%m/%Y %H:%M:%S').replace(tzinfo=FUSO_BRASIL)
        parado = (agora_brasil() - momento).total_seconds() > horas_tolerancia * 3600
    except (TypeError, ValueError):
        parado = True
    if parado:
        return 'warning', (f"Aviso do Telegram sem rodar sozinho desde {agendada}." if agendada
                           else 'Aviso do Telegram: nenhuma execução automática registrada ainda.')
    envio = estado.get('ultimo_envio')
    return 'success', (f"Aviso do Telegram verificado em {agendada}."
                       + (f" Último envio: {envio}." if envio else ''))


def copia_sheets_do_banco():
    """Modo banco: (igual_ao_banco, data) da cópia que está no Sheets.

    Se a última tentativa falhou, o Sheets ainda guarda a última cópia boa.
    """
    import banco
    estado = banco.ler_meta('backup_sheets') or {}
    if estado.get('sucesso'):
        return estado.get('assinatura') == banco.assinatura(), estado.get('data')
    return False, estado.get('ultima_ok')


def _estado_backup_banco(estado, assinatura_atual, horas_tolerancia=3):
    """No modo banco os dados já estão salvos; o aviso fala só da cópia no Sheets."""
    from datetime import datetime
    from config import agora_brasil, FUSO_BRASIL
    if not estado:
        return 'warning', 'Dados salvos no banco. Cópia no Sheets ainda não feita.'
    if not estado.get('sucesso'):
        quando = f" Última cópia boa: {estado['ultima_ok']}." if estado.get('ultima_ok') else ''
        return 'error', f'Dados salvos no banco, mas a cópia no Sheets falhou.{quando} Consulte o diagnóstico.'
    if estado.get('assinatura') == assinatura_atual:
        return 'success', f"Dados salvos no banco. Cópia no Sheets em {estado['data']}."
    try:
        momento = datetime.strptime(estado['data'], '%d/%m/%Y %H:%M:%S').replace(tzinfo=FUSO_BRASIL)
        atrasada = (agora_brasil() - momento).total_seconds() > horas_tolerancia * 3600
    except (KeyError, ValueError):
        atrasada = True
    if atrasada:
        return 'warning', f"Dados salvos no banco. Cópia no Sheets atrasada (última em {estado.get('data', '?')})."
    return 'success', f"Dados salvos no banco. Última cópia no Sheets em {estado['data']}."
