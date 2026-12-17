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


_WORKFLOWS = {'notificar_pedidos.yml': ('Telegram', 26), 'backup_sheets.yml': ('Cópia no Sheets', 2)}
AVISO_CHAVE_DIAS = (30, 15, 7)


def estado_agendador():
    """Modo banco: lista de (nível, mensagem) sobre o agendador do Supabase.

    Lê app_meta.agendador, que o próprio Supabase grava a cada 15 min
    (docs/agendador.sql): último disparo de cada workflow, resposta do GitHub e
    vencimento da chave. Sem consulta extra: vem da memória de app_meta.
    """
    import banco
    if not banco.ativo():
        return [('info', 'Disponível com o banco (Supabase) ativo.')]
    return _estado_agendador(banco.ler_meta('agendador'))


def _quando(texto):
    from datetime import datetime, timezone
    try:
        momento = datetime.fromisoformat(str(texto).replace(' UTC', '+00:00').replace('Z', '+00:00'))
    except ValueError:
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


def _estado_agendador(resumo):
    from config import agora_brasil, FUSO_BRASIL
    if not resumo:
        return [('warning', 'Agendador do Supabase sem registro. Rode a versão atual de docs/agendador.sql '
                            'no SQL Editor do Supabase (passo 3 de docs/AGENDADOR.md).')]
    agora = agora_brasil()

    def fmt(momento):
        return momento.astimezone(FUSO_BRASIL).strftime('%d/%m %H:%M')

    saida = []
    registrado = _quando(resumo.get('registrado_em'))
    if registrado is None or (agora - registrado).total_seconds() > 3600:
        saida.append(('warning', 'O agendador do Supabase parou de registrar'
                      + (f' (último registro {fmt(registrado)}).' if registrado else '.')))
    for workflow, (nome, horas) in _WORKFLOWS.items():
        info = resumo.get(workflow) or {}
        disparo = _quando(info.get('disparo'))
        if disparo is None:
            saida.append(('warning', f'{nome}: nenhum disparo do agendador registrado.'))
            continue
        if (agora - disparo).total_seconds() > horas * 3600:
            saida.append(('warning', f'{nome}: o agendador não dispara desde {fmt(disparo)}.'))
        elif info.get('status') not in (None, 204):
            dica = {401: 'chave errada ou vencida', 403: 'chave sem permissão', 404: 'chave sem acesso ao repositório',
                    422: 'workflow sem o campo agendado'}.get(info.get('status'), 'veja docs/AGENDADOR.md')
            saida.append(('error', f"{nome}: o GitHub recusou o disparo de {fmt(_quando(info.get('resposta_em')) or disparo)} "
                                   f"(código {info.get('status')}: {dica})."))
        elif info.get('status') is None and info.get('erro'):
            saida.append(('error', f'{nome}: o disparo de {fmt(disparo)} não chegou ao GitHub.'))
        else:
            saida.append(('success', f'{nome}: último disparo {fmt(disparo)}.'))
    expira = _quando(resumo.get('chave_expira')) if resumo.get('chave_expira') else None
    if expira is not None:
        dias = (expira - agora).total_seconds() / 86400
        data = expira.astimezone(FUSO_BRASIL).strftime('%d/%m/%Y')
        if dias <= 0:
            saida.append(('error', f'A chave do GitHub venceu em {data}. Crie outra e troque no Vault '
                                   '(docs/AGENDADOR.md → Trocar a chave).'))
        elif dias <= AVISO_CHAVE_DIAS[-1]:
            saida.append(('error', f'A chave do GitHub vence em {data} ({int(dias) + 1} dia(s)). Troque já.'))
        elif dias <= AVISO_CHAVE_DIAS[0]:
            saida.append(('warning', f'A chave do GitHub vence em {data} ({int(dias) + 1} dias). '
                                     'Crie outra e troque no Vault.'))
        else:
            saida.append(('success', f'Chave do GitHub válida até {data}.'))
    return saida


def alertas_agendador():
    """Só os problemas, para a lateral (vazia quando está tudo certo)."""
    return [a for a in estado_agendador() if a[0] in ('warning', 'error')]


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
