# Cantinho do Caruru — Documentação Técnica

Sistema de gestão de pedidos para uma confeitaria baiana. Desenvolvido em Streamlit, hospedado no Streamlit Community Cloud. Versão atual: **21.16**.

---

## Quadros do dia 21.16 (24/12/2026)

- **Pedidos do dia tem dois quadros** (`_resumo_do_dia`), no lugar das duas fileiras de cartões: "Falta entregar" (`ui.quadro_entregas`, destaque) só com o que ainda não saiu, e "Resumo do dia inteiro" (`ui.quadro_dia`, discreto) com total de pedidos, vendido e a receber. O total do dia nunca volta a ser o primeiro número da tela: era lido como "67 para entregar".
- **Horário:** "Próximo às" só considera horário que ainda não passou; os vencidos entram em "N com horário já passado" (`_horarios`; em dia passado, todos). Tudo entregue → faixa verde. Dia sem pedido ativo → nenhum quadro.
- Os dois quadros são HTML com grade própria (`.qd*`), sem `st.columns`: não cortam texto em tela estreita. `ui.cartao` segue em Gerenciar e Histórico.
- Testes: `tests/test_resumo_dia.py`.

## Buscas 21.15 (23/12/2026)

- **Novo pedido → "Buscar cliente"** (`busca_cliente_novo`): o filtro do `st.selectbox` roda no navegador e compara letra por letra ("joao" não acha "JOÃO"), sem opção para ignorar acentos. O campo filtra a lista no servidor; `_ao_buscar` já escolhe quando há um só resultado e sempre regrava `sel_cliente_novo`, porque a lista de opções muda.
- **Histórico → "Buscar"** (`busca_historico`): cliente ou número, somado ao período e ao tipo; cartões e "Selecionar todos" seguem o que está na tela. Em Manutenção → Histórico (`busca_alteracoes`), número traz só aquele pedido e texto procura na linha inteira; a exportação continua completa.
- Busca nova usa `integridade.contem_busca` / `busca_pedido` (sem acento, maiúscula ou ordem das palavras). Pedidos do dia passou a usar também; antes dependia do acento.
- Testes: `tests/test_buscas.py`.

## Data em Novo pedido 21.14 (23/12/2026)

- **A data nunca é trocada pelo app:** `utils.problema_data_entrega(data)` recusa data passada, vazia, com ano incompleto ou a mais de um ano, tanto ao salvar quanto em `criar_pedido`. Antes, uma data passada (05/01 com o ano ainda em 2026) ficava vermelha no campo e o pedido seguia com a última data válida: hoje, num formulário novo.
- **O `date_input` de Novo pedido não tem mínimo em hoje e usa `value=None`** ("hoje" entra por `session_state.setdefault`). O Streamlit troca em silêncio o que está fora dos limites; não recolocar `min_value=hoje_brasil()`. Na virada do dia a data também não é mexida: se ficou para trás, o salvar recusa.
- **Confirmação fechada no X, no Esc ou com toque fora:** `on_dismiss=_descartar_pendente` descarta o `pedido_pendente` (antes a janela reabria no clique seguinte com a data antiga).
- **Limpar um campo no navegador** exige gravar o valor vazio no `session_state`; só apagar a chave deixava o cliente anterior escrito na tela, sem estar selecionado.
- O formulário não mostra mais a data por extenso (dentro do `st.form` ela não acompanha a escolha); ela aparece na confirmação.
- O histórico grava a data confirmada no cadastro (`CRIAR`: `cliente - R$valor - entrega dd/mm/aaaa`).
- Testes: `tests/test_data_pedido.py`.

## Cartões de produção 21.13 (23/12/2026)

- (Substituído pelos quadros da 21.16.) **Pedidos do dia:** o texto "A produzir..." virou uma segunda fileira de cartões (`_cartoes_producao`, container `kpis_producao`): caruru, bobó (kg e em quantos pedidos) e a contagem de cada marca (`_contar_marcas` + `ui.cartao_marcas`). Conta só o que falta entregar, não depende dos filtros da lista e some quando não há nada a entregar.
- No celular, caruru e bobó ficam lado a lado e as marcas ocupam a linha inteira.

## Mostrar primeiro 21.12 (23/12/2026)

