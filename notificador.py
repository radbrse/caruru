#!/usr/bin/env python3
"""
Notificador de pedidos — Cantinho do Caruru
Executado pelo GitHub Actions de hora em hora na janela da manhã. O disparo
confiável vem do agendador do Supabase (docs/AGENDADOR.md), que chama o
workflow com agendado=true; o cron do próprio GitHub fica como reserva.
Lê os pedidos do dia seguinte (banco ou Sheets) e envia resumo via Telegram.
Cada execução fica registrada em app_meta.notificador, que o app exibe.
"""

import os
import json
import sys
import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo

from telegram_format import formatar_mensagem
from telegram_envio import EnvioTelegramParcial

FUSO_BRASIL = ZoneInfo("America/Sao_Paulo")
NOME_PLANILHA = "Cantinho do Caruru - Dados"
ABA_PEDIDOS   = "Pedidos"


def gh_error(msg: str):
    """Emite mensagem como GitHub Actions annotation (aparece no painel de anotações)."""
    print(f"::error::{msg}")


def gh_notice(msg: str):
    print(f"::notice::{msg}")


def _mascarar(valor: str) -> str:
    """Mascara identificador sensível para logs (mantém só os 4 últimos dígitos)."""
    s = str(valor or "")
    return f"***{s[-4:]}" if len(s) > 4 else "***"


def validar_secrets() -> tuple[str, str, str]:
    """Valida e retorna os 3 secrets, com diagnóstico claro de qual está faltando."""
    print("🔐 Validando secrets...")

    gcp = os.environ.get("GCP_SERVICE_ACCOUNT", "").strip()
    tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    cid = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if not gcp:
        gh_error("Secret GCP_SERVICE_ACCOUNT não foi configurado no repositório GitHub.")
        sys.exit(1)
    if not tok:
        gh_error("Secret TELEGRAM_BOT_TOKEN não foi configurado no repositório GitHub.")
        sys.exit(1)
    if not cid:
        gh_error("Secret TELEGRAM_CHAT_ID não foi configurado no repositório GitHub.")
        sys.exit(1)

    # Valida formato do token (deve ser tipo "123456789:ABCdef...")
    if ":" not in tok or len(tok) < 30:
        gh_error(f"TELEGRAM_BOT_TOKEN parece inválido (deve ter formato '123456789:ABCxyz...'). Recebido: {len(tok)} chars")
        sys.exit(1)

    # Valida formato do chat_id (deve ser número, opcionalmente negativo)
    try:
        int(cid)
    except ValueError:
        gh_error(f"TELEGRAM_CHAT_ID deve ser um número inteiro. Recebido: '{cid}'")
        sys.exit(1)

    # Valida JSON do GCP
    try:
        gcp_dict = json.loads(gcp)
    except json.JSONDecodeError as e:
        gh_error(f"GCP_SERVICE_ACCOUNT não é JSON válido: {e}. Cole o conteúdo do arquivo .json completo (começando com {{ e terminando com }}).")
        sys.exit(1)

    campos_obrigatorios = ["type", "project_id", "private_key", "client_email"]
    faltantes = [c for c in campos_obrigatorios if c not in gcp_dict]
    if faltantes:
        gh_error(f"GCP_SERVICE_ACCOUNT JSON está incompleto. Campos faltando: {', '.join(faltantes)}")
        sys.exit(1)

    print(f"   ✅ GCP_SERVICE_ACCOUNT — JSON válido (projeto: {gcp_dict.get('project_id')})")
    print("   ✅ TELEGRAM_BOT_TOKEN — formato OK")
    print(f"   ✅ TELEGRAM_CHAT_ID — {_mascarar(cid)}")
    return gcp, tok, cid


def amanha_brasil() -> date:
    return (datetime.now(FUSO_BRASIL) + timedelta(days=1)).date()


def conectar_sheets(gcp_json: str) -> gspread.Client:
    try:
        creds_dict = json.loads(gcp_json)
        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ]
        creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
        return gspread.authorize(creds)
    except Exception as e:
        gh_error(f"Falha ao autenticar no Google: {e}")
        raise


def obter_hora_notificacao(client: gspread.Client) -> int:
    """Lê a hora de notificação da aba Config do Sheets. Default: 7."""
    ABA_CONFIG = "Config"
    try:
        spreadsheet = client.open(NOME_PLANILHA)
        try:
            ws = spreadsheet.worksheet(ABA_CONFIG)
        except gspread.WorksheetNotFound:
            return 7
        for row in ws.get_all_records():
            if str(row.get("Chave", "")).strip() == "notification_hour":
                return int(row.get("Valor", 7))
        return 7
    except Exception:
        return 7


