"""
Funções utilitárias: validação, formatação, badges HTML, cálculos.
"""

import re
import html
import urllib.parse
import pandas as pd
from datetime import date, datetime, time
import time as time_module


def safe_html(texto):
    """Escapa texto vindo do usuário antes de interpolar em HTML."""
    if texto is None:
        return ""
    return html.escape(str(texto), quote=True)

from config import (
    logger, hoje_brasil,
    obter_preco_base
)

# ==============================================================================
# VALIDAÇÕES
# ==============================================================================
def limpar_telefone(telefone):
    """Extrai apenas dígitos do telefone."""
    if not telefone:
        return ""
    return re.sub(r'\D', '', str(telefone))

def formatar_telefone(telefone):
    """'79991532277' -> '(79) 99153-2277'. Formatos inesperados voltam só com os dígitos."""
    d = limpar_telefone(telefone)
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    return d

def validar_telefone(telefone):
    """Valida e formata telefone brasileiro."""
    limpo = limpar_telefone(telefone)

    if not limpo:
        return "", None

    if limpo.startswith("55") and len(limpo) > 11:
        limpo = limpo[2:]

    if len(limpo) == 10:
        return limpo, None
    elif len(limpo) == 11:
        return limpo, None
    elif len(limpo) == 8 or len(limpo) == 9:
        return limpo, "⚠️ Falta o DDD no telefone"
    elif len(limpo) > 0:
        return limpo, f"⚠️ Telefone com formato incomum ({len(limpo)} dígitos)"

    return "", None

def validar_quantidade(valor, nome_campo):
    """Valida quantidades com tratamento de erros específico."""
    try:
        if valor is None or valor == "":
            return 0.0, None

        v = float(str(valor).replace(",", "."))

        if v < 0:
            logger.warning(f"{nome_campo} negativo: {v}, ajustando para 0")
            return 0.0, f"⚠️ {nome_campo} não pode ser negativo. Ajustado para 0."

        if v > 999:
            logger.warning(f"{nome_campo} muito alto: {v}, limitando a 999")
            return 999.0, f"⚠️ {nome_campo} muito alto. Limitado a 999."

        return round(v, 1), None

    except (ValueError, TypeError) as e:
        logger.error(f"Erro ao validar {nome_campo}: {valor} - {e}")
        return 0.0, f"❌ Valor inválido em {nome_campo}. Ajustado para 0."
    except Exception as e:
        logger.error(f"Erro inesperado ao validar {nome_campo}: {e}", exc_info=True)
        return 0.0, f"❌ Erro ao processar {nome_campo}. Ajustado para 0."

def validar_desconto(valor):
    """Valida desconto entre 0 e 100."""
    try:
        if valor is None or valor == "":
            return 0.0, None

        v = float(str(valor).replace(",", "."))

        if v < 0:
            logger.warning(f"Desconto negativo: {v}, ajustando para 0")
            return 0.0, "⚠️ Desconto não pode ser negativo."

        if v > 100:
            logger.warning(f"Desconto muito alto: {v}, limitando a 100")
            return 100.0, "⚠️ Desconto limitado a 100%."

        return round(v, 2), None

    except (ValueError, TypeError) as e:
        logger.error(f"Erro ao validar desconto: {valor} - {e}")
        return 0.0, "❌ Desconto inválido."
    except Exception as e:
        logger.error(f"Erro inesperado ao validar desconto: {e}", exc_info=True)
        return 0.0, "❌ Erro ao processar desconto."

def validar_entrada(valor):
    """Valida valor de entrada (pagamento antecipado): float >= 0."""
    try:
        if valor is None or valor == "":
            return 0.0, None

        v = float(str(valor).replace(",", "."))

        if v < 0:
            logger.warning(f"Entrada negativa: {v}, ajustando para 0")
            return 0.0, "⚠️ Entrada não pode ser negativa."

        return round(v, 2), None

    except (ValueError, TypeError) as e:
        logger.error(f"Erro ao validar entrada: {valor} - {e}")
        return 0.0, "❌ Entrada inválida."
    except Exception as e:
        logger.error(f"Erro inesperado ao validar entrada: {e}", exc_info=True)
        return 0.0, "❌ Erro ao processar entrada."

def _limite_entrega(hoje):
    """Um ano à frente (em 29/02, vai até 28/02 do ano seguinte)."""
    try:
        return hoje.replace(year=hoje.year + 1)
    except ValueError:
        return hoje.replace(year=hoje.year + 1, day=28)