- **Pedidos do dia → "Mostrar primeiro"** (`st.pills` múltiplo, `primeiro_pedidos_dia`): pedidos com qualquer das marcas escolhidas (`_MARCAS`: Delivery, Congelado, Vegano, Extra, Com observação; "Todas as marcas" vale por todas) sobem para o início, com título de grupo (quantidade e kg); o resto vem em "Demais pedidos". Dentro de cada grupo vale o "Ordenar por". `separar_marcados(df, marcas)` faz a divisão; cancelados nunca sobem. Sem marca escolhida, a lista é a de sempre.
- **"Só estes"** (`so_marcados_pedidos_dia`) só aparece com uma marca escolhida e esconde os demais.
- Os rótulos das opções são fixos, sem contagem: rótulo que muda com os dados pode perder a seleção.
- Testes: `tests/test_destaque_dia.py`.

## Correções 21.11 (21/12/2026)

- **Edição de pedido (Gerenciar e Pedidos do dia):** o formulário trabalha sobre uma foto (`pedidos.foto_edicao(id, tela)`), porque a sessão se atualiza a cada clique. Ao salvar, `campos_alterados(foto, campos)` manda só o que a pessoa mudou, e `atualizar_pedido(..., esperado=foto)` recusa se outro aparelho mudou o mesmo campo. Recusa → `fechar_por_conflito` (fecha e faz rerun: é o redesenho sem o formulário que descarta o que foi digitado; `st.rerun()` no clique do "Editar" não limpa os widgets). Todo caminho que abre ou fecha a edição chama `esquecer_edicao(tela)`.
- **Cliente e telefone:** no Gerenciar, o nome do pedido entra na lista mesmo fora do cadastro (nunca cair no índice 0). Trocar o cliente sem digitar outro telefone usa o do cadastro dele. Em Novo pedido, ligar "Novo" limpa o telefone do cliente que estava selecionado.
- **0 kg:** `atualizar_pedido` recusa pedido sem itens, em qualquer tela.
- **Quilos:** exibir sempre com `telegram_format.kg` (nunca `int()`); campos de edição com `**utils.campo_kg(valor)` (inteiro, ou de meio em meio quando o pedido já tem fração).
- **Relatório geral:** cancelados fora dos totais (tela e PDF), com a quantidade informada; continuam listados no PDF.
- **Virada do dia:** Pedidos do dia passa para o novo "hoje" se estava em hoje (`hoje_pedidos_dia`); em Novo pedido vale a regra da 21.14 (a data não é mexida). Histórico: De/Até acompanham as entregas novas enquanto a pessoa não escolher um período (`hist_limites`).
- **Orçamento:** `_valor_por_extenso` calcula em centavos inteiros.
- Testes: `tests/test_correcoes_21_11.py`, pelo menos um por item.

## Pedidos do dia 21.10 (19/12/2026)

- **Congelado:** nova coluna `Congelado` (bool, 18ª de `COLUNAS_PEDIDOS`; ausente = False em CSV/Sheets antigos). No banco, `alter table pedidos add column if not exists congelado` no `ESQUEMA` (roda na primeira transação de cada processo). Marca neutra com ícone `floco` (`utils.get_congelado_badge`, dentro de `cliente_html`), caixa em Novo pedido e nos dois formulários de edição, filtro "Congelado"/"Fresco" no Gerenciar, `❄️ Congelado` no Telegram.
- **Dia sem pedidos:** `dias_com_pedidos(df)` → `{data: (pedidos, a entregar)}` sem cancelados; `dia_mais_proximo` (o próximo; sem nenhum adiante, o último). Aviso azul com botão "Ver dd/mm" (`ir_dia_mais_proximo`).
- **Atalhos:** `st.pills` `atalho_proximos_dias` com até 5 dias (de hoje em diante) que têm entregas pendentes; o valor volta a None depois do salto.
- **Calendário:** expander com grade do mês (domingo primeiro), `key="cal_aberto"` e `on_change="rerun"`: fechado, a grade não é montada (são ~100 elementos; com ela sempre montada cada clique custava ~60 ms em vez de ~35 ms com 800 pedidos). Cada dia é um botão terciário `cald_{sel|pend|feito|livre}[_hoje]_{iso}`; a cor vem do CSS em `ui.py` (azul = entregas pendentes, verde = tudo entregue, laranja = dia escolhido, contorno = hoje). As 7 colunas ficam lado a lado no celular (`.st-key-calendario`); setas e "Hoje" ficam em `.st-key-cal_topo`.
- Trocar o dia é sempre por callback (`_ir_para`, roda antes do `date_input` existir). O `date_input` (`data_pedidos_dia`) não recebe `value`: o dia vive só no `session_state`.
- Novo pedido: Pagamento e Status numa linha; as quatro marcas em grade 2×2 (em quatro colunas cortavam o texto em telas médias).
- Testes: `tests/test_pedidos_dia.py` (funções de dias, aviso, calendário, atalhos, Congelado, tabela antiga ganhando a coluna) e dados de antes da 21.10, sem a coluna: cópia do Sheets, `restaurar_conjunto`, CSV importado e item da lixeira voltam com todos os campos.
- Depois de publicar uma versão que muda colunas, Manage app → Reboot app: garante um processo só com o código novo (o `ESQUEMA` cria a coluna na primeira conexão).

