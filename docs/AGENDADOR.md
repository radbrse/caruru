# Agendador: Telegram e cópia no Sheets no horário certo

O aviso do Telegram e a cópia no Sheets rodam no GitHub Actions. O agendamento
do próprio GitHub é "quando der": em dezembro de 2026 a cópia rodou 1 a 3 vezes
por dia (em vez de 24) e o notificador ficou mais de um mês sem rodar.

A solução: o **Supabase** (que já guarda os pedidos) chama o GitHub de hora em
hora e pede para rodar os dois workflows. O cron do GitHub continua como reserva.
Rodar duas vezes não causa problema: o notificador envia no máximo uma vez por
dia e a cópia só acontece quando os dados mudaram.

Pré-requisito: a versão com o campo `agendado` nos workflows já está na `main`
(sem ela o GitHub recusa o disparo com erro 422).

## 1. Criar a chave do GitHub (só para disparar workflows)

1. GitHub → foto do perfil → **Settings** → **Developer settings** →
   **Personal access tokens** → **Fine-grained tokens** → **Generate new token**.
2. **Token name:** `caruru-agendador`. **Expiration:** a mais longa disponível
   (anote a data: quando vencer, o app avisa que o Telegram parou).
3. **Repository access:** *Only select repositories* → `radbrse/caruru`.
4. **Permissions** → **Repository permissions** → **Actions:** *Read and write*.
   Nada mais (o *Metadata: Read-only* entra sozinho).
5. **Generate token** e copie. Ela aparece uma vez só.
   **Não cole no chat**: vai direto para o passo 2.

## 2. Guardar a chave no Vault do Supabase

Supabase → projeto → **Integrations** → **Vault** → **Secrets** → **Add new secret**:

- **Name:** `github_disparo`
- **Secret:** a chave copiada no passo 1

(Se o Vault não aparecer em Integrations, procure "Vault" na busca do painel.)

## 3. Criar os agendamentos

Supabase → **SQL Editor** → **New query** → cole o conteúdo de
[`docs/agendador.sql`](agendador.sql) → **Run**. O resultado final deve listar
`caruru-copia-sheets` e `caruru-telegram` com `active = true`.

Já tinha rodado uma versão anterior? Rode o arquivo de novo: ele atualiza a função,
cria o resumo para o app (`caruru-registro`, a cada 15 minutos) e não duplica nada.

## 4. Testar na hora

No SQL Editor:

```sql
select agendador.disparar('backup_sheets.yml');
```

Espere uns 5 segundos e confira a resposta do GitHub:

```sql
select status_code, content, created from net._http_response order by created desc limit 3;
```

| status_code | Significado |
|---|---|
| **204** | Funcionou. Em GitHub → Actions aparece "Cópia no Sheets" disparada agora. |
| 401 | Chave errada ou vencida: refaça o passo 1 e atualize o segredo no Vault. |
| 403 / 404 | A chave não tem acesso ao repositório ou falta *Actions: Read and write*. |
| 422 | Os workflows da `main` ainda não têm o campo `agendado` (falta o merge). |

## Acompanhar depois

- **No app:** Manutenção → Automações mostra o aviso do Telegram, a cópia no
  Sheets, o último disparo do agendador, a resposta do GitHub e até quando a
  chave vale. A lateral só aparece quando há problema: Telegram parado ou com
  falha, agendador sem disparar, GitHub recusando, ou chave vencendo em 30, 15
  ou 7 dias.
- **No Supabase:** últimas execuções do agendador:

```sql
select j.jobname, d.status, d.return_message, d.start_time
  from cron.job_run_details d join cron.job j using (jobid)
 order by d.start_time desc limit 10;
```

## Trocar a chave (quando vencer)

Crie outra no passo 1 e, no Vault, edite o segredo `github_disparo` com o valor
novo. Os agendamentos não precisam ser recriados.

## Desligar

```sql
select cron.unschedule('caruru-telegram');
select cron.unschedule('caruru-copia-sheets');
```