def obter_ultima_data_envio(client: gspread.Client) -> str:
    """Lê last_notification_date (ISO) da aba Config.

    '' se nunca enviou; None se não deu para ler (aí o envio automático é
    suspenso: sem saber se já foi enviado hoje, enviar poderia duplicar).
    """
    ABA_CONFIG = "Config"
    try:
        spreadsheet = client.open(NOME_PLANILHA)
        try:
            ws = spreadsheet.worksheet(ABA_CONFIG)
        except gspread.WorksheetNotFound:
            return ""
        for row in ws.get_all_records():
            if str(row.get("Chave", "")).strip() == "last_notification_date":
                return str(row.get("Valor", "")).strip()
        return ""
    except Exception as e:
        print(f"⚠️ Erro ao ler última data de envio ({type(e).__name__}).")
        return None


def salvar_ultima_data_envio(client: gspread.Client, data_iso: str) -> None:
    """Grava last_notification_date na aba Config (cria aba/linha se não existir)."""
    ABA_CONFIG = "Config"
    try:
        spreadsheet = client.open(NOME_PLANILHA)
        try:
            ws = spreadsheet.worksheet(ABA_CONFIG)
        except gspread.WorksheetNotFound:
            ws = spreadsheet.add_worksheet(title=ABA_CONFIG, rows=20, cols=2)
            ws.append_row(["Chave", "Valor"])
        rows = ws.get_all_records()
        for i, row in enumerate(rows, start=2):
            if str(row.get("Chave", "")).strip() == "last_notification_date":
                ws.update_cell(i, 2, data_iso)
                return
        ws.append_row(["last_notification_date", data_iso])
    except Exception as e:
        print(f"⚠️ Erro ao salvar última data de envio ({type(e).__name__}).")


def carregar_pedidos_amanha(client: gspread.Client, data_alvo: date) -> list[dict]:
    """Retorna pedidos cujo campo Data bate com data_alvo."""
    try:
        spreadsheet = client.open(NOME_PLANILHA)
    except gspread.SpreadsheetNotFound:
        gh_error(f"Planilha '{NOME_PLANILHA}' não encontrada. Verifique se o e-mail da service account tem acesso.")
        raise

    try:
        ws = spreadsheet.worksheet(ABA_PEDIDOS)
    except gspread.WorksheetNotFound:
        gh_error(f"Aba '{ABA_PEDIDOS}' não existe na planilha.")
        raise

    rows = ws.get_all_records()

    alvo_iso = data_alvo.isoformat()
    alvo_br  = data_alvo.strftime("%d/%m/%Y")

    pedidos = []
    for row in rows:
        data_cell = str(row.get("Data", "")).strip()
        if data_cell in (alvo_iso, alvo_br):
            status = str(row.get("Status", "")).strip()
            if "Entregue" not in status and "Cancelado" not in status:
                pedidos.append(row)

    return pedidos


def carregar_pedidos_do_banco(data_alvo: date):
    """Pedidos da data no Supabase; None se o banco não estiver em uso ou não responder.

    O banco é a fonte da verdade: a cópia no Sheets pode estar até 1 h atrasada.
    """
    if not os.environ.get("SUPABASE_DB_URL", "").strip():
        return None
    try:
        import banco
        if not banco.ativo():
            print("ℹ️ Banco configurado, mas ainda não migrado — lendo do Sheets.")
            return None
        linhas, _ = banco.ler_pedidos()
    except Exception as e:
        gh_notice(f"Banco indisponível ({type(e).__name__}); usando a cópia do Sheets.")
        return None
    pedidos = []
    for row in linhas:
        status = str(row.get("Status", ""))
        if row.get("Data") == data_alvo and "Entregue" not in status and "Cancelado" not in status:
            pedidos.append({**row, "Data": data_alvo.isoformat()})
    print("🗄️ Pedidos lidos do banco (Supabase).")
    return pedidos


_MSG_INCERTO = ("O envio de hoje começou em {desde} e o Telegram não confirmou. Para não mandar duas vezes, "
                "o aviso automático de hoje não será repetido. Confira o Telegram; se não chegou, envie "
                "pelo app (Manutenção → Telegram → Enviar aviso).")


def enviar_telegram(token: str, chat_id: str, mensagem: str) -> dict:
    from telegram_envio import enviar_mensagem
    return enviar_mensagem(token, chat_id, mensagem)


