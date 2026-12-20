"""
Operações de banco de dados (CSV): file locking, backup, carregar/salvar.
"""

import os
import shutil
from integridade import validar_pedidos, registrar_tabela, meta_local, atualizar_meta
import time as time_module
import pandas as pd
from datetime import datetime, time
from contextlib import contextmanager

from config import (
    logger, FUSO_BRASIL, agora_brasil,
    ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES, ARQUIVO_HISTORICO,
    MAX_BACKUP_FILES, OPCOES_STATUS, OPCOES_PAGAMENTO,
    COLUNAS_PEDIDOS, COLUNAS_PEDIDOS_OBRIGATORIAS, COLUNAS_PEDIDOS_OPCIONAIS_DEFAULTS
)
from utils import validar_hora
from storage import transacional, transacao_dados, com_revisao, conferir_revisao
import banco


@transacional
def exportar_backup_zip():
    import io
    import json
    import zipfile
    from config import carregar_config
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('pedidos.csv', carregar_pedidos().to_csv(index=False))
        z.writestr('clientes.csv', carregar_clientes().to_csv(index=False))
        z.writestr('config.json', json.dumps(carregar_config(), ensure_ascii=False))
        historico = carregar_historico()
        if not historico.empty:
            z.writestr('historico.csv', historico.to_csv(index=False))
    return buffer.getvalue()


@transacional
def restaurar_conjunto(df_pedidos, df_clientes, config):
    """Valida tudo primeiro e desfaz o conjunto se qualquer gravação falhar."""
    from pathlib import Path
    from config import ARQUIVO_CONFIG, salvar_config, validar_config
    arquivos = [ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES, ARQUIVO_CONFIG, '.caruru-integridade.json']
    try:
        config = validar_config(config)
        if not set(COLUNAS_PEDIDOS_OBRIGATORIAS).issubset(df_pedidos.columns):
            raise ValueError('Cabeçalho de pedidos incompleto')
        if not {'Nome', 'Contato', 'Observacoes'}.issubset(df_clientes.columns):
            raise ValueError('Cabeçalho de clientes incompleto')
        df_pedidos = validar_pedidos(df_pedidos)
        if banco.ativo():
            banco.restaurar_conjunto(_serializar_pedidos(df_pedidos).to_dict('records'),
                                     df_clientes[['Nome', 'Contato', 'Observacoes']].fillna('').to_dict('records'),
                                     config)
            return True, 'Pedidos, clientes e preço restaurados em conjunto.'
        anteriores = {p: Path(p).read_bytes() if Path(p).exists() else None for p in arquivos}
        for p in arquivos:
            criar_backup_com_timestamp(p)
        try:
            if not salvar_pedidos(df_pedidos, substituir=True):
                raise OSError('Falha ao salvar pedidos')
            if not salvar_clientes(df_clientes, substituir=True):
                raise OSError('Falha ao salvar clientes')
            if not salvar_config(config):
                raise OSError('Falha ao salvar preço base')
            Path('.config-recuperar').unlink(missing_ok=True)
        except Exception:
            for arquivo, conteudo in anteriores.items():
                if conteudo is None:
                    Path(arquivo).unlink(missing_ok=True)
                else:
                    temp = Path(arquivo + '.rollback.tmp')
                    temp.write_bytes(conteudo)
                    os.replace(temp, arquivo)
            raise
        return True, 'Pedidos, clientes e preço restaurados em conjunto.'
    except Exception as e:
        logger.error(f'Restauração não concluída: {e}', exc_info=True)
        return False, f'Restauração não concluída: {e}. Confira os backups antes de tentar novamente.'

# ==============================================================================
# FILE LOCKING
# ==============================================================================
@contextmanager
def file_lock(filepath, timeout=60):
    """Uma trava reentrante cobre todos os arquivos e transações compostas."""
    with transacao_dados().acquire(timeout=timeout):
        yield

# ==============================================================================
# BACKUPS
# ==============================================================================
def limpar_backups_antigos(arquivo_base):
    """Remove backups antigos mantendo apenas os MAX_BACKUP_FILES mais recentes."""
    try:
        pasta = os.path.dirname(arquivo_base) or "."
        nome_base = os.path.basename(arquivo_base)
        backups = [
            os.path.join(pasta, f) for f in os.listdir(pasta)
            if f.startswith(nome_base) and f.endswith(".bak")
        ]

        if len(backups) > MAX_BACKUP_FILES:
            backups.sort(key=lambda x: os.path.getmtime(x))
            for backup in backups[:-MAX_BACKUP_FILES]:
                os.remove(backup)
                logger.info(f"Backup antigo removido: {backup}")

    except Exception as e:
        logger.error(f"Erro ao limpar backups: {e}")