## Estabilização 21.9 (17/12/2026)

- **Registros públicos:** o repositório e os logs do GitHub Actions são públicos. O notificador nunca imprime a mensagem (só contagens); erro inesperado mostra tipo e local, sem texto da exceção nem traceback. Teste com cliente fictício garante isso. O log da execução de 17/12 07h05 foi apagado pela API.
- **Envio diário pelo banco:** `banco.reservar_envio_telegram(dia, quando)` reserva antes de falar com o Telegram (`app_meta.telegram_envio`: `enviando` → `enviado` / `falhou` / `incerto`). `EnvioTelegramParcial` traz `confirmadas` e `incerto` (sem resposta, timeout ou 5xx = incerto; 4xx = recusado). Recusado sem nada entregue → tenta na próxima hora; incerto → não repete sozinho (`EnvioSuspenso`, aviso no app). Sem banco, a aba Config do Sheets; se a leitura falhar, suspende em vez de enviar.
- **Lixeira (30 dias):** toda exclusão de pedido passa `lixeira=` para `salvar_pedidos`; no banco vai para `pedidos_lixeira` na mesma transação, no arquivo para `lixeira_pedidos.json`. `database.restaurar_da_lixeira(chave)` devolve com o mesmo número (sai da lixeira na mesma gravação). Tela: Manutenção → Lixeira (só consulta ao abrir). A lixeira não vai para o Sheets.
- **Exclusão em massa:** `historico.preparar_exclusao` guarda a lista e a foto de cada pedido ao abrir a confirmação; `apagar_lista` só apaga os que continuam iguais.
- **Agendador:** `agendador.registrar()` (pg_cron a cada 15 min) grava em `app_meta.agendador` o último disparo, a resposta do GitHub e o vencimento da chave (cabeçalho `GitHub-Authentication-Token-Expiration`). `storage.estado_agendador` mostra tudo em Manutenção → Automações; a lateral mostra só problemas (disparo parado, recusa, chave vencendo em 30/15/7 dias).

## Proteções 21.8 (16/12/2026)

- **Exclusão de pedido:** a sessão se atualiza a cada clique, então não serve de referência. `pedidos.pedir_exclusao(pid, flag)` guarda o pedido como estava quando a confirmação abriu (`foto_exclusao_{pid}`); o "Sim, excluir" chama `excluir_pedido(pid, esperado=foto)` e cancela se qualquer campo mudou. Vale para Gerenciar e Pedidos do dia.
- **Histórico:** "Limpar histórico" e "Excluir selecionados" só apagam pedidos entregues e quitados (`historico.pedidos_removiveis`, saldo por `resumo_pagamento`, lido no estado atual). Pedidos com saldo nunca saem por ali.
- **Edição de cliente:** `_salvar_edicao_cliente(..., original=)` compara contato e observações com os de quando o formulário abriu; se outro aparelho mudou, nada é gravado e a edição fecha (reabre com os dados atuais).
- **Confirmação do pedido novo:** `dialogs.resumo_confirmacao` usa `resumo_pagamento` (PAGO quita, mesmo com entrada). Quantidades em kg.
- **Testes:** datas de "hoje" vêm de `config.hoje_brasil()`, nunca de `date.today()` (o CI roda em UTC e falhava depois das 21h de Brasília).
- Agendamentos do GitHub são "quando der": Telegram e cópia no Sheets passam a ser disparados pelo agendador do Supabase (ver "Agendador externo" abaixo).

## Banco 21.7 (11/12/2026) — Supabase como base principal