def problema_data_entrega(data):
    """Motivo para recusar a data de um pedido novo, ou None se ela serve.

    Pedido novo nunca tem a data trocada pelo app: ou vale a escolhida, ou não grava.
    """
    if not isinstance(data, date):
        return "❌ Escolha a data de entrega, com o ano em quatro números."
    hoje = hoje_brasil()
    if data.year < 1000:
        return "❌ Digite o ano da entrega com quatro números (por exemplo, " + str(hoje.year) + ")."
    if data < hoje:
        return f"❌ A data {data.strftime('%d/%m/%Y')} já passou. Confira o dia, o mês e o ano da entrega."
    if data > _limite_entrega(hoje):
        return f"❌ A data {data.strftime('%d/%m/%Y')} está a mais de um ano. Confira o ano da entrega."
    return None


def validar_data_pedido(data, permitir_passado=False):
    """Valida data do pedido."""
    try:
        if data is None:
            logger.info("Data não informada, usando hoje")
            return hoje_brasil(), "⚠️ Data não informada. Usando hoje."

        if isinstance(data, str):
            data = pd.to_datetime(data, errors='coerce').date()
        elif isinstance(data, datetime):
            data = data.date()
        elif not isinstance(data, date):
            raise ValueError(f"Tipo de data inválido: {type(data)}")

        hoje = hoje_brasil()

        if not permitir_passado and data < hoje:
            logger.warning(f"Data no passado: {data}")
            return data, "⚠️ Data no passado (permitido para edição)."

        limite = _limite_entrega(hoje)
        if data > limite:
            logger.warning(f"Data muito distante: {data}, ajustando para {limite}")
            return limite, "⚠️ Data muito distante. Ajustada para 1 ano."

        return data, None

    except (ValueError, TypeError) as e:
        logger.error(f"Erro ao validar data: {data} - {e}")
        return hoje_brasil(), "❌ Data inválida. Usando hoje."
    except Exception as e:
        logger.error(f"Erro inesperado ao validar data: {e}", exc_info=True)
        return hoje_brasil(), "❌ Erro ao processar data. Usando hoje."

def validar_hora(hora):
    """Valida e normaliza hora."""
    try:
        if hora is None or hora == "" or str(hora).lower() in ["nan", "nat", "none"]:
            return time(12, 0), None

        if isinstance(hora, time):
            return hora, None

        hora_str = str(hora).strip()

        for fmt in ["%H:%M", "%H:%M:%S", "%I:%M %p"]:
            try:
                return datetime.strptime(hora_str, fmt).time(), None
            except ValueError:
                continue

        parsed = pd.to_datetime(hora_str, errors='coerce')
        if not pd.isna(parsed):
            return parsed.time(), None

        return time(12, 0), f"⚠️ Hora '{hora}' inválida. Usando 12:00."
    except Exception as e:
        return time(12, 0), "⚠️ Erro na hora: usando 12:00."

def limpar_hora_rigoroso(h):
    """Limpa hora de forma rigorosa (compatibilidade)."""
    hora, _ = validar_hora(h)
    return hora

# ==============================================================================
# CÁLCULOS
# ==============================================================================
def gerar_id_sequencial(df):
    """Gera próximo ID sequencial."""
    try:
        if df is None or df.empty:
            logger.info("DataFrame vazio, iniciando ID com 1")
            return 1

        ids_numericos = pd.to_numeric(df['ID_Pedido'], errors='coerce').fillna(0).astype(int)
        ids_validos = ids_numericos[ids_numericos > 0]

        if ids_validos.empty:
            logger.warning("Nenhum ID válido encontrado, iniciando com 1")
            return 1

        max_id = int(ids_validos.max())
        novo_id = max_id + 1

        logger.info(f"Novo ID gerado: {novo_id}")
        return novo_id

    except Exception as e:
        logger.error(f"Erro ao gerar ID sequencial: {e}", exc_info=True)
        fallback_id = int(time_module.time() * 1000) % 1000000
        logger.warning(f"Usando ID fallback baseado em timestamp: {fallback_id}")
        return fallback_id