def criar_backup_com_timestamp(arquivo):
    """Cria backup com timestamp."""
    if os.path.exists(arquivo):
        timestamp = agora_brasil().strftime("%Y%m%d_%H%M%S_%f")
        backup = f"{arquivo}.{timestamp}.bak"
        shutil.copy(arquivo, backup)
        logger.info(f"Backup criado: {backup}")
        limpar_backups_antigos(arquivo)
        return backup
    return None

def listar_backups():
    """Lista todos os backups disponíveis."""
    try:
        backups = []
        pasta = "."

        for arquivo in os.listdir(pasta):
            if ".bak" in arquivo:
                caminho = os.path.join(pasta, arquivo)
                stats = os.stat(caminho)

                if arquivo.count('.') >= 2:
                    partes = arquivo.split('.')
                    origem = '.'.join(partes[:-2])
                else:
                    origem = arquivo.replace('.bak', '')

                backups.append({
                    'Arquivo': arquivo,
                    'Origem': origem,
                    'Data/Hora': datetime.fromtimestamp(stats.st_mtime, FUSO_BRASIL),
                    'Tamanho_KB': stats.st_size / 1024,
                    'Caminho': caminho
                })

        if backups:
            df = pd.DataFrame(backups)
            df = df.sort_values('Data/Hora', ascending=False)
            return df
        else:
            return pd.DataFrame(columns=['Arquivo', 'Origem', 'Data/Hora', 'Tamanho_KB', 'Caminho'])

    except Exception as e:
        logger.error(f"Erro ao listar backups: {e}", exc_info=True)
        return pd.DataFrame(columns=['Arquivo', 'Origem', 'Data/Hora', 'Tamanho_KB', 'Caminho'])

@transacional
def restaurar_backup(arquivo_backup, arquivo_destino):
    """Restaura um backup específico."""
    try:
        if not os.path.exists(arquivo_backup):
            logger.error(f"Backup não encontrado: {arquivo_backup}")
            return False, f"❌ Backup não encontrado: {arquivo_backup}"

        if os.path.exists(arquivo_destino):
            backup_seguranca = criar_backup_com_timestamp(arquivo_destino)
            logger.info(f"Backup de segurança criado: {backup_seguranca}")

        with file_lock(arquivo_destino):
            shutil.copy(arquivo_backup, arquivo_destino)
            logger.info(f"Backup restaurado: {arquivo_backup} -> {arquivo_destino}")

        return True, "✅ Backup restaurado com sucesso!"

    except Exception as e:
        logger.error(f"Erro ao restaurar backup: {e}", exc_info=True)
        return False, f"❌ Erro ao restaurar backup: {e}"

def limpar_backups_por_data(dias):
    """Remove backups com mais de X dias."""
    try:
        pasta = "."
        removidos = 0
        agora = time_module.time()
        limite_segundos = dias * 24 * 60 * 60

        for arquivo in os.listdir(pasta):
            if ".bak" in arquivo:
                caminho = os.path.join(pasta, arquivo)
                idade = agora - os.path.getmtime(caminho)

                if idade > limite_segundos:
                    os.remove(caminho)
                    removidos += 1
                    logger.info(f"Backup antigo removido: {arquivo}")

        return True, f"✅ {removidos} backup(s) removido(s)"

    except Exception as e:
        logger.error(f"Erro ao limpar backups por data: {e}", exc_info=True)
        return False, f"❌ Erro: {e}"

