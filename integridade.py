"""Validação compartilhada pelas importações, gravações e recuperação."""
import math
from datetime import date, datetime
from pathlib import Path
import json
import unicodedata

import pandas as pd

from config import COLUNAS_PEDIDOS_OBRIGATORIAS
from storage import escrever_json, revisao


def nome_busca(valor):
    return ''.join(c for c in unicodedata.normalize('NFD', str(valor).strip().casefold())
                   if not unicodedata.combining(c))



def contem_busca(textos, termo):
    """Máscara das linhas que têm todas as palavras do termo, sem ligar para acento,
    maiúscula ou ordem ("lucia ana" encontra "ANA LÚCIA")."""
    palavras = nome_busca(termo).split()
    return textos.map(nome_busca).map(lambda t: all(p in t for p in palavras)).astype(bool)


def busca_pedido(df, termo):
    """Linhas cujo cliente ou número de pedido combina com o termo ("#12" ou "12")."""
    numero = str(termo).strip().lstrip('#')
    por_numero = df['ID_Pedido'].astype(str).str.contains(numero, regex=False) if numero else False
    return df[contem_busca(df['Cliente'], termo) | por_numero]


def data_pedido(valor):
    if pd.isna(valor):
        raise ValueError('data ausente')
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    try:
        return datetime.strptime(texto, '%d/%m/%Y' if '/' in texto else '%Y-%m-%d').date()
    except ValueError:
        raise ValueError(f"data inválida: '{texto}'" if texto else 'data ausente') from None


def validar_pedidos(df):
    faltam = set(COLUNAS_PEDIDOS_OBRIGATORIAS) - set(df.columns)
    if faltam:
        raise ValueError('Cabeçalho de pedidos incompleto: ' + ', '.join(sorted(faltam)))
    df = df.copy()
    vistos = set()
    for linha, (_, row) in enumerate(df.iterrows(), 2):
        try:
            numero = float(row.ID_Pedido)
            if not numero.is_integer() or numero <= 0 or int(numero) in vistos:
                raise ValueError('ID_Pedido inválido ou duplicado')
            vistos.add(int(numero))
            data_pedido(row.Data)
            for campo in ('Caruru', 'Bobo', 'Valor', 'Desconto', 'Entrada'):
                if campo == 'Entrada' and (campo not in row or pd.isna(row[campo]) or row[campo] == ''):
                    continue
                try:
                    n = float(row[campo])
                except (TypeError, ValueError):
                    raise ValueError(f'{campo} inválido') from None
                if not math.isfinite(n) or n < 0:
                    raise ValueError(f'{campo} inválido')
        except (ValueError, TypeError, OverflowError) as erro:
            raise ValueError(f'Linha {linha}: {erro}') from erro
    df['Data'] = df['Data'].map(data_pedido)
    return df


def meta_local():
    p = Path('.caruru-integridade.json')
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}


def atualizar_meta(**campos):
    meta = meta_local()
    meta.update(campos)
    escrever_json('.caruru-integridade.json', meta)


def registrar_tabela(arquivo, df):
    atualizar_meta(**{arquivo: revisao(arquivo) if df.empty else None})


def ultimo_id_registrado():
    """Maior número de pedido já usado (nunca reaproveitar após excluir)."""
    import banco
    if banco.ativo():
        return banco.ultimo_id()
    return meta_local().get('ultimo_id', 0)


def registrar_ultimo_id(numero):
    import banco
    if banco.ativo():
        banco.registrar_ultimo_id(numero)
    elif int(numero) > meta_local().get('ultimo_id', 0):
        atualizar_meta(ultimo_id=int(numero))


def precisa_recuperar(arquivo, df):
    import banco
    if banco.ativo():
        return False  # O banco não hiberna: tabela vazia é estado real, não perda.
    return not Path(arquivo).is_file() or (df.empty and meta_local().get(arquivo) != revisao(arquivo))


def combinar_sobrevivente(local, remoto, chave):
    """Preserva o conteúdo local e recupera registros só presentes na nuvem."""
    if chave == 'ID_Pedido':
        remoto = validar_pedidos(remoto)
        existentes = set(pd.to_numeric(local[chave]))
        adicionais = remoto[~pd.to_numeric(remoto[chave]).isin(existentes)]
    else:
        existentes = set(local[chave].str.strip().str.casefold())
        adicionais = remoto[~remoto[chave].str.strip().str.casefold().isin(existentes)]
    return pd.concat([local, adicionais], ignore_index=True) if len(adicionais) else local