- `banco.py` (psycopg 3 + pool, pooler do Supabase): tabelas `pedidos`, `clientes`, `historico_alteracoes`, `app_meta` (criadas pelo app; RLS ligado, sem acesso pelos papéis `anon`/`authenticated`). Regras no banco: número único, quantidades/valores ≥ 0, data obrigatória, entrada ≤ valor.
- **Modo banco só depois da migração** (`app_meta.migrado`). Com `[supabase] db_url` nos secrets e sem migrar, tudo segue no CSV + Sheets. A migração (Manutenção → Banco de dados → `database.migrar_para_banco`) copia pedidos, clientes, preço, histórico e último número, confere por releitura na mesma transação e só então ativa. Os CSV não são apagados: tirar o segredo volta ao modo arquivo (recuperando do Sheets).
- Mesma interface para as telas: `carregar_*`/`salvar_*` mantêm a revisão em `df.attrs['revisao_arquivo']` (no banco, `db:N` em `app_meta.rev_*`, travada com `FOR UPDATE`); sessão desatualizada → `salvar_*` devolve False. Gravação = substituir a tabela na transação. `restaurar_conjunto` no banco é uma transação só.
- Banco configurado mas fora do ar → `banco.BancoIndisponivel`; **nunca** cair para o CSV (dividiria a base). O app mostra o aviso com "Tentar novamente".
- No modo banco o clique não chama o Google: `sincronizar_automaticamente` só marca `🗄️ BANCO`. A cópia no Sheets roda em `backup_sheets.py` (workflow `backup_sheets.yml`, de hora em hora, só quando a assinatura mudou) e no botão "Confirmar backup agora". `carregar_instantaneo()` lê dados + assinatura juntos; `registrar_resultado_backup(..., assinatura=)` grava a da cópia enviada (em `app_meta.backup_sheets`). `estado_backup` no banco: verde se a cópia é recente (≤ 3 h), amarelo se atrasada, vermelho se a última falhou.
- `notificador.py` lê os pedidos do banco quando `SUPABASE_DB_URL` existe (o Sheets pode estar 1 h atrasado) e volta ao Sheets se o banco não responder. Os jobs mantêm o projeto grátis ativo (pausa após 7 dias sem uso).
- **Agendador externo** (`docs/AGENDADOR.md`, `docs/agendador.sql`): o cron do GitHub é "quando der" (dez/2026: cópia 1–3×/dia, notificador parado desde 13/11). O pg_cron do Supabase chama `agendador.disparar(workflow)` (pg_net → `workflow_dispatch` com `agendado=true`, chave `github_disparo` no Vault). O cron do GitHub fica como reserva; o notificador roda um por vez (`concurrency`) e envia no máximo 1×/dia. `workflow_dispatch` sem `agendado` = botão manual (envia na hora). Cada execução grava `app_meta.notificador` (`agendada` só conta execuções automáticas); `storage.estado_notificador` avisa na lateral se passar de 26 h sem rodar sozinho ou se falhou.
- Desempenho no banco: cada consulta atravessa a rede (Streamlit Cloud → pooler nos EUA). `app_meta` (preço, revisões, estado da cópia) é lida de uma vez e fica em memória (`banco._metas_atuais`, `CACHE_META_SEGUNDOS = 30`); `_gravar_meta` invalida após o commit, então gravações do app valem na hora. Use `banco.ler_meta`/`assinatura` só para exibição; valor exato (revisão, último número) se lê com `_meta(cur, ...)` dentro da transação. Trocar de tela não deve abrir transação: nada de ler tabelas inteiras no `render()` (o ZIP do Gerenciar é um callable do `download_button`).
- Auditoria 11/12/2026:
  - **Sessões se atualizam sozinhas:** `app._atualizar_se_mudou` compara `df.attrs['revisao_arquivo']` com `database.revisao_atual()` (no banco, vem da memória; no arquivo, é o hash do CSV) e recarrega só a tabela que mudou. Um pedido lançado em outro aparelho aparece no próximo clique.
  - **Leituras com foto única:** `ler_pedidos`/`ler_clientes` usam `transacao(somente_leitura=True)` (repeatable read).
  - **"Baixar do Sheets" no banco:**
    - mostra a data da cópia e avisa que o que veio depois se perde;
    - se a cópia é igual ao banco (`storage.copia_sheets_do_banco`), não restaura nada.
  - **Envio ao Sheets com reserva** (`banco.reservar_copia`, linha `copia_sheets` em `app_meta`, vence em 10 min):
    - o botão do app e o job do GitHub nunca escrevem ao mesmo tempo;
    - quem chega depois recebe `sheets.COPIA_EM_ANDAMENTO`, sem registrar falha.
  - **Erro de conexão:** o `PoolTimeout` mostra a causa real (`banco._motivo_conexao`, com dica em português e a senha mascarada).