@transacional
def importar_csv_externo(arquivo_upload, destino):
    """Importa CSV externo para um dos arquivos do sistema."""
    try:
        destinos_validos = {
            'Pedidos': ARQUIVO_PEDIDOS,
            'Clientes': ARQUIVO_CLIENTES,
            'Histórico': ARQUIVO_HISTORICO
        }

        if destino not in destinos_validos:
            return False, f"❌ Destino inválido: {destino}", None

        arquivo_destino = destinos_validos[destino]

        # Limite de tamanho do upload: 5 MB e 10.000 linhas
        MAX_BYTES = 5 * 1024 * 1024
        MAX_LINHAS = 10_000
        try:
            tamanho = getattr(arquivo_upload, 'size', None)
            if tamanho is not None and tamanho > MAX_BYTES:
                return False, f"❌ Arquivo muito grande ({tamanho/1024/1024:.1f} MB). Limite: 5 MB.", None
        except Exception:
            pass

        df_novo = pd.read_csv(arquivo_upload, dtype=str, keep_default_na=False)
        if len(df_novo) > MAX_LINHAS:
            return False, f"❌ CSV com {len(df_novo):,} linhas excede o limite de {MAX_LINHAS:,}.", None

        # Schema de pedidos vem do config (fonte única) para não dessincronizar
        # com load/save — evita que a importação descarte colunas que o app grava.
        schemas_obrigatorios = {
            'Pedidos': COLUNAS_PEDIDOS_OBRIGATORIAS,
            'Clientes': ["Nome", "Contato", "Observacoes"],
            'Histórico': ["Timestamp", "Tipo", "ID_Pedido", "Campo", "Valor_Antigo", "Valor_Novo"]
        }

        # Colunas opcionais (retrocompatibilidade) e defaults ao faltarem
        schemas_opcionais_defaults = {
            'Pedidos': COLUNAS_PEDIDOS_OPCIONAIS_DEFAULTS,
        }
        # Ordem canônica final por destino (preserva todas as colunas conhecidas)
        ordem_canonica = {
            'Pedidos': COLUNAS_PEDIDOS,
        }

        colunas_esperadas = schemas_obrigatorios[destino]
        colunas_recebidas = df_novo.columns.tolist()

        colunas_faltantes = set(colunas_esperadas) - set(colunas_recebidas)
        if colunas_faltantes:
            return False, f"❌ Colunas obrigatórias faltando: {', '.join(sorted(colunas_faltantes))}", None

        # Adicionar colunas opcionais que faltarem, com seus defaults
        if destino in schemas_opcionais_defaults:
            for col_opcional, default in schemas_opcionais_defaults[destino].items():
                if col_opcional not in df_novo.columns:
                    df_novo[col_opcional] = default
                    logger.info(f"Coluna opcional '{col_opcional}' adicionada automaticamente")

        # Montar lista completa de colunas na ordem canônica (preserva Entrada/Vegano/Delivery)
        if destino in ordem_canonica:
            todas_colunas = list(ordem_canonica[destino])
        else:
            todas_colunas = list(colunas_esperadas)

        colunas_extras = set(colunas_recebidas) - set(todas_colunas)
        if colunas_extras:
            logger.warning(f"Colunas extras detectadas no CSV (serão ignoradas): {', '.join(sorted(colunas_extras))}")

        df_novo = df_novo[todas_colunas]
        if destino == 'Pedidos':
            df_novo = validar_pedidos(df_novo)

        if banco.ativo():
            if destino == 'Pedidos':
                banco.gravar_pedidos(_serializar_pedidos(df_novo).to_dict('records'), None)
            elif destino == 'Clientes':
                banco.gravar_clientes(df_novo.to_dict('records'), None)
            else:
                banco.substituir_historico(df_novo.to_dict('records'))
            logger.info(f"CSV importado no banco: {destino} ({len(df_novo)} registros)")
            registrar_alteracao("IMPORTAR", 0, destino, "Importação externa", f"{len(df_novo)} registros")
            return True, f"✅ {len(df_novo)} registros importados com sucesso!", df_novo

        if os.path.exists(arquivo_destino):
            backup = criar_backup_com_timestamp(arquivo_destino)
            logger.info(f"Backup criado antes da importação: {backup}")

        with file_lock(arquivo_destino):
            temp_file = f"{arquivo_destino}.tmp"
            df_novo.to_csv(temp_file, index=False)
            shutil.move(temp_file, arquivo_destino)

        if destino in ("Pedidos", "Clientes"):
            registrar_tabela(arquivo_destino, df_novo)
        logger.info(f"CSV importado: {destino} ({len(df_novo)} registros)")

        registrar_alteracao(
            "IMPORTAR", 0, destino,
            "Importação externa",
            f"{len(df_novo)} registros"
        )

        return True, f"✅ {len(df_novo)} registros importados com sucesso!", df_novo

    except Exception as e:
        logger.error(f"Erro ao importar CSV: {e}", exc_info=True)
        return False, f"❌ Erro ao importar: {e}", None

# ==============================================================================
# CARREGAR / SALVAR DADOS
# ==============================================================================
@transacional
def carregar_clientes():
    """Carrega clientes e a revisão do disco, sob a trava compartilhada."""
    colunas = ["Nome", "Contato", "Observacoes"]

    if banco.ativo():
        try:
            linhas, rev = banco.ler_clientes()
        except Exception as e:
            logger.error(f"Erro ao carregar clientes do banco: {e}", exc_info=True)
            raise RuntimeError(f"Falha ao ler clientes ({e}); gravação interrompida para preservar os dados.") from e
        df = pd.DataFrame(linhas, columns=colunas).fillna("")
        df.attrs['revisao_arquivo'] = rev
        return df

    if not os.path.exists(ARQUIVO_CLIENTES):
        logger.info("Arquivo de clientes não existe, criando novo DataFrame")
        return com_revisao(pd.DataFrame(columns=colunas), ARQUIVO_CLIENTES)

    try:
        df = pd.read_csv(ARQUIVO_CLIENTES, dtype=str)

        df = df.fillna("")

        for c in colunas:
            if c not in df.columns:
                df[c] = ""
                logger.warning(f"Coluna {c} não encontrada, adicionando")

        df["Contato"] = df["Contato"].str.replace(".0", "", regex=False)

        logger.info(f"Clientes carregados: {len(df)} registros")
        return com_revisao(df[colunas], ARQUIVO_CLIENTES)

    except Exception as e:
        logger.error(f"Erro ao carregar clientes: {e}", exc_info=True)
        # O motivo (ex.: "Linha 2: data ausente") vai na mensagem: é o que a tela mostra.
        raise RuntimeError(f"Falha ao ler clientes ({e}); gravação interrompida para preservar os dados.") from e

