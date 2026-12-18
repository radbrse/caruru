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

-- Cada disparo fica anotado para ligar à resposta do GitHub (que chega depois).
create table if not exists agendador.chamadas (
  pedido bigint primary key,          -- id devolvido pelo pg_net
  workflow text not null,
  em timestamptz not null default now()
);
revoke all on agendador.chamadas from public, anon, authenticated;

create or replace function agendador.disparar(workflow text)
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
  chave text;
  pedido bigint;
begin
  select decrypted_secret into chave
    from vault.decrypted_secrets
   where name = 'github_disparo'
   limit 1;
  if chave is null then
    raise exception 'Chave do GitHub não encontrada no Vault (nome: github_disparo).';
  end if;
  -- agendado=true: o notificador segue horário e "já enviei hoje" (não é um envio manual).
  pedido := net.http_post(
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
  insert into agendador.chamadas (pedido, workflow) values (pedido, workflow);
  delete from agendador.chamadas where em < now() - interval '3 days';
  return pedido;
end;
$$;

revoke all on function agendador.disparar(text) from public, anon, authenticated;

-- Resumo para o app (app_meta.agendador): último disparo de cada workflow, a resposta
-- do GitHub e a data de vencimento da chave, que o GitHub informa em cada resposta.
-- Nenhum segredo vai para o resumo.
create or replace function agendador.registrar()
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  r record;
  resumo jsonb := jsonb_build_object('registrado_em', now());
  expira text;
begin
  for r in
    select distinct on (c.workflow) c.workflow, c.em
      from agendador.chamadas c
     order by c.workflow, c.em desc
  loop
    resumo := resumo || jsonb_build_object(r.workflow, jsonb_build_object('disparo', r.em));
  end loop;
  for r in
    select distinct on (c.workflow) c.workflow, c.em, h.status_code, h.error_msg, h.headers
      from agendador.chamadas c
      join net._http_response h on h.id = c.pedido
     order by c.workflow, c.em desc
  loop
    resumo := jsonb_set(resumo, array[r.workflow], coalesce(resumo -> r.workflow, '{}'::jsonb)
              || jsonb_build_object('resposta_em', r.em, 'status', r.status_code, 'erro', r.error_msg));
    select value into expira from jsonb_each_text(coalesce(r.headers, '{}'::jsonb))
     where lower(key) = 'github-authentication-token-expiration';
    if expira is not null then
      resumo := resumo || jsonb_build_object('chave_expira', expira);
    end if;
  end loop;
  insert into public.app_meta (chave, valor) values ('agendador', resumo)
    on conflict (chave) do update set valor = excluded.valor;
end;
$$;

revoke all on function agendador.registrar() from public, anon, authenticated;

-- Horários em UTC (Brasília = UTC−3). Mesmo nome = atualiza o agendamento existente.
-- Telegram: de hora em hora das 04h05 às 12h05 de Brasília (o notificador decide se envia).
select cron.schedule('caruru-telegram', '5 7-15 * * *',
                     $$select agendador.disparar('notificar_pedidos.yml')$$);
-- Cópia no Sheets: de hora em hora (só copia quando os dados mudaram).
select cron.schedule('caruru-copia-sheets', '23 * * * *',
                     $$select agendador.disparar('backup_sheets.yml')$$);

-- Resumo para o app a cada 15 minutos (a resposta do GitHub chega segundos depois do disparo).
select cron.schedule('caruru-registro', '*/15 * * * *',
                     $$select agendador.registrar()$$);

-- Conferência: devem aparecer as três linhas, com active = true.
select jobname, schedule, active from cron.job where jobname like 'caruru-%' order by jobname;
