"""Base principal no Supabase (Postgres).

O modo banco só vale depois da migração (chave ``migrado`` em ``app_meta``).
Até lá, mesmo com o segredo configurado, o app segue com CSV + Sheets.

Conexão: ``SUPABASE_DB_URL`` (ambiente, usado no GitHub Actions) ou
``st.secrets["supabase"]["db_url"]``. Use o endereço do *pooler* do Supabase
(IPv4); a conexão direta do plano grátis é só IPv6.

Este módulo não importa nada do app (evita ciclos): recebe e devolve linhas
com os nomes de coluna do CSV.
"""
import copy
import hashlib
import json
import logging
import math
import os
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime

logger = logging.getLogger("cantinho")

# Ordem e nomes iguais ao CSV (config.COLUNAS_PEDIDOS) -> coluna no banco.
COLUNAS = {
    "ID_Pedido": "id_pedido", "Cliente": "cliente", "Caruru": "caruru", "Bobo": "bobo",
    "Valor": "valor", "Data": "data", "Hora": "hora", "Hora_Entrega": "hora_entrega",
    "Status": "status", "Pagamento": "pagamento", "Contato": "contato",
    "Desconto": "desconto", "Entrada": "entrada", "Observacoes": "observacoes",
    "Extra": "extra", "Vegano": "vegano", "Delivery": "delivery", "Congelado": "congelado",
}
COLUNAS_HISTORICO = ["Timestamp", "Tipo", "ID_Pedido", "Campo", "Valor_Antigo", "Valor_Novo"]

ESQUEMA = """
create table if not exists app_meta (
    chave text primary key,
    valor jsonb not null
);
create table if not exists pedidos (
    id_pedido integer primary key check (id_pedido > 0),
    cliente text not null,
    caruru double precision not null default 0 check (caruru >= 0),
    bobo double precision not null default 0 check (bobo >= 0),
    valor double precision not null default 0 check (valor >= 0),
    data date not null,
    hora text not null default '12:00',
    hora_entrega text not null default '',
    status text not null,
    pagamento text not null,
    contato text not null default '',
    desconto double precision not null default 0 check (desconto >= 0),
    entrada double precision not null default 0 check (entrada >= 0),
    observacoes text not null default '',
    extra boolean not null default false,
    vegano boolean not null default false,
    delivery boolean not null default false,
    constraint entrada_ate_valor check (entrada <= valor + 0.01)
);
-- 21.10: marca Congelado (bases criadas antes ganham a coluna, falsa para todos).
alter table pedidos add column if not exists congelado boolean not null default false;
create table if not exists clientes (
    ordem integer primary key,
    nome text not null,
    contato text not null default '',
    observacoes text not null default ''
);
create table if not exists historico_alteracoes (
    id bigserial primary key,
    "timestamp" text not null,
    tipo text not null default '',
    id_pedido text not null default '',
    campo text not null default '',
    valor_antigo text not null default '',
    valor_novo text not null default ''
);
create table if not exists pedidos_lixeira (
    id bigserial primary key,
    id_pedido integer not null,
    dados jsonb not null,
    motivo text not null default '',
    excluido_em timestamptz not null default now()
);
alter table app_meta enable row level security;
alter table pedidos_lixeira enable row level security;
alter table pedidos enable row level security;
alter table clientes enable row level security;
alter table historico_alteracoes enable row level security;
do $$
begin
    -- No Supabase, a API pública usa estes papéis; o app usa só o servidor.
    if exists (select 1 from pg_roles where rolname = 'anon') then
        revoke all on app_meta, pedidos, clientes, historico_alteracoes, pedidos_lixeira from anon, authenticated;
    end if;
end $$;
"""

HISTORICO_MAX = 5000
ESPERA_CONEXAO = 12  # segundos até avisar que o banco não respondeu
# app_meta (preço, revisões, estado da cópia) muda pouco e é lida em toda tela:
# fica em memória. Gravações deste processo invalidam na hora; o prazo cobre só
# quem grava de fora (a cópia agendada no GitHub).
CACHE_META_SEGUNDOS = 30