@transacional
def carregar_pedidos():
    """Carrega pedidos e a revisão do disco, sob a trava compartilhada."""
    colunas_padrao = list(COLUNAS_PEDIDOS)

    if banco.ativo():
        try:
            linhas, rev = banco.ler_pedidos()
            df = pd.DataFrame(linhas, columns=colunas_padrao)
            if len(df):
                df = _normalizar_pedidos(validar_pedidos(df))
        except Exception as e:
            logger.error(f"Erro ao carregar pedidos do banco: {e}", exc_info=True)
            raise RuntimeError(f"Falha ao ler pedidos ({e}); gravação interrompida para preservar os dados.") from e
        df.attrs['revisao_arquivo'] = rev
        return df

    if not os.path.exists(ARQUIVO_PEDIDOS):
        logger.info("Arquivo de pedidos não existe, criando novo DataFrame")
        return com_revisao(pd.DataFrame(columns=colunas_padrao), ARQUIVO_PEDIDOS)

    try:
        df = _normalizar_pedidos(validar_pedidos(pd.read_csv(ARQUIVO_PEDIDOS, dtype={'Contato': str}, keep_default_na=False)))
        return com_revisao(df, ARQUIVO_PEDIDOS)
    except Exception as e:
        logger.error(f"Erro ao carregar pedidos: {e}", exc_info=True)
        # O motivo (ex.: "Linha 2: data ausente") vai na mensagem: é o que a tela mostra.
        raise RuntimeError(f"Falha ao ler pedidos ({e}); gravação interrompida para preservar os dados.") from e


def revisao_atual(tabela):
    """Revisão atual da base ('pedidos' ou 'clientes') sem ler a tabela inteira."""
    if banco.ativo():
        return banco.revisoes()[tabela]
    from storage import revisao
    return revisao(ARQUIVO_PEDIDOS if tabela == 'pedidos' else ARQUIVO_CLIENTES)


