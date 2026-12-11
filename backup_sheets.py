"""Cópia de segurança agendada: Supabase -> Google Sheets (GitHub Actions, de hora em hora).

Também mantém o projeto do Supabase ativo (o plano grátis pausa após 7 dias sem uso).
Sai com código 0 quando não há nada a fazer; 1 quando a cópia falha (o GitHub avisa).

Ambiente: SUPABASE_DB_URL e GCP_SERVICE_ACCOUNT (JSON da service account).
"""
import os
import sys


def gh(nivel, msg):
    print(f"::{nivel}::{msg}")


def main():
    if not os.environ.get("SUPABASE_DB_URL", "").strip():
        gh("notice", "SUPABASE_DB_URL não configurado: nada a copiar (o app faz a cópia a cada clique).")
        return 0
    import banco
    try:
        if not banco.ativo():
            gh("notice", "Banco ainda não migrado: o app continua fazendo a cópia a cada clique.")
            return 0
        estado = banco.ler_meta("backup_sheets") or {}
        if estado.get("sucesso") and estado.get("assinatura") == banco.assinatura():
            gh("notice", f"Sem alterações desde a última cópia ({estado.get('data')}).")
            return 0
    except banco.BancoIndisponivel as e:
        gh("error", f"Banco indisponível: {e}")
        return 1
    if not os.environ.get("GCP_SERVICE_ACCOUNT", "").strip():
        gh("error", "GCP_SERVICE_ACCOUNT não configurado nos secrets do GitHub.")
        return 1
    from sheets import sincronizar_com_sheets, COPIA_EM_ANDAMENTO
    ok, msg = sincronizar_com_sheets("enviar")
    if not ok and msg == COPIA_EM_ANDAMENTO:
        gh("notice", "O app está fazendo a cópia agora (botão 'Confirmar backup agora'); nada a fazer.")
        return 0
    gh("notice" if ok else "error", msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
