-- Agendador do Cantinho do Caruru
-- O Supabase dispara os workflows do GitHub no horário certo (o cron do próprio
-- GitHub é "quando der" e pula a maioria dos horários).
--
-- Onde rodar: Supabase → SQL Editor → New query → colar tudo → Run.
-- Pode rodar de novo quantas vezes quiser: nada é duplicado.
-- Antes: guardar a chave do GitHub no Vault com o nome github_disparo
-- (passo 2 de docs/AGENDADOR.md). Este arquivo não contém nenhuma chave.

create extension if not exists pg_net;
create extension if not exists pg_cron;

-- Esquema próprio, fora do "public": não aparece na API do Supabase.
create schema if not exists agendador;
revoke all on schema agendador from public, anon, authenticated;

create or replace function agendador.disparar(workflow text)
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
  chave text;
begin
  select decrypted_secret into chave
    from vault.decrypted_secrets
   where name = 'github_disparo'
   limit 1;
  if chave is null then
    raise exception 'Chave do GitHub não encontrada no Vault (nome: github_disparo).';
  end if;
  -- agendado=true: o notificador segue horário e "já enviei hoje" (não é um envio manual).
  return net.http_post(
    url := 'https://api.github.com/repos/radbrse/caruru/actions/workflows/' || workflow || '/dispatches',
    body := jsonb_build_object('ref', 'main', 'inputs', jsonb_build_object('agendado', 'true')),
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || chave,
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'Content-Type', 'application/json',
      'User-Agent', 'cantinho-do-caruru-agendador'
    ),
    timeout_milliseconds := 10000
  );
end;
$$;

revoke all on function agendador.disparar(text) from public, anon, authenticated;

-- Horários em UTC (Brasília = UTC−3). Mesmo nome = atualiza o agendamento existente.
-- Telegram: de hora em hora das 04h05 às 12h05 de Brasília (o notificador decide se envia).
select cron.schedule('caruru-telegram', '5 7-15 * * *',
                     $$select agendador.disparar('notificar_pedidos.yml')$$);
-- Cópia no Sheets: de hora em hora (só copia quando os dados mudaram).
select cron.schedule('caruru-copia-sheets', '23 * * * *',
                     $$select agendador.disparar('backup_sheets.yml')$$);

-- Conferência: devem aparecer as duas linhas, com active = true.
select jobname, schedule, active from cron.job where jobname like 'caruru-%' order by jobname;