def disparo_manual() -> bool:
    """Manual = botão "Run workflow" do GitHub: envia sem olhar horário nem "já enviei hoje".

    O agendador do Supabase também usa workflow_dispatch, mas manda agendado=true
    e segue as mesmas regras do cron.
    """
    if os.environ.get("GITHUB_EVENT_NAME", "schedule") != "workflow_dispatch":
        return False
    return os.environ.get("AGENDADO", "").strip().lower() != "true"


def registrar_execucao(sucesso: bool, resultado: str, enviado: bool = False):
    """Grava a última execução em app_meta.notificador (só com o banco em uso).

    O app usa esse registro para avisar quando o Telegram para de rodar.
    Nunca derruba o notificador: se o banco não responder, só anota no log.
    """
    if not os.environ.get("SUPABASE_DB_URL", "").strip():
        return
    try:
        import banco
        if not banco.ativo():
            return
        anterior = banco.ler_meta("notificador") or {}
        agora = datetime.now(FUSO_BRASIL).strftime("%d/%m/%Y %H:%M:%S")
        banco.gravar_meta("notificador", {
            "data": agora,
            "sucesso": bool(sucesso),
            "resultado": str(resultado)[:300],
            "manual": disparo_manual(),
            # Só execuções automáticas contam para "o agendamento está vivo".
            "agendada": anterior.get("agendada") if disparo_manual() else agora,
            "ultimo_envio": agora if enviado else anterior.get("ultimo_envio"),
        })
    except Exception as e:
        gh_notice(f"Execução não registrada no banco ({type(e).__name__}).")


class EnvioSuspenso(RuntimeError):
    """Envio automático não feito por segurança. Mensagem sem dados de clientes."""


def banco_em_uso():
    """Módulo banco se o Supabase está configurado, migrado e respondendo; senão None."""
    if not os.environ.get("SUPABASE_DB_URL", "").strip():
        return None
    try:
        import banco
        return banco if banco.ativo() else None
    except Exception as e:
        gh_notice(f"Banco indisponível ({type(e).__name__}); controle do envio pelo Sheets.")
        return None


def _agora_txt() -> str:
    return datetime.now(FUSO_BRASIL).strftime("%d/%m/%Y %H:%M:%S")


def _fim(msg: str) -> tuple[str, bool]:
    gh_notice(msg)
    print(msg)
    return msg, False