class BancoIndisponivel(RuntimeError):
    pass


class ConflitoRevisao(ValueError):
    pass


_trava = threading.Lock()
_pool = None
_pool_url = None
_esquema_ok = set()
_ativo = {}
_metas = {"geracao": 0, "url": None, "quando": 0.0, "valores": None}
_local = threading.local()


def url():
    valor = os.environ.get("SUPABASE_DB_URL", "").strip()
    if valor:
        return valor
    try:
        import streamlit as st
        secao = st.secrets.get("supabase") if hasattr(st.secrets, "get") else None
        if secao and str(secao.get("db_url", "")).strip():
            return str(secao["db_url"]).strip()
    except Exception:
        pass
    return ""


def configurado():
    return bool(url())


def resetar():
    """Esquece o estado em memória (após migrar ou trocar de endereço)."""
    global _pool, _pool_url
    with _trava:
        _ativo.clear()
        _esquema_ok.clear()
        _metas.update(geracao=_metas["geracao"] + 1, valores=None)
        if _pool is not None:
            try:
                _pool.close()
            except Exception:
                pass
        _pool, _pool_url = None, None


def _opcoes_conexao(endereco):
    local = any(h in endereco for h in ("@127.0.0.1", "@localhost", "host=127.0.0.1", "host=localhost"))
    kwargs = {"prepare_threshold": None, "connect_timeout": 10}
    if not local and "sslmode" not in endereco:
        kwargs["sslmode"] = "require"
    return kwargs


_DICAS = (
    ("password authentication failed", "senha recusada: confira a senha no endereço"),
    ("tenant or user not found", "usuário/projeto não encontrado: confira 'postgres.<id-do-projeto>' no endereço"),
    ("tenant/user", "usuário/projeto não encontrado: confira 'postgres.<id-do-projeto>' no endereço"),
    ("could not translate host name", "servidor não encontrado: confira o endereço do pooler"),
    ("name or service not known", "servidor não encontrado: confira o endereço do pooler"),
    ("nodename nor servname", "servidor não encontrado: confira o endereço do pooler"),
    ("invalid connection option", "endereço mal formado"),
    ("invalid dsn", "endereço mal formado"),
    ("missing \"=\"", "endereço mal formado"),
    ("timeout expired", "o servidor não respondeu (projeto pausado no Supabase?)"),
)


def _sem_senha(texto, endereco):
    try:
        from psycopg.conninfo import conninfo_to_dict
        senha = conninfo_to_dict(endereco).get("password")
    except Exception:
        senha = None
    if senha:
        texto = texto.replace(str(senha), "***")
    return texto


def _motivo_conexao(endereco):
    """Por que o pool não conectou? (o PoolTimeout esconde a causa). Nunca mostra a senha."""
    import psycopg
    try:
        psycopg.connect(endereco, **{**_opcoes_conexao(endereco), "connect_timeout": 5}).close()
        return None
    except Exception as e:
        texto = " ".join(str(e).split()) or e.__class__.__name__
    texto = _sem_senha(texto, endereco)
    dica = next((d for chave, d in _DICAS if chave in texto.lower()), None)
    return (f"{dica} — {texto}" if dica else texto)[:300]


def _obter_pool():
    global _pool, _pool_url
    endereco = url()
    if not endereco:
        raise BancoIndisponivel("Banco não configurado.")
    with _trava:
        if _pool is not None and _pool_url == endereco:
            return _pool
        if _pool is not None:
            try:
                _pool.close()
            except Exception:
                pass
        from psycopg_pool import ConnectionPool
        kwargs = _opcoes_conexao(endereco)
        _pool = ConnectionPool(endereco, min_size=0, max_size=4, kwargs=kwargs, timeout=ESPERA_CONEXAO,
                               check=ConnectionPool.check_connection, open=True, name="caruru")
        _pool_url = endereco
        return _pool