def calcular_total(caruru, bobo, desconto):
    """Calcula total com validação."""
    try:
        c, msg_c = validar_quantidade(caruru, "Caruru")
        b, msg_b = validar_quantidade(bobo, "Bobó")
        d, msg_d = validar_desconto(desconto)

        if msg_c:
            logger.warning(f"Validação caruru: {msg_c}")
        if msg_b:
            logger.warning(f"Validação bobó: {msg_b}")
        if msg_d:
            logger.warning(f"Validação desconto: {msg_d}")

        preco_atual = obter_preco_base()
        subtotal = (c + b) * preco_atual
        total = subtotal * (1 - d / 100)

        resultado = round(total, 2)
        logger.info(f"Total calculado: R$ {resultado} (Caruru: {c}, Bobó: {b}, Desconto: {d}%, Preço: R$ {preco_atual})")
        return resultado

    except Exception as e:
        logger.error(f"Erro ao calcular total: {e}", exc_info=True)
        raise ValueError('Preço ou total não confirmado. Recarregue a configuração antes de salvar.') from e

def gerar_link_whatsapp(telefone, mensagem):
    """Gera link do WhatsApp com validação."""
    tel_limpo = limpar_telefone(telefone)
    if len(tel_limpo) < 10:
        return None

    msg_encoded = urllib.parse.quote(mensagem)
    return f"https://wa.me/55{tel_limpo}?text={msg_encoded}"

# ==============================================================================
# BADGES E FORMATAÇÃO HTML
# ==============================================================================
from icones import svg as _svg

# Selos no padrão do guia visual: cor + ícone + palavra (estilo inline, funciona em
# qualquer tela). Cores espelham o .streamlit/config.toml.
# Regra: cor = estado ou dinheiro; ícone = característica. Azul aguardando, amarelo em
# andamento/parcial, verde concluído/pago, vermelho devendo/erro, cinza cancelado.
# Marcas (Delivery, Vegano, Extra, Obs.) são neutras para não parecerem estado.
_SELO = ("display:inline-flex;align-items:center;gap:6px;border-radius:999px;"
         "padding:4px 12px 4px 8px;font-weight:800;font-size:0.84rem;white-space:nowrap;line-height:1.4;")
_MARCA = ("display:inline-flex;align-items:center;gap:4px;font-size:0.8rem;font-weight:800;"
          "white-space:nowrap;margin-right:8px;vertical-align:middle;")
_NEUTRO = "#6B5A50"
_STATUS = {
    "🔴 Pendente": ("Pendente", "relogio", "#E1ECFD", "#1756B0"),
    "🟡 Em Produção": ("Em produção", "panela", "#FFF1C6", "#8A5A00"),
    "✅ Entregue": ("Entregue", "ok", "#E3F5E5", "#1F6A2C"),
    "🚫 Cancelado": ("Cancelado", "cancelado", "#EEF0F2", "#4B5260"),
}
_PAGAMENTO = {
    "PAGO": ("Pago", "ok", "#E3F5E5", "#1F6A2C"),
    "NÃO PAGO": ("Não pago", "relogio", "#FDE4E8", "#B3263A"),
    "METADE": ("Metade", "moeda", "#FFF1C6", "#8A5A00"),
}


def _selo(texto, icone, fundo, tinta):
    ic = _svg(icone, 17) if icone else ""
    return f'<span style="{_SELO}background:{fundo};color:{tinta}">{ic}{texto}</span>'


def _marca(texto, icone, tinta):
    return f'<span style="{_MARCA}color:{tinta}">{_svg(icone, 15)}{texto}</span>'


def get_status_badge(status):
    """Selo do status do pedido: ícone, cor e palavra."""
    texto, icone, fundo, tinta = _STATUS.get(status, (safe_html(status), None, "#EEF0F2", "#4B5260"))
    return _selo(texto, icone, fundo, tinta)

def get_pagamento_badge(pagamento):
    """Selo do status de pagamento."""
    texto, icone, fundo, tinta = _PAGAMENTO.get(pagamento, (safe_html(pagamento), None, "#EEF0F2", "#4B5260"))
    return _selo(texto, icone, fundo, tinta)