def _normalizar_pedidos(df):
    """Tipos e valores padrão comuns ao CSV e ao banco (entrada já validada)."""
    colunas_padrao = list(COLUNAS_PEDIDOS)
    logger.info(f"📊 Dados carregados: {len(df)} pedidos, colunas: {list(df.columns)}")

    for c in colunas_padrao:
        if c not in df.columns:
            df[c] = None
            logger.warning(f"⚠️ Coluna '{c}' não encontrada, adicionando como None")


    df["Hora"] = df["Hora"].apply(lambda x: validar_hora(x)[0])
    df["Hora_Entrega"] = df["Hora_Entrega"].apply(lambda x: validar_hora(x)[0] if pd.notna(x) and str(x).strip() else None)

    for col in ["Caruru", "Bobo", "Desconto", "Valor", "Entrada"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    df['ID_Pedido'] = pd.to_numeric(df['ID_Pedido']).astype(int)

    mapa = {
        "Pendente": "🔴 Pendente",
        "Em Produção": "🟡 Em Produção",
        "Entregue": "✅ Entregue",
        "Cancelado": "🚫 Cancelado"
    }
    df['Status'] = df['Status'].replace(mapa)

    invalid_status = ~df['Status'].isin(OPCOES_STATUS)
    if invalid_status.any():
        logger.warning(f"{invalid_status.sum()} pedidos com status inválido, ajustando")
        df.loc[invalid_status, 'Status'] = "🔴 Pendente"

    for c in ["Cliente", "Status", "Pagamento", "Observacoes"]:
        df[c] = df[c].fillna("").astype(str)

    df["Contato"] = df["Contato"].fillna("").astype(str).str.replace(".0", "", regex=False)

    df["Extra"] = df["Extra"].apply(
        lambda x: str(x).strip().lower() in ('true', '1') if pd.notna(x) and str(x).strip() not in ('', 'nan') else False
    )
    df["Vegano"] = df["Vegano"].apply(
        lambda x: str(x).strip().lower() in ('true', '1') if pd.notna(x) and str(x).strip() not in ('', 'nan') else False
    )
    df["Delivery"] = df["Delivery"].apply(
        lambda x: str(x).strip().lower() in ('true', '1') if pd.notna(x) and str(x).strip() not in ('', 'nan') else False
    )
    df["Congelado"] = df["Congelado"].apply(
        lambda x: str(x).strip().lower() in ('true', '1') if pd.notna(x) and str(x).strip() not in ('', 'nan') else False
    )

    invalid_payment = ~df['Pagamento'].isin(OPCOES_PAGAMENTO)
    if invalid_payment.any():
        logger.warning(f"{invalid_payment.sum()} pedidos com pagamento inválido, ajustando")
        df.loc[invalid_payment, 'Pagamento'] = "NÃO PAGO"

    logger.info(f"Pedidos carregados: {len(df)} registros")
    return df[colunas_padrao]

def _serializar_data(x):
    if hasattr(x, 'strftime'):
        try:
            return x.strftime('%Y-%m-%d') if pd.notna(x) else ""
        except Exception:
            return ""
    s = str(x).strip()
    if not s or s in ('nan', 'NaT', 'None'):
        return ""
    try:
        return datetime.strptime(s[:10], '%Y-%m-%d').strftime('%Y-%m-%d')
    except ValueError:
        pass
    try:
        return datetime.strptime(s, '%d/%m/%Y').strftime('%Y-%m-%d')
    except ValueError:
        pass
    logger.warning(f"Data irreconhecível ao salvar: '{x}'")
    return ""


def _serializar_hora(x, default="12:00"):
    if isinstance(x, time):
        return x.strftime('%H:%M')
    s = str(x).strip() if x is not None else ""
    return s if s and s not in ('nan', 'NaT', 'None', 'nat') else default


def _serializar_hora_entrega(x):
    return _serializar_hora(x, default="")


def _texto_logico(x):
    return "True" if x is True or (isinstance(x, str) and x.lower() == 'true') else "False"


def _serializar_pedidos(df):
    """Valida e converte para o formato gravado (o mesmo no CSV e no banco)."""
    salvar = validar_pedidos(df)
    salvar['Data'] = salvar['Data'].apply(_serializar_data)
    salvar['Hora'] = salvar['Hora'].apply(_serializar_hora)
    # Hora_Entrega pode não existir em DataFrames vindos do Sheets (retrocompatibilidade)
    if 'Hora_Entrega' not in salvar.columns:
        salvar['Hora_Entrega'] = ""
    salvar['Hora_Entrega'] = salvar['Hora_Entrega'].apply(_serializar_hora_entrega)
    salvar['Contato'] = salvar['Contato'].fillna("").astype(str).str.replace(".0", "", regex=False)
    # Entrada (pagamento antecipado) pode não existir em DataFrames antigos/Sheets
    if 'Entrada' not in salvar.columns:
        salvar['Entrada'] = 0.0
    salvar['Entrada'] = pd.to_numeric(salvar['Entrada'], errors='coerce').fillna(0.0)
    for coluna in ('Extra', 'Vegano', 'Delivery', 'Congelado'):
        if coluna not in salvar.columns:
            salvar[coluna] = "False"
        salvar[coluna] = salvar[coluna].apply(_texto_logico)
    return salvar


# ---------------------------------------------------------------------------
# Lixeira: pedidos excluídos ficam LIXEIRA_DIAS dias e podem voltar
# ---------------------------------------------------------------------------
LIXEIRA_DIAS = 30
ARQUIVO_LIXEIRA = 'lixeira_pedidos.json'


def _registros_lixeira(df_removidos):
    if df_removidos is None or not len(df_removidos):
        return []
    return _serializar_pedidos(df_removidos.copy()).to_dict('records')


def _lixeira_arquivo():
    import json
    try:
        with open(ARQUIVO_LIXEIRA, encoding='utf-8') as f:
            itens = json.load(f)
    except (OSError, ValueError):
        return []
    limite = datetime.now().timestamp() - LIXEIRA_DIAS * 86400
    return [i for i in itens if i.get('quando', 0) >= limite]


def _gravar_lixeira_arquivo(itens):
    from storage import escrever_json
    escrever_json(ARQUIVO_LIXEIRA, itens)


def listar_lixeira():
    """Lista de dicts: chave, ID_Pedido, Cliente, Data, Valor, motivo, excluido_em (texto), dados."""
    from config import FUSO_BRASIL
    if banco.ativo():
        itens = [dict(i, excluido_em=i['excluido_em'].astimezone(FUSO_BRASIL).strftime('%d/%m/%Y %H:%M'))
                 for i in banco.listar_lixeira()]
    else:
        itens = [dict(chave=i['chave'], dados=i['dados'], motivo=i.get('motivo', ''),
                      excluido_em=datetime.fromtimestamp(i['quando'], FUSO_BRASIL).strftime('%d/%m/%Y %H:%M'))
                 for i in sorted(_lixeira_arquivo(), key=lambda i: i['quando'], reverse=True)]
    for i in itens:
        d = i['dados']
        i.update(ID_Pedido=int(d.get('ID_Pedido', 0)), Cliente=d.get('Cliente', ''),
                 Data=d.get('Data', ''), Valor=float(d.get('Valor', 0) or 0))
    return itens


@transacional
def restaurar_da_lixeira(chave):
    """Devolve o pedido à base com o mesmo número. (ok, mensagem)."""
    item = next((i for i in listar_lixeira() if i['chave'] == str(chave)), None)
    if item is None:
        return False, 'Este pedido não está mais na lixeira.'
    pedidos = carregar_pedidos()
    pid = item['ID_Pedido']
    if (pd.to_numeric(pedidos['ID_Pedido'], errors='coerce') == pid).any():
        return False, f'Já existe um pedido #{pid} na base; nada foi restaurado.'
    linha = _normalizar_pedidos(validar_pedidos(pd.DataFrame([item['dados']], columns=list(COLUNAS_PEDIDOS))))
    novo = pd.concat([pedidos, linha], ignore_index=True).sort_values('ID_Pedido').reset_index(drop=True)
    novo.attrs = pedidos.attrs.copy()
    if not salvar_pedidos(novo, restaurado=item['chave']):
        return False, 'Não foi possível restaurar. Tente novamente.'
    return True, f"Pedido #{pid} ({item['Cliente']}) restaurado."


def _revisao_esperada(df, substituir):
    """None libera a substituição explícita; sem revisão conta como sessão desatualizada."""
    return None if substituir else df.attrs.get('revisao_arquivo', 'sem-revisao')


@transacional
def salvar_pedidos(df, *, substituir=False, lixeira=None, motivo="", restaurado=None):
    """Salva pedidos: no banco (transação) ou no CSV (trava, backup e escrita atômica).

    `lixeira`: DataFrame dos pedidos que saíram; ficam LIXEIRA_DIAS dias na lixeira
    (no banco, na mesma transação). `restaurado`: chave da lixeira que voltou.
    """
    if df is None or not isinstance(df, pd.DataFrame):
        logger.error("DataFrame inválido para salvar")
        return False

    try:
        if banco.ativo():
            nova = banco.gravar_pedidos(_serializar_pedidos(df).to_dict('records'),
                                        _revisao_esperada(df, substituir),
                                        lixeira=_registros_lixeira(lixeira), motivo=motivo,
                                        restaurado=restaurado)
            logger.info(f"✅ Pedidos salvos no banco: {len(df)} registros ({nova})")
            return True
    except Exception as e:
        logger.error(f"Erro ao salvar pedidos no banco: {e}", exc_info=True)
        return False

    backup_path = None
    try:
        with file_lock(ARQUIVO_PEDIDOS):
            conferir_revisao(df, ARQUIVO_PEDIDOS, substituir)
            backup_path = criar_backup_com_timestamp(ARQUIVO_PEDIDOS)

            salvar = _serializar_pedidos(df)
            maior = int(pd.to_numeric(salvar.ID_Pedido).max()) if len(salvar) else 0
            if backup_path and 'ultimo_id' not in meta_local():
                anteriores = pd.read_csv(backup_path, usecols=['ID_Pedido'])
                if len(anteriores):
                    maior = max(maior, int(pd.to_numeric(anteriores.ID_Pedido).max()))
            if maior > meta_local().get("ultimo_id", 0):
                atualizar_meta(ultimo_id=maior)

            temp_file = f"{ARQUIVO_PEDIDOS}.tmp"
            itens_lixeira = None
            if restaurado is not None or lixeira is not None:
                itens_lixeira = _lixeira_arquivo()
                if restaurado is not None:
                    restantes = [i for i in itens_lixeira if i['chave'] != str(restaurado)]
                    if len(restantes) == len(itens_lixeira):
                        raise ValueError('Este pedido já saiu da lixeira.')
                    itens_lixeira = restantes
                import uuid
                agora = datetime.now().timestamp()
                itens_lixeira += [dict(chave=uuid.uuid4().hex, quando=agora, motivo=str(motivo or '')[:200],
                                       dados=r) for r in _registros_lixeira(lixeira)]

            salvar.to_csv(temp_file, index=False)
            shutil.move(temp_file, ARQUIVO_PEDIDOS)
            registrar_tabela(ARQUIVO_PEDIDOS, salvar)
            if itens_lixeira is not None:
                _gravar_lixeira_arquivo(itens_lixeira)

            if os.path.exists(ARQUIVO_PEDIDOS):
                tamanho = os.path.getsize(ARQUIVO_PEDIDOS)
                logger.info(f"✅ Pedidos salvos com sucesso: {len(df)} registros, arquivo: {tamanho} bytes")
            else:
                logger.error(f"❌ ERRO: Arquivo {ARQUIVO_PEDIDOS} não existe após salvar!")
                return False

            return True

    except Exception as e:
        logger.error(f"Erro ao salvar pedidos: {e}", exc_info=True)

        if backup_path and os.path.exists(backup_path):
            try:
                shutil.copy(backup_path, ARQUIVO_PEDIDOS)
                logger.info(f"Backup restaurado: {backup_path}")
            except Exception as restore_error:
                logger.error(f"Erro ao restaurar backup: {restore_error}", exc_info=True)

        return False

@transacional
def salvar_clientes(df, *, substituir=False):
    """Salva clientes: no banco (transação) ou no CSV (trava, backup e escrita atômica)."""
    if df is None or not isinstance(df, pd.DataFrame):
        logger.error("DataFrame inválido para salvar")
        return False

    try:
        if banco.ativo():
            registros = df.reindex(columns=["Nome", "Contato", "Observacoes"]).fillna("")
            registros['Contato'] = registros['Contato'].astype(str).str.replace(".0", "", regex=False)
            nova = banco.gravar_clientes(registros.to_dict('records'), _revisao_esperada(df, substituir))
            logger.info(f"Clientes salvos no banco: {len(df)} registros ({nova})")
            return True
    except Exception as e:
        logger.error(f"Erro ao salvar clientes no banco: {e}", exc_info=True)
        return False

    backup_path = None
    try:
        with file_lock(ARQUIVO_CLIENTES):
            conferir_revisao(df, ARQUIVO_CLIENTES, substituir)
            backup_path = criar_backup_com_timestamp(ARQUIVO_CLIENTES)

            salvar = df.copy()
            if 'Contato' in salvar.columns:
                salvar['Contato'] = salvar['Contato'].fillna("").astype(str).str.replace(".0", "", regex=False)

            temp_file = f"{ARQUIVO_CLIENTES}.tmp"
            salvar.to_csv(temp_file, index=False)
            shutil.move(temp_file, ARQUIVO_CLIENTES)
            registrar_tabela(ARQUIVO_CLIENTES, df)

            logger.info(f"Clientes salvos com sucesso: {len(df)} registros")
            return True

    except Exception as e:
        logger.error(f"Erro ao salvar clientes: {e}", exc_info=True)

        if backup_path and os.path.exists(backup_path):
            try:
                shutil.copy(backup_path, ARQUIVO_CLIENTES)
                logger.info(f"Backup restaurado: {backup_path}")
            except Exception as restore_error:
                logger.error(f"Erro ao restaurar backup: {restore_error}", exc_info=True)

        return False

# ==============================================================================
# HISTÓRICO DE ALTERAÇÕES
# ==============================================================================
COLUNAS_HISTORICO = ["Timestamp", "Tipo", "ID_Pedido", "Campo", "Valor_Antigo", "Valor_Novo"]


def carregar_historico():
    """Log de alterações (mais antigo primeiro); vazio se ainda não houver."""
    if banco.ativo():
        return pd.DataFrame(banco.ler_historico(), columns=COLUNAS_HISTORICO)
    if os.path.exists(ARQUIVO_HISTORICO):
        return pd.read_csv(ARQUIVO_HISTORICO)
    return pd.DataFrame(columns=COLUNAS_HISTORICO)


@transacional
def limpar_historico():
    if banco.ativo():
        banco.substituir_historico([])
    elif os.path.exists(ARQUIVO_HISTORICO):
        os.remove(ARQUIVO_HISTORICO)


@transacional
def salvar_historico(df):
    """Salva histórico de alterações com backup automático, file locking e transação."""
    if df is None or not isinstance(df, pd.DataFrame):
        logger.error("DataFrame inválido para salvar histórico")
        return False

    try:
        if banco.ativo():
            banco.substituir_historico(df.to_dict('records'))
            return True
    except Exception as e:
        logger.error(f"Erro ao salvar histórico no banco: {e}", exc_info=True)
        return False

    backup_path = None
    try:
        with file_lock(ARQUIVO_HISTORICO):
            backup_path = criar_backup_com_timestamp(ARQUIVO_HISTORICO)

            temp_file = f"{ARQUIVO_HISTORICO}.tmp"
            df.to_csv(temp_file, index=False)
            shutil.move(temp_file, ARQUIVO_HISTORICO)

            logger.info(f"Histórico salvo com sucesso: {len(df)} registros")
            return True

    except Exception as e:
        logger.error(f"Erro ao salvar histórico: {e}", exc_info=True)

        if backup_path and os.path.exists(backup_path):
            try:
                shutil.copy(backup_path, ARQUIVO_HISTORICO)
                logger.info(f"Backup de histórico restaurado: {backup_path}")
            except Exception as restore_error:
                logger.error(f"Erro ao restaurar backup de histórico: {restore_error}", exc_info=True)

        return False

@transacional
def registrar_alteracao(tipo, id_pedido, campo, valor_antigo, valor_novo):
    """
    Registra alterações para auditoria. Read+append+write tudo dentro do lock.

    Retorna:
        bool: True se registrou com sucesso, False se falhou
    """
    try:
        registro = {
            "Timestamp": agora_brasil().strftime("%Y-%m-%d %H:%M:%S"),
            "Tipo": tipo,
            "ID_Pedido": id_pedido,
            "Campo": campo,
            "Valor_Antigo": str(valor_antigo)[:100],
            "Valor_Novo": str(valor_novo)[:100]
        }

        if banco.ativo():
            banco.registrar_historico(registro)
            logger.info(f"Alteração registrada no banco: {tipo} - Pedido {id_pedido}")
            return True

        backup_path = None
        with file_lock(ARQUIVO_HISTORICO):
            if os.path.exists(ARQUIVO_HISTORICO):
                df = pd.read_csv(ARQUIVO_HISTORICO)
            else:
                df = pd.DataFrame()

            df = pd.concat([df, pd.DataFrame([registro])], ignore_index=True)

            if len(df) > 1000:
                df = df.tail(1000)

            backup_path = criar_backup_com_timestamp(ARQUIVO_HISTORICO)
            temp_file = f"{ARQUIVO_HISTORICO}.tmp"
            df.to_csv(temp_file, index=False)
            shutil.move(temp_file, ARQUIVO_HISTORICO)
            logger.info(f"Alteração registrada: {tipo} - Pedido {id_pedido}")
            return True  # ✅ Sucesso

    except Exception as e:
        logger.error(f"❌ Erro registrar alteração: {e}", exc_info=True)
        return False  # ✅ Falha


# ==============================================================================
# BANCO (SUPABASE): cópia coerente e migração única
# ==============================================================================
@transacional
def carregar_instantaneo():
    """(pedidos, clientes, config, assinatura) coerentes entre si, para o backup no Sheets."""
    from config import carregar_config, validar_config
    from storage import assinatura_dados
    if banco.ativo():
        linhas_p, linhas_c, config, assinatura = banco.instantaneo()
        df_p = pd.DataFrame(linhas_p, columns=list(COLUNAS_PEDIDOS))
        if len(df_p):
            df_p = _normalizar_pedidos(validar_pedidos(df_p))
        df_c = pd.DataFrame(linhas_c, columns=["Nome", "Contato", "Observacoes"]).fillna("")
        return df_p, df_c, validar_config(config), assinatura
    # No modo arquivo a trava (decorador) já impede gravações entre as leituras.
    return carregar_pedidos(), carregar_clientes(), carregar_config(), assinatura_dados()


@transacional
def migrar_para_banco():
    """Copia a base local (CSV) para o Supabase, confere e ativa o modo banco.

    Retorna (ok, mensagem). Não apaga os arquivos locais: se o segredo do banco
    for removido, o app volta a usá-los (e ao backup do Sheets).
    """
    from config import carregar_config
    from integridade import precisa_recuperar
    try:
        if not banco.configurado():
            return False, 'Banco não configurado. Adicione [supabase] db_url nos secrets.'
        if banco.ativo():
            return False, 'O banco já está em uso; a migração foi feita antes.'
        df_p, df_c = carregar_pedidos(), carregar_clientes()
        if precisa_recuperar(ARQUIVO_PEDIDOS, df_p) or precisa_recuperar(ARQUIVO_CLIENTES, df_c):
            return False, 'Base local incompleta. Recupere os dados do Sheets antes de migrar.'
        config = carregar_config()
        historico = carregar_historico().fillna('').astype(str).to_dict('records')
        ultimo = meta_local().get('ultimo_id', 0)
        n_p, n_c = banco.migrar(_serializar_pedidos(df_p).to_dict('records'),
                                df_c.reindex(columns=["Nome", "Contato", "Observacoes"]).fillna("").to_dict('records'),
                                config, historico, ultimo)
        banco.resetar()
        if not banco.ativo():
            return False, 'Migração gravada, mas o banco não confirmou a ativação. Recarregue a página.'
        if len(carregar_pedidos()) != len(df_p) or len(carregar_clientes()) != len(df_c):
            return False, 'Contagem divergente após migrar. Não use o app e consulte o suporte.'
        logger.info(f"Migração para o banco concluída: {n_p} pedidos, {n_c} clientes")
        return True, f'Migração concluída: {n_p} pedidos e {n_c} clientes agora estão no banco.'
    except Exception as e:
        logger.error(f'Migração para o banco não concluída: {e}', exc_info=True)
        return False, f'Migração não concluída: {e}. Nada mudou: o app continua com os arquivos e o Sheets.'