@contextmanager
def transacao(somente_leitura=False):
    """Cursor numa transação; confirma no fim ou desfaz em qualquer erro."""
    import psycopg
    try:
        pool = _obter_pool()
        with pool.connection() as conn:
            if _pool_url not in _esquema_ok:
                with conn.transaction():
                    conn.execute(ESQUEMA)
                _esquema_ok.add(_pool_url)
            _local.gravou_meta = False
            try:
                with conn.transaction():
                    with conn.cursor() as cur:
                        if somente_leitura:
                            # Vale só para esta transação; a conexão volta ao pool sem mudança.
                            cur.execute("set transaction isolation level repeatable read read only")
                        yield cur
            finally:
                if _local.gravou_meta:
                    _invalidar_metas()  # depois do commit (ou do rollback)
    except (psycopg.OperationalError, psycopg.InterfaceError) as e:
        from psycopg_pool import PoolTimeout
        if isinstance(e, PoolTimeout):  # subclasse de OperationalError: a causa real fica no pool
            motivo = _motivo_conexao(url())
            logger.error(f"Banco indisponível (sem conexão): {motivo}")
            raise BancoIndisponivel("Banco de dados indisponível no momento"
                                    + (f" ({motivo})." if motivo else " (o banco não respondeu a tempo).")
                                    + " Tente novamente em instantes.") from e
        texto = _sem_senha(" ".join(str(e).split()), url())
        logger.error(f"Banco indisponível: {texto}")
        raise BancoIndisponivel(f"Banco de dados indisponível no momento ({e.__class__.__name__}). "
                                "Tente novamente em instantes.") from e


# ---------------------------------------------------------------------------
# Meta (revisões, preço, último número, estado do backup)
# ---------------------------------------------------------------------------
def _meta(cur, chave, padrao=None, travar=False):
    cur.execute("select valor from app_meta where chave = %s" + (" for update" if travar else ""), (chave,))
    linha = cur.fetchone()
    return padrao if linha is None else linha[0]


def _invalidar_metas():
    with _trava:
        _metas.update(geracao=_metas["geracao"] + 1, valores=None)


def _metas_atuais():
    """Todas as chaves de app_meta numa consulta só (memória por CACHE_META_SEGUNDOS)."""
    endereco = url()
    with _trava:
        geracao, valores = _metas["geracao"], _metas["valores"]
        if (valores is not None and _metas["url"] == endereco
                and time.monotonic() - _metas["quando"] < CACHE_META_SEGUNDOS):
            return valores
    with transacao() as cur:
        cur.execute("select chave, valor from app_meta")
        valores = dict(cur.fetchall())
    with _trava:
        if _metas["geracao"] == geracao:  # ninguém gravou enquanto líamos
            _metas.update(url=endereco, quando=time.monotonic(), valores=valores)
    return valores


def _gravar_meta(cur, chave, valor):
    _local.gravou_meta = True
    _invalidar_metas()
    from psycopg.types.json import Jsonb
    cur.execute("insert into app_meta (chave, valor) values (%s, %s) "
                "on conflict (chave) do update set valor = excluded.valor", (chave, Jsonb(valor)))


def _travar_revisao(cur, tabela):
    chave = f"rev_{tabela}"
    cur.execute("insert into app_meta (chave, valor) values (%s, '0') on conflict do nothing", (chave,))
    return int(_meta(cur, chave, 0, travar=True))


def _rotulo(rev):
    return f"db:{int(rev)}"


def _conferir(cur, tabela, revisao_esperada):
    atual = _travar_revisao(cur, tabela)
    if revisao_esperada is not None and revisao_esperada != _rotulo(atual):
        raise ConflitoRevisao("Os dados mudaram em outra sessão. Recarregue os dados e repita a alteração.")
    _gravar_meta(cur, f"rev_{tabela}", atual + 1)
    return _rotulo(atual + 1)