def get_saldo_html(pedido):
    """Quanto falta pagar, já descontada a entrada: verde se quitado, amarelo se
    parte foi paga, vermelho se nada foi pago. Mesma regra do recibo (financeiro.py)."""
    from financeiro import resumo_pagamento
    estilo = "font-weight:800;font-size:0.84rem;white-space:nowrap;color:"
    if "Cancelado" in str(pedido.get("Status", "")):
        return f'<small style="{estilo}#6B5A50">Cancelado</small>'
    _total, recebido, saldo = resumo_pagamento(pedido)
    if saldo <= 0:
        return f'<small style="{estilo}#1F6A2C">Pago</small>'
    cor = "#8A5A00" if recebido > 0 else "#B3263A"
    return f'<small style="{estilo}{cor}">Falta {formatar_valor_br(saldo)}</small>'

def get_obs_icon(observacoes):
    """Marca discreta quando o pedido tem observações."""
    if observacoes and str(observacoes).strip() and str(observacoes).strip() != "nan":
        return _marca("Obs.", "nota", _NEUTRO)
    return ""

def get_extra_badge(extra):
    """Marca de pedido extra (lilás)."""
    return _marca("Extra", "estrela", _NEUTRO) if extra else ""

def get_vegano_badge(vegano):
    """Marca de pedido vegano (verde)."""
    return _marca("Vegano", "folha", _NEUTRO) if vegano else ""

def get_congelado_badge(congelado):
    """Marca de pedido congelado (neutra, ícone de floco)."""
    return _marca("Congelado", "floco", _NEUTRO) if congelado else ""

def get_delivery_badge(delivery):
    """Marca de pedido com delivery (azul)."""
    return _marca("Delivery", "moto", _NEUTRO) if delivery else ""

def formatar_valor_br(valor):
    """Formata valor para padrão brasileiro."""
    valor_formatado = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {valor_formatado}"

def get_valor_destaque(valor):
    """Valor monetário em destaque."""
    return f'<span style="font-weight:800;font-size:1.02rem;color:#2A1A12;white-space:nowrap">{formatar_valor_br(valor)}</span>'

def get_whatsapp_link(contato, texto=""):
    """Retorna link HTML clicável para WhatsApp."""
    if not contato or str(contato).strip() in ["", "nan", "None"]:
        return "Não informado"

    numero_limpo = ''.join(filter(str.isdigit, str(contato)))

    if len(numero_limpo) == 11:
        numero_limpo = f"55{numero_limpo}"
    elif len(numero_limpo) == 10:
        numero_limpo = f"55{numero_limpo}"

    if not texto:
        texto = contato

    return f'<a href="https://wa.me/{numero_limpo}" target="_blank" style="color: #25D366; text-decoration: none; font-weight: 600;">📱 {texto}</a>'

def campo_kg(valor):
    """Argumentos do number_input de quilos: inteiro, ou meio em meio quilo quando o
    pedido já tem fração (importado), para a edição não arredondar sozinha."""
    from telegram_format import _num
    v = min(max(_num(valor), 0.0), 999.0)
    if v == int(v):
        return dict(min_value=0, max_value=999, step=1, value=int(v))
    return dict(min_value=0.0, max_value=999.0, step=0.5, value=v, format="%.2f")


def descrever_itens(pedido):
    """'2 kg de caruru e 1 kg de bobó', com o desconto quando houver."""
    from telegram_format import kg
    caruru, bobo = kg(pedido.get('Caruru', 0)), kg(pedido.get('Bobo', 0))
    texto = " e ".join(i for i in (f"{caruru} kg de caruru" if caruru != "0" else "",
                                   f"{bobo} kg de bobó" if bobo != "0" else "") if i) or "Sem itens"
    try:
        desconto = float(pedido.get('Desconto', 0) or 0)
    except (TypeError, ValueError):
        desconto = 0
    return texto + (f", {desconto:.0f}% de desconto" if desconto else "")


def cliente_html(pedido, meta):
    """Célula do cliente nas listas de pedidos: linha curta (só no celular), nome,
    itens em kg e marcas neutras (Delivery, Congelado, Vegano, Extra, Obs.)."""
    marcas = (get_delivery_badge(pedido.get('Delivery', False))
              + get_congelado_badge(pedido.get('Congelado', False)) + get_vegano_badge(pedido.get('Vegano', False))
              + get_extra_badge(pedido.get('Extra', False)) + get_obs_icon(pedido.get('Observacoes', '')))
    return (f'<div class="cli"><span class="meta">{meta}</span>'
            f'<strong>{safe_html(pedido["Cliente"])}</strong><small>{safe_html(descrever_itens(pedido))}</small>'
            f'{"<div>" + marcas + "</div>" if marcas else ""}</div>')
