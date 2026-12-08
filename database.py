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
from utils import validar_hora, limpar_telefone
from storage import transacional, transacao_dados, com_revisao, conferir_revisao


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
        if os.path.exists(ARQUIVO_HISTORICO):
            with open(ARQUIVO_HISTORICO, encoding='utf-8') as handle:
                z.writestr('historico.csv', handle.read())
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

        return True, f"✅ Backup restaurado com sucesso!"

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
            f"Importação externa",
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
    import streamlit as st
    colunas = ["Nome", "Contato", "Observacoes"]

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
    import streamlit as st
    colunas_padrao = list(COLUNAS_PEDIDOS)

    if not os.path.exists(ARQUIVO_PEDIDOS):
        logger.info("Arquivo de pedidos não existe, criando novo DataFrame")
        return com_revisao(pd.DataFrame(columns=colunas_padrao), ARQUIVO_PEDIDOS)

    try:
        df = validar_pedidos(pd.read_csv(ARQUIVO_PEDIDOS, dtype={'Contato': str}, keep_default_na=False))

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

        invalid_payment = ~df['Pagamento'].isin(OPCOES_PAGAMENTO)
        if invalid_payment.any():
            logger.warning(f"{invalid_payment.sum()} pedidos com pagamento inválido, ajustando")
            df.loc[invalid_payment, 'Pagamento'] = "NÃO PAGO"

        logger.info(f"Pedidos carregados: {len(df)} registros")
        return com_revisao(df[colunas_padrao], ARQUIVO_PEDIDOS)

    except Exception as e:
        logger.error(f"Erro ao carregar pedidos: {e}", exc_info=True)
        # O motivo (ex.: "Linha 2: data ausente") vai na mensagem: é o que a tela mostra.
        raise RuntimeError(f"Falha ao ler pedidos ({e}); gravação interrompida para preservar os dados.") from e

@transacional
def salvar_pedidos(df, *, substituir=False):
    """Salva pedidos com backup automático, file locking e transação."""
    if df is None or not isinstance(df, pd.DataFrame):
        logger.error("DataFrame inválido para salvar")
        return False

    backup_path = None
    try:
        with file_lock(ARQUIVO_PEDIDOS):
            conferir_revisao(df, ARQUIVO_PEDIDOS, substituir)
            backup_path = criar_backup_com_timestamp(ARQUIVO_PEDIDOS)

            salvar = validar_pedidos(df)
            maior = int(pd.to_numeric(salvar.ID_Pedido).max()) if len(salvar) else 0
            if backup_path and 'ultimo_id' not in meta_local():
                anteriores = pd.read_csv(backup_path, usecols=['ID_Pedido'])
                if len(anteriores):
                    maior = max(maior, int(pd.to_numeric(anteriores.ID_Pedido).max()))
            if maior > meta_local().get("ultimo_id", 0):
                atualizar_meta(ultimo_id=maior)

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

            salvar['Data'] = salvar['Data'].apply(_serializar_data)

            def _serializar_hora(x, default="12:00"):
                if isinstance(x, time):
                    return x.strftime('%H:%M')
                s = str(x).strip() if x is not None else ""
                return s if s and s not in ('nan', 'NaT', 'None', 'nat') else default

            def _serializar_hora_entrega(x):
                if isinstance(x, time):
                    return x.strftime('%H:%M')
                s = str(x).strip() if x is not None else ""
                return s if s and s not in ('nan', 'NaT', 'None', 'nat') else ""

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
            if 'Extra' not in salvar.columns:
                salvar['Extra'] = "False"
            salvar['Extra'] = salvar['Extra'].apply(
                lambda x: "True" if x is True or (isinstance(x, str) and x.lower() == 'true') else "False"
            )
            if 'Vegano' not in salvar.columns:
                salvar['Vegano'] = "False"
            salvar['Vegano'] = salvar['Vegano'].apply(
                lambda x: "True" if x is True or (isinstance(x, str) and x.lower() == 'true') else "False"
            )
            if 'Delivery' not in salvar.columns:
                salvar['Delivery'] = "False"
            salvar['Delivery'] = salvar['Delivery'].apply(
                lambda x: "True" if x is True or (isinstance(x, str) and x.lower() == 'true') else "False"
            )

            temp_file = f"{ARQUIVO_PEDIDOS}.tmp"
            salvar.to_csv(temp_file, index=False)
            shutil.move(temp_file, ARQUIVO_PEDIDOS)
            registrar_tabela(ARQUIVO_PEDIDOS, salvar)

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
    """Salva clientes com backup automático, file locking e transação."""
    if df is None or not isinstance(df, pd.DataFrame):
        logger.error("DataFrame inválido para salvar")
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
@transacional
def salvar_historico(df):
    """Salva histórico de alterações com backup automático, file locking e transação."""
    if df is None or not isinstance(df, pd.DataFrame):
        logger.error("DataFrame inválido para salvar histórico")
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