def main() -> tuple[str, bool]:
    """Devolve (resultado, enviado)."""
    gcp_json, token, chat_id = validar_secrets()

    print("\n🔗 Conectando ao Google Sheets...")
    client = conectar_sheets(gcp_json)

    # Janela de envio com idempotência — disparos manuais (workflow_dispatch) sempre enviam.
    # O cron do GitHub Actions é "best-effort" e frequentemente pula horários específicos.
    # Por isso usamos hora_atual >= hora_config + flag de "já enviei hoje" no Sheets:
    # se o run das 11h for pulado, o das 12h pega; depois de enviar, os runs seguintes pulam.
    manual = disparo_manual()
    hoje_iso = datetime.now(FUSO_BRASIL).date().isoformat()

    if not manual:
        if os.environ.get("AGENDADO", "").strip().lower() == "true":
            print("🕒 Disparo do agendador (Supabase) — segue horário e idempotência.")
        hora_config = obter_hora_notificacao(client)
        hora_atual = datetime.now(FUSO_BRASIL).hour
        print(f"⏰ Horário atual: {hora_atual:02d}h Brasília | Janela: a partir das {hora_config:02d}h")
        if hora_atual < hora_config:
            return _fim(f"⏭️ Ainda não chegou a janela ({hora_atual:02d}h < {hora_config:02d}h Brasília).")

        # Quem decide "já enviei hoje": o banco (atômico); sem banco, a aba Config do Sheets.
        banco = banco_em_uso()
        if banco is not None:
            estado = banco.estado_envio_telegram() or {}
            if estado.get("dia") == hoje_iso and estado.get("estado") == "enviado":
                return _fim(f"✅ Notificação de hoje ({hoje_iso}) já foi enviada — pulando.")
            if estado.get("dia") == hoje_iso and estado.get("estado") in ("enviando", "incerto"):
                raise EnvioSuspenso(_MSG_INCERTO.format(desde=estado.get("desde", "?")))
        else:
            ultima_data = obter_ultima_data_envio(client)
            if ultima_data is None:
                raise EnvioSuspenso("Não foi possível ler no Sheets se o aviso de hoje já foi enviado; "
                                    "envio suspenso para não duplicar. Tenta de novo na próxima hora.")
            print(f"📅 Hoje: {hoje_iso} | Última notificação enviada: {ultima_data or '(nunca)'}")
            if ultima_data == hoje_iso:
                return _fim(f"✅ Notificação de hoje ({hoje_iso}) já foi enviada — pulando.")
    else:
        print("📤 Disparado manualmente — verificação de horário/idempotência ignorada")

    amanha = amanha_brasil()
    print(f"📅 Buscando pedidos para: {amanha.isoformat()}")

    pedidos = carregar_pedidos_do_banco(amanha)
    if pedidos is None:
        pedidos = carregar_pedidos_amanha(client, amanha)
    print(f"📦 {len(pedidos)} pedido(s) encontrado(s)")

    # Em disparos automáticos (cron), só envia se houver pelo menos 1 pedido.
    # NÃO atualiza last_notification_date aqui — assim o próximo cron tenta de novo
    # caso o usuário cadastre um pedido depois (no mesmo dia, dentro da janela).
    if not pedidos and not manual:
        return _fim(f"📭 Nenhum pedido para {amanha.isoformat()} — sem envio (tentará novamente na próxima hora).")

    mensagem = formatar_mensagem(pedidos, amanha, rotulo_data="Pedidos para amanhã")
    # O repositório é público e os registros do GitHub Actions também: nunca
    # imprimir a mensagem (nomes, quantidades, valores). Só contagens.
    print(f"📝 Mensagem montada: {len(pedidos)} pedido(s), {len(mensagem)} caracteres.")

    banco = None if manual else banco_em_uso()
    if banco is not None:
        situacao, estado = banco.reservar_envio_telegram(hoje_iso, _agora_txt())
        if situacao == "enviado":
            return _fim(f"✅ Notificação de hoje ({hoje_iso}) já foi enviada — pulando.")
        if situacao == "incerto":
            raise EnvioSuspenso(_MSG_INCERTO.format(desde=estado.get("desde", "?")))

    print("📤 Enviando para Telegram...")
    try:
        resultado = enviar_telegram(token, chat_id, mensagem)
    except EnvioTelegramParcial as e:
        if banco is not None:
            nada_chegou = not e.incerto and e.confirmadas == 0
            banco.concluir_envio_telegram(hoje_iso, "falhou" if nada_chegou else "incerto", _agora_txt(), str(e))
        raise
    except Exception as e:
        if banco is not None:
            banco.concluir_envio_telegram(hoje_iso, "incerto", _agora_txt(), type(e).__name__)
        raise
    if banco is not None:
        banco.concluir_envio_telegram(hoje_iso, "enviado", _agora_txt())
    msg_id = resultado.get("result", {}).get("message_id", "?")
    gh_notice(f"Mensagem enviada com sucesso! Message ID: {msg_id}")
    print("✅ Sucesso!")

    # Marca como enviado hoje apenas em disparos automáticos
    # (manuais não devem bloquear o envio automático do mesmo dia)
    if not manual:
        salvar_ultima_data_envio(client, hoje_iso)
        print(f"📝 Registrado: notificação de {hoje_iso} enviada.")
    return f"📨 {len(pedidos)} pedido(s) de {amanha.strftime('%d/%m')} enviados ao Telegram.", True


def executar():
    """Ponto de entrada do workflow: roda main() e registra o resultado."""
    try:
        resultado, enviado = main()
        registrar_execucao(True, resultado, enviado)
    except SystemExit as e:
        if e.code not in (0, None):
            registrar_execucao(False, "Configuração incompleta (secrets). Veja o log do GitHub Actions.")
        raise
    except (EnvioSuspenso, EnvioTelegramParcial) as e:
        # Mensagens próprias, sem dados de clientes nem token.
        gh_error(str(e))
        registrar_execucao(False, str(e))
        sys.exit(1)
    except Exception as e:
        # Sem o texto da exceção nem o traceback completo: podem conter dados de
        # pedidos, e o registro do GitHub Actions é público. Tipo e local bastam.
        import traceback
        onde = traceback.extract_tb(e.__traceback__)[-1] if e.__traceback__ else None
        local = f" em {os.path.basename(onde.filename)}:{onde.lineno} ({onde.name})" if onde else ""
        gh_error(f"Erro inesperado: {type(e).__name__}{local}")
        registrar_execucao(False, f"Erro: {type(e).__name__}{local}")
        sys.exit(1)


if __name__ == "__main__":
    executar()