def ativo():
    """True só depois da migração. Erro de rede vira BancoIndisponivel (nunca 'modo arquivo')."""
    endereco = url()
    if not endereco:
        return False
    if endereco in _ativo:
        return _ativo[endereco]
    with transacao() as cur:
        valor = bool(_meta(cur, "migrado", False))
    _ativo[endereco] = valor
    return valor


def ler_meta(chave, padrao=None):
    """Leitura para exibição; quem precisa do valor exato lê com _meta dentro da transação."""
    valor = _metas_atuais().get(chave)
    # Cópia: o valor em memória é compartilhado por todas as sessões.
    return padrao if valor is None else copy.deepcopy(valor)


def gravar_meta(chave, valor):
    with transacao() as cur:
        _gravar_meta(cur, chave, valor)


def _assinatura(cur):
    partes = [_meta(cur, f"rev_{t}", 0) for t in ("pedidos", "clientes", "config")]
    return hashlib.sha256(json.dumps(partes).encode()).hexdigest()


def assinatura():
    metas = _metas_atuais()
    partes = [metas.get(f"rev_{t}", 0) for t in ("pedidos", "clientes", "config")]
    return hashlib.sha256(json.dumps(partes).encode()).hexdigest()


def revisoes():
    """Revisão atual de pedidos e clientes (da memória): saber se a tela está desatualizada."""
    metas = _metas_atuais()
    return {t: _rotulo(metas.get(f"rev_{t}", 0)) for t in ("pedidos", "clientes")}


def ultimo_id():
    with transacao() as cur:
        return int(_meta(cur, "ultimo_id", 0) or 0)


def _registrar_ultimo_id(cur, numero):
    atual = int(_meta(cur, "ultimo_id", 0, travar=True) or 0)
    if int(numero) > atual:
        _gravar_meta(cur, "ultimo_id", int(numero))


def registrar_ultimo_id(numero):
    with transacao() as cur:
        _registrar_ultimo_id(cur, numero)


# ---------------------------------------------------------------------------
# Config (preço base)
# ---------------------------------------------------------------------------
def ler_config():
    return ler_meta("config")


def gravar_config(config):
    with transacao() as cur:
        _travar_revisao(cur, "config")
        _gravar_meta(cur, "config", config)
        _gravar_meta(cur, "rev_config", int(_meta(cur, "rev_config", 0)) + 1)


# ---------------------------------------------------------------------------
# Pedidos e clientes (substituição completa da tabela numa transação)
# ---------------------------------------------------------------------------
def _texto(valor):
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return ""
    return str(valor)


def _numero(valor):
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(n) else n


def _logico(valor):
    return valor is True or str(valor).strip().lower() in ("true", "1")


