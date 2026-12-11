# Ativar o banco de dados (Supabase)

A partir da versão 21.7, os pedidos podem ficar num banco de dados de verdade
(Supabase, plano grátis). O Google Sheets continua como cópia de segurança,
feita de hora em hora.

Enquanto os passos abaixo não forem feitos, **nada muda**: o app segue
gravando nos arquivos e copiando para o Sheets a cada clique.

## 1. Copiar o endereço de conexão

1. No painel do Supabase, abra o projeto **cantinho-caruru**.
2. Clique em **Connect** (botão verde no topo).
3. Em **Connection string**, escolha **Transaction pooler**. Não use a "Direct
   connection": no plano grátis ela não funciona a partir do Streamlit Cloud.
4. Copie o endereço. Ele tem este formato:
   `postgresql://postgres.<id-do-projeto>:[YOUR-PASSWORD]@aws-....pooler.supabase.com:6543/postgres`
5. Troque `[YOUR-PASSWORD]` pela senha do banco que você guardou ao criar o
   projeto (sem os colchetes).

Não cole esse endereço em conversas, e-mails ou arquivos dentro de
`C:\codex`: ele contém a senha, e essa pasta sincroniza com o Drive.

## 2. Colocar nos secrets do Streamlit

No app publicado: **Manage app → ⋮ → Settings → Secrets**. Acrescente no fim:

```toml
[supabase]
db_url = "COLE_AQUI_O_ENDERECO_COM_A_SENHA"
```

Salve. O app reinicia sozinho e **continua no modo arquivo** até a migração.

## 3. Colocar nos secrets do GitHub

No repositório: **Settings → Secrets and variables → Actions → New repository
secret**.

- Nome: `SUPABASE_DB_URL`
- Valor: o mesmo endereço do passo 2 (só o endereço, sem aspas).

Esse segredo é usado pela cópia de hora em hora e pelo aviso do Telegram.

## 4. Migrar

1. No app, abra **Manutenção → Banco de dados**.
2. Confira os números de pedidos e clientes (devem bater com o que você vê no app).
3. Marque a confirmação e clique em **Migrar para o banco**.

O app copia tudo, relê o que gravou e só então passa a usar o banco. Se algo
falhar, nada muda e a mensagem diz o motivo. Logo depois ele faz a primeira
cópia no Sheets.

## 5. Conferir

- A barra lateral passa a mostrar **"Dados salvos no banco. Cópia no Sheets em …"**.
- No GitHub, em **Actions → Cópia no Sheets — Cantinho do Caruru**, clique em
  **Run workflow** uma vez e confira que termina em verde.

## Se precisar voltar ao modo antigo

1. Na barra lateral, clique em **Confirmar backup agora** (deixa o Sheets em dia).
2. Remova a seção `[supabase]` dos secrets do Streamlit.

O app volta a usar os arquivos e recupera tudo do Sheets. Antes de recolocar o
segredo depois disso, peça ajuda: o banco teria ficado com dados mais antigos
que os do Sheets.