- Testes: `CARURU_MODO_TESTE=banco` roda a suíte inteira contra Postgres (pgserver local ou `TEST_DATABASE_URL` no CI); `@pytest.mark.somente_arquivo` marca cenários de hibernação/arquivo. `tests/test_banco.py` cobre migração, conflito, atomicidade, backup agendado e notificador. Passo a passo de ativação: `docs/SUPABASE.md`.

## Desempenho 21.6 (11/12/2026)

- Cada gravação dispara `sincronizar_com_sheets('enviar')`, que roda dentro da trava e é a parte lenta de um clique (cada chamada ao Google leva centenas de ms). No gspread, `planilha.worksheet(nome)` busca os metadados a cada uso; durante o backup use a planilha de `_livro_da_sincronizacao` (`copias.LivroMemo`, uma listagem de abas por backup) e `_planilha(client)` nas funções de dados. `publicar(..., anterior)` reaproveita o índice já lido; `salvar_config_negocio` não regrava preço igual. Resultado: ~25 → ~13 chamadas por gravação (leituras 16 → 5), com as mesmas conferências de releitura.
- Listas longas em páginas (`ui.paginar` / `ui.mostrar_mais`, 30 linhas): Gerenciar, Histórico e Clientes. "Selecionar todos" do Histórico marca só as linhas exibidas.
- Publicação com o app aberto: o Streamlit Cloud pode recarregar uma tela nova e manter um módulo antigo em memória (`ImportError: cannot import name ...`). `app._abrir_tela` descarta os módulos sem estado (`views.*`, `ui`, `utils`...) e importa de novo uma vez; `config`, `storage`, `database`, `sheets` e `auth` nunca são descartados. Se persistir: Manage app → Reboot app.
- Para medir: Sheets falso que conta chamadas e `AppTest` cronometrando cada tela com 200–800 pedidos.

## Listas 21.5 (08/12/2026)

- Pedidos do dia, Gerenciar tudo e Histórico usam a mesma linha de pedido: número, cliente com itens em kg (`utils.descrever_itens` / `utils.cliente_html`), entrega, valor com saldo (`get_saldo_html`), status e ações com ícones. Unidade sempre **kg** (nunca "un." ou "potes").
- Listras: a chave da linha recebe `ui.zebra(n)` (sufixo `_listra` nas ímpares) e as linhas ficam num `st.container(key="lista_*")`; vale também para a lista de clientes (`clirow_*`). Cor `#F4E8DD`: contraste ≥ 1,08 com o fundo do tema, conferido em `test_visual` (a antiga `#FBF3EC` era invisível no celular).
- Celular (Chrome/Android): o Streamlit põe `margin-bottom:-16px` no `stMarkdownContainer` para compensar o `<p>` final. Os blocos HTML das linhas não têm esse `<p>`, e com as colunas quebradas um bloco subia sobre o outro. Dentro de `linha_*`/`clirow_*` a margem é zerada. O Safari do iPhone não mostrava o problema; teste no navegador interno em 375 px.
- Gerenciar e Histórico trocaram `st.metric` por `ui.cartao` (quantidades neutras, dinheiro verde, a receber vermelho). A busca do Gerenciar ignora acentos e aceita número do pedido. Filtros sem emoji (chaves `_v2`).

## Visual 21.3 (08/12/2026)

- Tema em `.streamlit/config.toml` (único arquivo versionado da pasta; `secrets.toml` segue fora do Git). Regra: cor = estado ou dinheiro; ícone = característica. Azul = aguardando (status Pendente) e informação, amarelo = em andamento/parcial (Em produção, Metade, entrada parcial), verde = concluído/pago, vermelho = devendo/erro (nunca um estado normal do pedido), cinza = cancelado, laranja = marca e ação principal. Marcas (Delivery, Vegano, Extra, Obs.) são neutras; avatares de cliente usam a cor da marca. A lateral tem tema próprio (`[theme.sidebar]`).
- `ui.py` concentra o CSS que o tema não cobre e os blocos reutilizados: `cabecalho()`, `cartao()`, `pill()`, `tag()`, `marca_lateral()`, `painel_marca()`. `icones.py` guarda os ícones SVG (sem dependências).
- Selos em `utils.py` (`get_status_badge`, `get_pagamento_badge`, `get_saldo_html`, marcas) usam estilo inline com ícone, sem emoji. `get_saldo_html` usa `financeiro.resumo_pagamento`.
- O menu roteia por chaves fixas (`TELAS` em `app.py`, widget `menu_tela`); o texto exibido pode mudar (contagem de pedidos) sem quebrar a navegação. Testes navegam com `at.radio(key='menu_tela').set_value('cli')`.
- Seletores CSS usam `data-testid` estáveis e `st.container(key=...)` (classe `st-key-*`); se o Streamlit mudar a estrutura, perde-se o detalhe visual, nunca o conteúdo.

