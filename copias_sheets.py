"""Duas cópias alternadas. Publicar o índice é a última escrita da transação."""
import hashlib
import json

import gspread
import pandas as pd

from config import agora_brasil
from integridade import ultimo_id_registrado


class LivroMemo:
    """Planilha com as abas lidas uma vez por sincronização.

    No gspread, cada planilha.worksheet(nome) busca os metadados de novo (uma ida
    ao Google). Um backup pedia ~10 dessas buscas; aqui é uma só. As leituras e
    gravações de dados continuam indo direto ao Sheets, com as mesmas conferências.
    """

    def __init__(self, livro):
        self._livro = livro
        self._abas = None
        self._completo = False

    def _carregar(self):
        if self._abas is None:
            self._abas = {}
            listar = getattr(self._livro, 'worksheets', None)
            if callable(listar):
                self._abas = {ws.title: ws for ws in listar()}
                self._completo = True

    def worksheet(self, nome):
        self._carregar()
        if nome not in self._abas:
            if self._completo:
                raise gspread.WorksheetNotFound(nome)
            self._abas[nome] = self._livro.worksheet(nome)
        return self._abas[nome]

    def add_worksheet(self, *args, **kwargs):
        self._carregar()
        ws = self._livro.add_worksheet(*args, **kwargs)
        nome = kwargs.get('title') or (args[0] if args else getattr(ws, 'title', None))
        self._abas[nome] = ws
        return ws

    def __getattr__(self, nome):
        return getattr(self._livro, nome)


def aba(planilha, nome, criar=False):
    try:
        return planilha.worksheet(nome)
    except gspread.WorksheetNotFound:
        return planilha.add_worksheet(nome, rows=10, cols=1) if criar else None


def resumo(linhas):
    return hashlib.sha256(json.dumps(linhas, ensure_ascii=False).encode()).hexdigest()


def indice(planilha):
    ws = aba(planilha, 'Backup_Indice')
    if ws is None:
        return None
    dados = ws.get_all_values()
    if not dados:
        return None  # Primeira publicação interrompida antes de confirmar.
    meta = json.loads(dados[0][0])
    if meta['slot'] not in (0, 1):
        raise ValueError('Índice de backup inválido.')
    return meta


_LER = object()


def publicar(planilha, pedidos, clientes, config, anterior=_LER):
    """Grava a cópia no slot livre e só então aponta o índice para ela.
    `anterior` evita reler o índice quando quem chama acabou de lê-lo."""
    if anterior is _LER:
        anterior = indice(planilha)
    slot = 1 - anterior['slot'] if anterior else 0
    linhas = []
    for tabela in (pedidos, clientes):
        dados = tabela.fillna('').astype(str)
        for row in [list(dados.columns), *dados.values.tolist()]:
            linhas.append([json.dumps(row, ensure_ascii=False)])
    ws = aba(planilha, f'Backup_Dados_{slot}', criar=True)
    if ws.row_count < len(linhas):
        ws.resize(rows=len(linhas))
    faixa = f'A1:A{len(linhas)}'
    ws.update(range_name=faixa, values=linhas, raw=True)
    if ws.get(faixa) != linhas:
        raise ValueError('A releitura do backup divergiu dos dados enviados.')
    meta = dict(slot=slot, pedidos=len(pedidos), clientes=len(clientes), hash=resumo(linhas),
                data=agora_brasil().strftime('%d/%m/%Y %H:%M:%S'), config=config,
                ultimo_id=max(ultimo_id_registrado(),
                              anterior['ultimo_id'] if anterior else 0,
                              int(pd.to_numeric(pedidos.ID_Pedido).max()) if len(pedidos) else 0))
    aba(planilha, 'Backup_Indice', criar=True).update(range_name='A1', values=[[json.dumps(meta)]], raw=True)
    if indice(planilha) != meta:
        raise ValueError('O Sheets não confirmou o índice do backup.')
    return meta


def ler(planilha, meta):
    n = meta['pedidos'] + 1
    total = n + meta['clientes'] + 1
    linhas = planilha.worksheet(f"Backup_Dados_{meta['slot']}").get(f'A1:A{total}')
    if len(linhas) != total or resumo(linhas) != meta['hash']:
        raise ValueError('Cópia confirmada incompleta ou alterada. Recuperação interrompida.')
    rows = [json.loads(celula[0]) for celula in linhas]
    return pd.DataFrame(rows[1:n], columns=rows[0]), pd.DataFrame(rows[n+1:], columns=rows[n])


def conferir_legado(planilha, pedidos, clientes):
    ws = aba(planilha, 'Backups_Log')
    for row in reversed(ws.get_all_values() if ws is not None else []):
        if len(row) >= 4 and row[1] == 'Backup confirmado':
            if (len(pedidos), len(clientes)) != (int(row[2]), int(row[3])):
                raise ValueError('As contagens das abas divergem do último backup confirmado. Confira o histórico de versões do Sheets.')
            return row[0]
    return 'data de confirmação indisponível'