def _data(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    return datetime.strptime(str(valor).strip()[:10], "%Y-%m-%d").date()


def _linha_pedido(row):
    return (
        int(float(row["ID_Pedido"])), _texto(row["Cliente"]), _numero(row["Caruru"]),
        _numero(row["Bobo"]), _numero(row["Valor"]), _data(row["Data"]), _texto(row["Hora"]) or "12:00",
        _texto(row.get("Hora_Entrega", "")), _texto(row["Status"]), _texto(row["Pagamento"]),
        _texto(row["Contato"]), _numero(row["Desconto"]), _numero(row.get("Entrada", 0)),
        _texto(row["Observacoes"]), _logico(row.get("Extra")), _logico(row.get("Vegano")),
        _logico(row.get("Delivery")), _logico(row.get("Congelado")),
    )


def _escrever_pedidos(cur, registros):
    linhas = [_linha_pedido(r) for r in registros]
    cur.execute("delete from pedidos")
    if linhas:
        cols = ", ".join(COLUNAS.values())
        marcas = ", ".join(["%s"] * len(COLUNAS))
        cur.executemany(f"insert into pedidos ({cols}) values ({marcas})", linhas)
        _registrar_ultimo_id(cur, max(l[0] for l in linhas))
    return linhas


def _escrever_clientes(cur, registros):
    linhas = [(i, _texto(r.get("Nome")), _texto(r.get("Contato")), _texto(r.get("Observacoes")))
              for i, r in enumerate(registros, 1)]
    cur.execute("delete from clientes")
    if linhas:
        cur.executemany("insert into clientes (ordem, nome, contato, observacoes) values (%s, %s, %s, %s)", linhas)
    return linhas


def _ler_pedidos(cur):
    cur.execute(f"select {', '.join(COLUNAS.values())} from pedidos order by id_pedido")
    nomes = list(COLUNAS)
    return [dict(zip(nomes, linha)) for linha in cur.fetchall()]


def _ler_clientes(cur):
    cur.execute("select nome, contato, observacoes from clientes order by ordem")
    return [dict(Nome=n, Contato=c, Observacoes=o) for n, c, o in cur.fetchall()]


def ler_pedidos():
    """(lista de dicts com nomes do CSV, revisão), da mesma foto do banco.

    Em "read committed" cada comando vê o último commit: linhas antigas poderiam
    sair com a revisão nova e a próxima gravação apagaria a alteração alheia.
    """
    with transacao(somente_leitura=True) as cur:
        return _ler_pedidos(cur), _rotulo(_meta(cur, "rev_pedidos", 0))


def ler_clientes():
    with transacao(somente_leitura=True) as cur:
        return _ler_clientes(cur), _rotulo(_meta(cur, "rev_clientes", 0))


LIXEIRA_DIAS = 30


def gravar_pedidos(registros, revisao_esperada, lixeira=None, motivo="", restaurado=None):
    """Substitui a tabela; revisao_esperada=None só em importação/restauração explícita.

    `lixeira`: pedidos que saíram (formato gravado), guardados na mesma transação.
    `restaurado`: id da lixeira que voltou; sai da lixeira junto com a gravação.
    """
    from psycopg.types.json import Jsonb
    with transacao() as cur:
        nova = _conferir(cur, "pedidos", revisao_esperada)
        if restaurado is not None:
            cur.execute("delete from pedidos_lixeira where id = %s returning id", (int(restaurado),))
            if not cur.fetchone():
                raise ConflitoRevisao("Este pedido já saiu da lixeira.")
        _escrever_pedidos(cur, registros)
        if lixeira:
            cur.execute("delete from pedidos_lixeira where excluido_em < now() - make_interval(days => %s)",
                        (LIXEIRA_DIAS,))
            for r in lixeira:
                cur.execute("insert into pedidos_lixeira (id_pedido, dados, motivo) values (%s, %s, %s)",
                            (int(r["ID_Pedido"]), Jsonb(r), str(motivo or "")[:200]))
        return nova


def listar_lixeira():
    """Pedidos excluídos nos últimos LIXEIRA_DIAS dias, mais recentes primeiro."""
    with transacao(somente_leitura=True) as cur:
        cur.execute("select id, dados, motivo, excluido_em from pedidos_lixeira "
                    "where excluido_em >= now() - make_interval(days => %s) order by excluido_em desc, id desc",
                    (LIXEIRA_DIAS,))
        return [dict(chave=str(i), dados=d, motivo=m, excluido_em=e) for i, d, m, e in cur.fetchall()]


def gravar_clientes(registros, revisao_esperada):
    with transacao() as cur:
        nova = _conferir(cur, "clientes", revisao_esperada)
        _escrever_clientes(cur, registros)
        return nova


def instantaneo():
    """Pedidos, clientes, config e assinatura lidos de uma só vez (cópia coerente)."""
    with transacao(somente_leitura=True) as cur:
        return (_ler_pedidos(cur), _ler_clientes(cur), _meta(cur, "config"), _assinatura(cur))


def restaurar_conjunto(pedidos, clientes, config):
    """Tudo ou nada: pedidos, clientes e preço na mesma transação."""
    with transacao() as cur:
        _conferir(cur, "pedidos", None)
        _conferir(cur, "clientes", None)
        _escrever_pedidos(cur, pedidos)
        _escrever_clientes(cur, clientes)
        _travar_revisao(cur, "config")
        _gravar_meta(cur, "config", config)
        _gravar_meta(cur, "rev_config", int(_meta(cur, "rev_config", 0)) + 1)


# ---------------------------------------------------------------------------
# Reserva da cópia no Sheets (app e GitHub Actions não copiam ao mesmo tempo)
# ---------------------------------------------------------------------------
COPIA_MAX_SEGUNDOS = 600  # reserva vence sozinha se quem copiava caiu


def reservar_copia(segundos=COPIA_MAX_SEGUNDOS):
    """Token se a reserva foi obtida; None se outra cópia está em andamento.

    Fica numa linha de app_meta (vale entre máquinas e com o pooler em modo
    transação, onde travas de sessão do Postgres não são confiáveis).
    """
    import uuid
    token = uuid.uuid4().hex
    with transacao() as cur:
        cur.execute(
            "insert into app_meta (chave, valor) values ('copia_sheets', "
            "jsonb_build_object('dono', %s::text, 'ate', extract(epoch from now()) + %s)) "
            "on conflict (chave) do update set valor = excluded.valor "
            "where (app_meta.valor->>'ate')::double precision < extract(epoch from now()) "
            "returning chave", (token, segundos))
        return token if cur.fetchone() else None


def liberar_copia(token):
    with transacao() as cur:
        cur.execute("delete from app_meta where chave = 'copia_sheets' and valor->>'dono' = %s", (token,))


# ---------------------------------------------------------------------------
# Envio diário do Telegram: no máximo um por dia, decidido no banco
# ---------------------------------------------------------------------------
def estado_envio_telegram():
    """Valor atual de app_meta.telegram_envio, lido direto (sem a memória do app)."""
    with transacao(somente_leitura=True) as cur:
        cur.execute("select valor from app_meta where chave = 'telegram_envio'")
        linha = cur.fetchone()
        return linha[0] if linha else None


def reservar_envio_telegram(dia, quando):
    """Reserva o envio do dia antes de falar com o Telegram.

    Devolve ('reservado', None), ('enviado', valor) ou ('incerto', valor).
    Só reserva se o dia ainda não tem envio, ou se o anterior falhou com certeza
    (o Telegram recusou: nada chegou). Um envio sem confirmação fica 'enviando'
    e não é repetido sozinho: melhor um aviso a menos que dois iguais.
    """
    with transacao() as cur:
        cur.execute(
            "insert into app_meta (chave, valor) values ('telegram_envio', "
            "jsonb_build_object('dia', %s::text, 'estado', 'enviando', 'desde', %s::text)) "
            "on conflict (chave) do update set valor = excluded.valor "
            "where app_meta.valor->>'dia' is distinct from %s::text or app_meta.valor->>'estado' = 'falhou' "
            "returning chave", (dia, quando, dia))
        if cur.fetchone():
            return 'reservado', None
        cur.execute("select valor from app_meta where chave = 'telegram_envio'")
        valor = cur.fetchone()[0]
        return ('enviado' if valor.get('estado') == 'enviado' else 'incerto'), valor


def concluir_envio_telegram(dia, estado, quando, detalhe=''):
    """estado: 'enviado', 'falhou' (recusado, pode tentar de novo) ou 'incerto'."""
    with transacao() as cur:
        cur.execute(
            "update app_meta set valor = valor || jsonb_build_object('estado', %s::text, 'em', %s::text, "
            "'detalhe', %s::text) where chave = 'telegram_envio' and valor->>'dia' = %s::text",
            (estado, quando, detalhe[:200], dia))


# ---------------------------------------------------------------------------
# Histórico de alterações
# ---------------------------------------------------------------------------
_COLS_HIST = ('"timestamp"', "tipo", "id_pedido", "campo", "valor_antigo", "valor_novo")


def _linha_hist(r):
    return tuple(_texto(r.get(c, "")) for c in COLUNAS_HISTORICO)


def registrar_historico(registro):
    with transacao() as cur:
        cur.execute(f"insert into historico_alteracoes ({', '.join(_COLS_HIST)}) values (%s, %s, %s, %s, %s, %s)",
                    _linha_hist(registro))
        cur.execute("delete from historico_alteracoes where id <= "
                    "(select id from historico_alteracoes order by id desc offset %s limit 1)", (HISTORICO_MAX,))


def ler_historico(limite=HISTORICO_MAX):
    with transacao() as cur:
        cur.execute(f"select {', '.join(_COLS_HIST)} from historico_alteracoes order by id desc limit %s", (limite,))
        linhas = cur.fetchall()
    return [dict(zip(COLUNAS_HISTORICO, l)) for l in reversed(linhas)]


def substituir_historico(registros):
    with transacao() as cur:
        cur.execute("delete from historico_alteracoes")
        if registros:
            cur.executemany(f"insert into historico_alteracoes ({', '.join(_COLS_HIST)}) values (%s, %s, %s, %s, %s, %s)",
                            [_linha_hist(r) for r in registros])


# ---------------------------------------------------------------------------
# Migração única (CSV -> banco)
# ---------------------------------------------------------------------------
def migrar(pedidos, clientes, config, historico, ultimo_id_local=0):
    """Copia a base local para o banco e confere por releitura antes de ativar.

    Recusa se o banco já foi migrado. Qualquer divergência desfaz tudo.
    """
    with transacao() as cur:
        if _meta(cur, "migrado", False, travar=True):
            raise ValueError("O banco já foi migrado. Para trocar os dados, use a restauração.")
        problemas = [f"#{int(float(p['ID_Pedido']))}" for p in pedidos
                     if _numero(p.get("Entrada", 0)) > _numero(p["Valor"]) + 0.01]
        if problemas:
            raise ValueError("Entrada maior que o valor nos pedidos " + ", ".join(problemas[:10]) +
                             ". Corrija esses pedidos antes de migrar.")
        for tabela in ("pedidos", "clientes", "config"):
            _travar_revisao(cur, tabela)
        enviados_p = _escrever_pedidos(cur, pedidos)
        enviados_c = _escrever_clientes(cur, clientes)
        cur.execute("delete from historico_alteracoes")
        if historico:
            cur.executemany(f"insert into historico_alteracoes ({', '.join(_COLS_HIST)}) values (%s, %s, %s, %s, %s, %s)",
                            [_linha_hist(r) for r in historico[-HISTORICO_MAX:]])
        _gravar_meta(cur, "config", config)
        _registrar_ultimo_id(cur, int(ultimo_id_local or 0))

        lidos_p = [tuple(r.values()) for r in _ler_pedidos(cur)]
        lidos_c = [(i, r["Nome"], r["Contato"], r["Observacoes"]) for i, r in enumerate(_ler_clientes(cur), 1)]
        if sorted(lidos_p) != sorted(enviados_p) or lidos_c != enviados_c:
            raise ValueError("A releitura do banco divergiu dos dados enviados. Nada foi alterado.")
        for tabela in ("pedidos", "clientes", "config"):
            _gravar_meta(cur, f"rev_{tabela}", 1)
        _gravar_meta(cur, "migrado", True)
    _ativo.clear()
    return len(enviados_p), len(enviados_c)


def status():
    """Resumo para a tela de Manutenção. Nunca levanta exceção."""
    if not configurado():
        return {"configurado": False}
    try:
        with transacao() as cur:
            cur.execute("select count(*) from pedidos")
            n_p = cur.fetchone()[0]
            cur.execute("select count(*) from clientes")
            n_c = cur.fetchone()[0]
            return {"configurado": True, "conectado": True, "migrado": bool(_meta(cur, "migrado", False)),
                    "pedidos": n_p, "clientes": n_c, "backup": _meta(cur, "backup_sheets")}
    except Exception as e:
        return {"configurado": True, "conectado": False, "erro": str(e)[:200]}