## Atualização 21.1 — regras vigentes (13/09/2026)

Consulte `docs/AUDITORIA_ONLINE_2026-09-13.md` para as regras atuais e implantação. Essa atualização substitui descrições históricas de locking, auto-recovery, preço e backup neste documento. O lock reentrante de `storage.py` protege transações completas; loads retornam revisão; gravações normais exigem a revisão atual; somente importação/restauração explícita usa `substituir=True`. Não escrever DataFrames de sessão diretamente no Sheets. Configuração sem preço deve ser recuperada ou confirmada, nunca reinicializada silenciosamente. Quitação exige saldo zero; valores financeiros incluem entregues não pagos. Rodar `python -m pytest tests -q` antes de entregar mudanças.

---

## Arquitetura geral

```
app.py              — Entrypoint: login, init de session_state, sidebar, roteamento de abas
auth.py             — Autenticação por senha (rate-limit + secrets.compare_digest)
config.py           — Constantes, logger rotativo, fuso horário, preço base
database.py         — I/O CSV, revisões, restauração do conjunto e histórico
storage.py          — Trava transacional, assinaturas e confirmação de backup
financeiro.py       — Total, recebido, saldo e preço histórico
telegram_envio.py   — Divisão e envio confirmado de mensagens
ui.py               — Estilo global e blocos visuais (cabeçalho, cartões, selos, lateral, login)
icones.py           — Ícones SVG dos selos e cartões
sheets.py           — Integração Google Sheets (backup em nuvem + restauração)
banco.py            — Supabase/Postgres: transações, revisões, migração (ativo só após migrar)
backup_sheets.py    — Cópia agendada banco → Sheets (GitHub Actions)
pedidos.py          — CRUD de pedidos + sincronização de clientes
utils.py            — Validações (telefone, hora), formatação (BRL, WhatsApp links), badges HTML
pdf.py              — Geração de PDFs (recibos, lista de pedidos, clientes)
telegram_format.py  — Formatação compartilhada das mensagens Telegram (stdlib-only)
notificador.py      — Script standalone executado pelo GitHub Actions (Telegram)
views/
  novo_pedido.py    — Formulário de criação de pedido
  gerenciar.py      — Lista, edição e exclusão de pedidos com filtros
  pedidos_dia.py    — Visão de pedidos do dia (edição rápida de status/pagamento)
  clientes.py       — Cadastro, lista e exclusão de clientes
  historico.py      — Log de alterações
  relatorios.py     — Relatórios e exportação
  manutencao.py     — Logs, backups, Google Sheets, Telegram, configurações
  promocoes.py      — Funcionalidade de promoções
  historico.py      — Histórico de alterações por pedido
```

---

## Persistência de dados

### Camada primária — CSV local (efêmero no Streamlit Cloud)

| Arquivo | Conteúdo |
|---------|----------|
| `banco_de_dados_caruru.csv` | Pedidos |
| `banco_de_dados_clientes.csv` | Clientes |
| `historico_alteracoes.csv` | Log de 1000 últimas alterações |
| `config.json` | Configurações (preço base) |
| `system_errors.log` | Log rotativo (5 MB, 3 backups) |

**Atenção:** O Streamlit Community Cloud hiberna contêineres após inatividade e **apaga todos os arquivos**. Por isso o Google Sheets é o backup permanente.

### Camada secundária — Google Sheets (permanente)

- Planilha: `"Cantinho do Caruru - Dados"`
- Abas: `Pedidos`, `Clientes`, `Backups_Log`, `Config`
- Sincronização automática após cada operação de escrita (`sincronizar_automaticamente`)
- Auto-restore na inicialização: se CSV vazio e Sheets conectado, restaura automaticamente

### Invariante crítico de datas

A coluna `Data` é sempre `datetime.date` (Python nativo) em memória. Ao salvar no CSV, `_serializar_data()` converte para string ISO `YYYY-MM-DD`. Ao carregar, `pd.to_datetime(..., errors="coerce").dt.date` converte de volta.

**Nunca** escrever strings brutas na coluna `Data` sem passar por `_serializar_data()` — qualquer formato não reconhecido vira `""` no CSV e `NaT` no próximo carregamento.

### File locking

Todas as escritas em CSV usam `file_lock(filepath)` com `fcntl.flock` e timeout de 30s. Escreve em `.tmp` e faz `shutil.move` atômico para evitar corrupção parcial.

---

## Fluxo de inicialização (`app.py`)

```
1. check_password()         — bloqueia se não autenticado
2. carregar_pedidos()       — CSV → session_state.pedidos
3. carregar_clientes()      — CSV → session_state.clientes
4. auto-restore             — se pedidos vazio E Sheets OK → sincronizar(receber)
   ↳ auto_restore_tentado = True ANTES de st.rerun() (evitar loop infinito)
5. sidebar                  — relógio, métricas do dia, sync automático toggle
6. tabs                     — roteamento por aba selecionada
```

---

## Secrets necessários

### Streamlit Cloud (`.streamlit/secrets.toml`)

```toml
password = "senha_do_app"
chave_pix = "79999999999"

[gcp_service_account]
type = "service_account"
project_id = "..."
private_key_id = "..."
private_key = "-----BEGIN RSA PRIVATE KEY-----\n..."
client_email = "...@....iam.gserviceaccount.com"
# ... campos completos do JSON da service account
```

### GitHub Actions (Settings → Secrets → Actions)

| Secret | Valor |
|--------|-------|
| `GCP_SERVICE_ACCOUNT` | JSON completo da service account (sem aspas) |
| `TELEGRAM_BOT_TOKEN` | Token do bot (`123456789:ABCxyz...`) |
| `TELEGRAM_CHAT_ID` | ID numérico do chat Telegram |

---

## Notificações Telegram (GitHub Actions)

**Arquivo:** `notificador.py` + `.github/workflows/notificar_pedidos.yml`

- Cron: toda hora entre 07h e 15h UTC (04h–12h Brasília)
- Só envia se hora atual (Brasília) = horário configurado na aba `Config` do Sheets (chave `notification_hour`, default = 7)
- `workflow_dispatch` ignora verificação de horário (sempre envia)
- Sempre envia pedidos do **dia seguinte** (24h de antecedência)
- Formato: nome em Title Case, `N kg de Caruru`, `N kg de Bobó`, status de pagamento por cliente

### Configurar horário de envio

Na aba Manutenção → Telegram → ⏰ Horário Automático. Salva na aba `Config` do Sheets.

---

## Autenticação

- Senha única via `st.secrets["password"]`
- Comparação com `secrets.compare_digest()` (tempo constante, mitiga timing attack)
- Rate-limit exponencial: `2^n` segundos de delay após falha (cap 30s)
- Bloqueio após 5 tentativas (requer reload da página)

---

## Padrões de código críticos

### Serialização de datas ao salvar

```python
# Em database.py: salvar_pedidos()
def _serializar_data(x):
    if hasattr(x, 'strftime'):
        return x.strftime('%Y-%m-%d') if pd.notna(x) else ""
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
    return ""
```

Cobre: `date`, `Timestamp`, `NaT`, strings ISO e BR, `None`.

### Serialização de horas ao salvar

```python
def _serializar_hora(x, default="12:00"):
    if isinstance(x, time):
        return x.strftime('%H:%M')
    s = str(x).strip() if x is not None else ""
    return s if s and s not in ('nan', 'NaT', 'None', 'nat') else default
```

Strings `"nan"` eram gravadas literalmente no CSV — esta função impede isso.

### Guard antes de `.iloc[0]`

Qualquer busca por ID antes de `.iloc[0]` deve ter guard explícito:

```python
match = df[df['ID_Pedido'] == id_pedido]
if match.empty:
    st.error("Pedido não encontrado")
    st.stop()
pedido = match.iloc[0]
```

Padrão aplicado em: `gerenciar.py:251`, `gerenciar.py:344`, `pedidos_dia.py:262`.

### st.rerun() e flags de session_state

Toda flag de controle deve ser setada **antes** de `st.rerun()`:

```python
st.session_state['flag'] = True  # ← primeiro
st.rerun()                       # ← depois
```

`st.rerun()` interrompe a execução imediatamente; código depois dele nunca roda.

### Sync do Sheets no modo "receber"

Busca **ambas** as abas antes de salvar qualquer uma:

```python
df_pedidos, msg_p = carregar_do_sheets(client, "Pedidos")
df_clientes, msg_c = carregar_do_sheets(client, "Clientes")
# só salva depois que ambas foram carregadas
```

### Entrada (pagamento antecipado) e cálculo de "falta"

`Entrada` é o valor em R$ pago adiantado, complementar ao `Desconto` (%). A regra
em `telegram_format.calcular_falta(pagamento, valor, entrada)` é:

1. `Pagamento == "PAGO"` → falta `0` (quitado, ignora entrada).
2. `entrada > 0` → falta `max(0, valor - entrada)` (precisão sobrepõe o status textual).
3. Sem entrada → comportamento legado: `NÃO PAGO` → valor cheio, `METADE` → metade.

Invariante: `Entrada` nunca excede `Valor` — clampado em `criar_pedido`,
`atualizar_pedido` e nos forms de edição. Retrocompatível: pedidos/Sheets sem a
coluna carregam `Entrada = 0.0`.

### Carregar do Sheets com parse de datas

`carregar_do_sheets()` retorna strings brutas. A coluna `Data` é parseada logo após:

```python
df = pd.DataFrame(dados[1:], columns=dados[0])
if "Data" in df.columns:
    df["Data"] = pd.to_datetime(df["Data"], errors="coerce").dt.date
```

---

## Schema das abas do Google Sheets

### Aba `Pedidos`

| Coluna | Tipo | Notas |
|--------|------|-------|
| ID_Pedido | int | Sequencial, sem gaps |
| Cliente | str | |
| Caruru | float | kg |
| Bobo | float | kg |
| Valor | float | R$ calculado |
| Data | str | `YYYY-MM-DD` |
| Hora | str | `HH:MM` |
| Hora_Entrega | str | `HH:MM` ou vazio |
| Status | str | `🔴 Pendente` / `🟡 Em Produção` / `✅ Entregue` / `🚫 Cancelado` |
| Pagamento | str | `PAGO` / `NÃO PAGO` / `METADE` |
| Contato | str | Apenas dígitos |
| Desconto | float | % |
| Entrada | float | R$ pago antecipadamente (nunca excede `Valor`) |
| Observacoes | str | |
| Extra | bool | |
| Vegano | bool | |
| Delivery | bool | |

### Aba `Config`

| Chave | Valor | Descrição |
|-------|-------|-----------|
| `notification_hour` | int | Hora (Brasília) do envio automático Telegram |

---

## Bugs corrigidos (histórico recente)

| Bug | Causa | Correção |
|-----|-------|----------|
| Datas virando `NaT` após sync Sheets | `carregar_do_sheets` retornava strings; `salvar_pedidos` não sabia serializar → gravava `""` no CSV → `NaT` no reload | Parse em `carregar_do_sheets` + `_serializar_data` robusto |
| Loop infinito de auto-restore | `st.rerun()` chamado antes de setar `auto_restore_tentado = True` | Flag setada antes do rerun |
| `UnboundLocalError` em `manutencao.py` | Imports dentro de função criavam variáveis locais usadas antes pela Python | Movidos para imports de nível de módulo |
| Horas `"nan"` gravadas no CSV | `pd.isna("nan")` retorna `False` — strings `"nan"` passavam pelo lambda | `_serializar_hora` filtra strings inválidas explicitamente |
| `IndexError` ao editar pedido excluído | `.iloc[0]` sem guard | Guard + mensagem clara + limpeza de estado |
| 400 Bad Request Telegram | `MarkdownV2` com `parse_mode: "Markdown"` | Corrigido para Markdown v1 |

---

## Variáveis de session_state relevantes

| Chave | Tipo | Descrição |
|-------|------|-----------|
| `pedidos` | DataFrame | Todos os pedidos em memória |
| `clientes` | DataFrame | Todos os clientes |
| `password_correct` | bool | Autenticado? |
| `auth_tentativas` | int | Contador de falhas de login |
| `auto_restore_tentado` | bool | Evita loop de auto-restore |
| `sync_automatico_habilitado` | bool | Toggle de sync |
| `sync_stats` | dict | Métricas de sincronização |
| `pedido_em_edicao_id` | int\|None | ID do pedido em edição em gerenciar.py |
| `pedido_em_edicao_dia_id` | int\|None | ID do pedido em edição em pedidos_dia.py |
| `config` | dict | Configurações locais (preço base) |

---

## Branch de desenvolvimento ativo

`claude/debug-streamlit-telegram-bPuJb` → merge em `main` via PR #116.
