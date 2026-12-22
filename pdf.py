"""
Geração de PDFs: recibos, relatórios, lista de clientes.
"""

import os
import io
from datetime import time
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors

from config import logger, agora_brasil, CHAVE_PIX, obter_preco_base
from utils import formatar_valor_br
from telegram_format import kg

# ==============================================================================
# PDF GENERATOR
# ==============================================================================
def desenhar_cabecalho(p, titulo):
    """Desenha cabeçalho padrão no PDF."""
    if os.path.exists("logo.png"):
        try:
            p.drawImage("logo.png", 20, 750, width=100, height=50, mask='auto', preserveAspectRatio=True)
        except Exception:
            pass
    p.setFont("Helvetica-Bold", 16)
    p.drawString(150, 775, "Cantinho do Caruru")
    p.setFont("Helvetica", 10)
    p.drawString(150, 760, "Comprovante / Relatório")
    p.setFont("Helvetica-Bold", 14)
    p.drawRightString(570, 765, titulo)
    p.setLineWidth(1)
    p.line(20, 740, 570, 740)

def gerar_recibo_pdf(dados):
    """Comprovante com total, valor recebido e saldo, sem quitação indevida."""
    from xml.sax.saxutils import escape
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from financeiro import resumo_pagamento, preco_contratado

    try:
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=36, leftMargin=36,
                                topMargin=36, bottomMargin=42)
        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle('Marca', parent=styles['Title'], textColor=colors.HexColor('#9a3412'), alignment=0))
        styles.add(ParagraphStyle('Texto', parent=styles['BodyText'], leading=15, spaceAfter=8))
        def par(text, style='Texto'):
            return Paragraph(escape(str(text)), styles[style])
        total, recebido, saldo = resumo_pagamento(dados)
        quitado = saldo == 0
        titulo = 'Recibo de pagamento' if quitado else 'Comprovante do pedido'
        story = [par('Cantinho do Caruru', 'Marca'), par(titulo, 'Heading2'),
                 par(f"Pedido #{dados.get('ID_Pedido', 'NOVO')}"),
                 par(f"Cliente: {dados.get('Cliente', '')}"),
                 par(f"WhatsApp: {dados.get('Contato', '')}")]
        dt = dados.get('Data')
        data = dt.strftime('%d/%m/%Y') if hasattr(dt, 'strftime') else str(dt or '')
        hr = dados.get('Hora')
        hora = hr.strftime('%H:%M') if isinstance(hr, time) else str(hr or '')[:5]
        story += [par(f'Data: {data} | Horário: {hora}'), Spacer(1, 12)]
        preco = preco_contratado(dados)
        linhas = [['Item', 'Quantidade', 'Preço por kg']]
        for campo, nome in [('Caruru', 'Caruru Tradicional'), ('Bobo', 'Bobó de Camarão')]:
            qtd = float(dados.get(campo, 0) or 0)
            if qtd > 0:
                linhas.append([nome, f'{qtd:g} kg', formatar_valor_br(preco) if preco is not None else 'Não disponível'])
        tabela = Table(linhas, colWidths=[260, 115, 148], hAlign='LEFT')
        tabela.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#fff1e8')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 10),
            ('TOPPADDING', (0, 0), (-1, -1), 10),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
            ('LINEBELOW', (0, 0), (-1, -1), 0.5, colors.HexColor('#e5e7eb')),
        ]))
        story += [tabela, Spacer(1, 16), par(f"Desconto: {float(dados.get('Desconto', 0) or 0):g}%"),
                  par(f'Total do pedido: {formatar_valor_br(total)}', 'Heading3'),
                  par(f'Valor recebido: {formatar_valor_br(recebido)}'),
                  par(f'Saldo a pagar: {formatar_valor_br(saldo)}', 'Heading3')]
        if quitado:
            story += [par('Situação: quitado'),
                      par(f'Declaramos o recebimento de {formatar_valor_br(recebido)}, dando plena quitação deste pedido.')]
        elif recebido > 0:
            story += [par('Situação: pagamento parcial'),
                      par(f'Declaramos o recebimento parcial de {formatar_valor_br(recebido)}. '
                          f'Permanece em aberto o saldo de {formatar_valor_br(saldo)}. Este documento não comprova quitação integral.')]
        else:
            story += [par('Situação: pagamento pendente'),
                      par('Este documento registra o pedido e não comprova recebimento de pagamento.')]
        if saldo > 0:
            story.append(par(f'PIX para pagamento do saldo: {CHAVE_PIX}'))
        if dados.get('Observacoes'):
            story += [Spacer(1, 12), par(f"Observações: {dados['Observacoes']}")]
        story += [Spacer(1, 20), par(f"Emitido em: {agora_brasil().strftime('%d/%m/%Y %H:%M')}")]
        doc.build(story)
        buffer.seek(0)
        return buffer
    except Exception as e:
        logger.error(f'Erro gerar recibo PDF: {e}', exc_info=True)
        return None

def gerar_relatorio_pdf(df_filtrado, titulo_relatorio):
    """Gera relatório geral em PDF."""
    try:
        buffer = io.BytesIO()
        p = canvas.Canvas(buffer, pagesize=A4)
        y = 700
        desenhar_cabecalho(p, titulo_relatorio)

        p.setFont("Helvetica-Bold", 9)
        cols = [20, 45, 85, 235, 270, 310, 370, 440, 515]
        hdrs = ["ID", "Data", "Cliente", "Car", "Bob", "Valor", "Status", "Pagto", "Hora"]
        for x, h in zip(cols, hdrs):
            p.drawString(x, y, h)
        y -= 20
        p.setFont("Helvetica", 8)
        total = 0
        total_caruru = 0
        total_bobo = 0
        cancelados = 0

        for _, row in df_filtrado.iterrows():
            if y < 60:
                p.showPage()
                desenhar_cabecalho(p, titulo_relatorio)
                y = 700
                p.setFont("Helvetica-Bold", 9)
                for x, h in zip(cols, hdrs):
                    p.drawString(x, y, h)
                y -= 20
                p.setFont("Helvetica", 8)

            d_s = row['Data'].strftime('%d/%m') if hasattr(row['Data'], 'strftime') else ""
            h_s = row['Hora'].strftime('%H:%M') if isinstance(row['Hora'], time) else str(row['Hora'])[:5] if row['Hora'] else ""
            st_cl = str(row['Status']).replace("🔴", "").replace("✅", "").replace("🟡", "").replace("🚫", "").strip()[:12]

            p.drawString(20, y, str(row.get('ID_Pedido', '')))
            p.drawString(45, y, d_s)
            p.drawString(85, y, str(row.get('Cliente', ''))[:24])
            p.drawString(235, y, f"{kg(row.get('Caruru', 0))}kg")
            p.drawString(270, y, f"{kg(row.get('Bobo', 0))}kg")
            valor_formatado = f"{row.get('Valor', 0):.2f}".replace(".", ",")
            p.drawString(310, y, valor_formatado)
            p.drawString(370, y, st_cl)
            p.drawString(440, y, str(row.get('Pagamento', ''))[:10])
            p.drawString(515, y, h_s)

            if "Cancelado" in str(row['Status']):  # listado, mas fora dos totais
                cancelados += 1
            else:
                total += row.get('Valor', 0)
                total_caruru += row.get('Caruru', 0)
                total_bobo += row.get('Bobo', 0)
            y -= 12

        p.line(20, y, 570, y)
        p.setFont("Helvetica-Bold", 11)
        total_formatado = f"{total:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        p.drawString(310, y - 20, f"TOTAL GERAL: R$ {total_formatado}")
        p.setFont("Helvetica-Bold", 9)
        p.drawString(20, y - 20, f"Pedidos: {len(df_filtrado) - cancelados}" + (f" (+{cancelados} cancelado(s) fora dos totais)" if cancelados else ""))
        p.drawString(20, y - 35, f"Caruru: {kg(total_caruru)} kg")
        p.drawString(20, y - 50, f"Bobó: {kg(total_bobo)} kg")

        p.setFont("Helvetica-Oblique", 8)
        p.drawString(20, 30, f"Gerado em: {agora_brasil().strftime('%d/%m/%Y %H:%M')}")

        p.showPage()
        p.save()
        buffer.seek(0)
        return buffer
    except Exception as e:
        logger.error(f"Erro gerar relatório PDF: {e}")
        return None

def gerar_lista_clientes_pdf(df_clientes):
    """Gera PDF com lista de clientes."""
    try:
        buffer = io.BytesIO()
        p = canvas.Canvas(buffer, pagesize=A4)
        desenhar_cabecalho(p, "Lista de Clientes")

        y = 700
        p.setFont("Helvetica-Bold", 10)
        p.drawString(30, y, "NOME")
        p.drawString(220, y, "CONTATO")
        p.drawString(350, y, "OBSERVAÇÕES")
        y -= 5
        p.line(30, y, 565, y)
        y -= 15

        p.setFont("Helvetica", 9)
        for _, row in df_clientes.iterrows():
            if y < 50:
                p.showPage()
                desenhar_cabecalho(p, "Lista de Clientes")
                y = 700
                p.setFont("Helvetica-Bold", 10)
                p.drawString(30, y, "NOME")
                p.drawString(220, y, "CONTATO")
                p.drawString(350, y, "OBSERVAÇÕES")
                y -= 5
                p.line(30, y, 565, y)
                y -= 15
                p.setFont("Helvetica", 9)

            p.drawString(30, y, str(row.get('Nome', ''))[:28])
            p.drawString(220, y, str(row.get('Contato', ''))[:18])
            p.drawString(350, y, str(row.get('Observacoes', ''))[:30])
            y -= 12

        p.line(30, y, 565, y)
        p.setFont("Helvetica-Oblique", 8)
        p.drawString(30, 30, f"Total: {len(df_clientes)} clientes | Gerado em: {agora_brasil().strftime('%d/%m/%Y %H:%M')}")

        p.showPage()
        p.save()
        buffer.seek(0)
        return buffer
    except Exception as e:
        logger.error(f"Erro gerar PDF clientes: {e}")
        return None


# ==============================================================================
# ORÇAMENTO
# ==============================================================================
def _quebrar_texto(p, texto, fonte, tamanho, largura):
    """Quebra texto em linhas que caibam na largura dada."""
    lines = []
    words = texto.split()
    line = ""
    for word in words:
        test = f"{line} {word}".strip()
        if p.stringWidth(test, fonte, tamanho) < largura:
            line = test
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _valor_por_extenso(valor: float) -> str:
    """Converte valor em reais para texto por extenso (até R$ 999.999,99)."""
    _UNI = ["", "UM", "DOIS", "TRÊS", "QUATRO", "CINCO", "SEIS", "SETE", "OITO", "NOVE",
            "DEZ", "ONZE", "DOZE", "TREZE", "QUATORZE", "QUINZE", "DEZESSEIS",
            "DEZESSETE", "DEZOITO", "DEZENOVE"]
    _DEZ = ["", "", "VINTE", "TRINTA", "QUARENTA", "CINQUENTA", "SESSENTA", "SETENTA", "OITENTA", "NOVENTA"]
    _CEN = ["", "CENTO", "DUZENTOS", "TREZENTOS", "QUATROCENTOS", "QUINHENTOS",
            "SEISCENTOS", "SETECENTOS", "OITOCENTOS", "NOVECENTOS"]

    def _grupo(n):
        """Converte 0-999 em lista de palavras."""
        if n == 0:
            return []
        partes = []
        if n >= 100:
            c = n // 100
            partes.append("CEM" if n == 100 else _CEN[c])
            n %= 100
        if n >= 20:
            partes.append(_DEZ[n // 10])
            n %= 10
        if n > 0:
            partes.append(_UNI[n])
        return partes

    try:
        # Em centavos inteiros: arredondar os reais à parte transformava 69,90 em 70 e 90.
        reais, centavos = divmod(int(round(float(valor) * 100)), 100)
    except Exception:
        return ""

    if reais == 0 and centavos == 0:
        return "ZERO REAIS"

    g_c = f"{' E '.join(_grupo(centavos))} {'CENTAVO' if centavos == 1 else 'CENTAVOS'}"
    if reais == 0:
        return g_c

    total_int = reais
    partes = []
    if reais >= 1000:
        m = reais // 1000
        g = _grupo(m)
        partes.append("MIL" if m == 1 else f"{' E '.join(g)} MIL")
        reais %= 1000
    if reais > 0:
        partes.extend(_grupo(reais))

    result = f"{' E '.join(partes)} {'REAL' if total_int == 1 else 'REAIS'}"

    if centavos > 0:
        result += f" E {g_c}"

    return result


def _brl(v: float) -> str:
    """Formata float em padrão brasileiro sem símbolo (ex.: 1.050,00)."""
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def gerar_orcamento_pdf(dados):
    """Gera orçamento em PDF no modelo Cantinho do Caruru."""
    try:
        buffer = io.BytesIO()
        p = canvas.Canvas(buffer, pagesize=A4)
        W, H = A4  # 595 × 842

        CORAL = colors.HexColor('#E55740')
        CINZA_SEP = colors.HexColor('#CCCCCC')
        CINZA_ZEBRA = colors.HexColor('#F8F8F8')
        MARG = 25
        LARG = W - 2 * MARG  # 545

        # ── LOGO ──────────────────────────────────────────────────────
        logo_h = 67
        logo_w = 70
        logo_x = (W - logo_w) / 2
        logo_y = H - 25 - logo_h  # bottom-left of logo image
        if os.path.exists("logo.png"):
            try:
                p.drawImage("logo.png", logo_x, logo_y, width=logo_w, height=logo_h,
                            mask='auto', preserveAspectRatio=True)
            except Exception:
                pass

        # ── BANNER ────────────────────────────────────────────────────
        ban_y = logo_y - 2         # top of banner = bottom of logo gap
        ban_h = 24
        p.setFillColor(CORAL)
        p.rect(MARG, ban_y - ban_h, LARG, ban_h, fill=1, stroke=0)
        p.setFillColor(colors.white)
        p.setFont("Helvetica-Bold", 18)
        p.drawCentredString(W / 2, ban_y - ban_h + 5, "P  E  D  I  D  O")

        # ── EMPRESA (esquerda) / CLIENTE (direita) ────────────────────
        bloco_y = ban_y - ban_h - 14  # first text line

        p.setFillColor(CORAL)
        p.setFont("Helvetica-Bold", 10)
        p.drawString(MARG, bloco_y, "CANTINHO DO CARURU")

        p.setFillColor(colors.black)
        p.setFont("Helvetica", 9)
        p.drawString(MARG, bloco_y - 14, "(79) 99929-6722")
        p.drawString(MARG, bloco_y - 27, "@cantinhodocaruru")

        cli_x = W / 2 + 15
        p.setFillColor(CORAL)
        p.setFont("Helvetica-Bold", 10)
        p.drawRightString(W - MARG, bloco_y, "CLIENTE:")

        cliente_nome = str(dados.get('Cliente', '')).strip().title()
        p.setFillColor(colors.black)
        p.setFont("Helvetica-Bold", 13)
        p.drawString(cli_x, bloco_y - 14, cliente_nome)

        p.setFont("Helvetica", 9)
        contato = str(dados.get('Contato', '')).strip()
        if contato:
            p.drawString(cli_x, bloco_y - 28, contato)

        endereco = str(dados.get('Endereco', '')).strip()
        if endereco:
            # wrap if long
            end_lines = _quebrar_texto(p, endereco, "Helvetica", 9, W - MARG - cli_x - 5)
            for i, ln in enumerate(end_lines[:2]):
                p.drawString(cli_x, bloco_y - 41 - i * 12, ln)

        # ── SEPARADOR ─────────────────────────────────────────────────
        sep_y = bloco_y - 56
        p.setStrokeColor(CINZA_SEP)
        p.setLineWidth(0.5)
        p.line(MARG, sep_y, W - MARG, sep_y)

        # ── TABELA PRODUTOS ───────────────────────────────────────────
        # Colunas (x): PRODUTO | QUANTIDADE | VALOR KG | TOTAL
        PC2 = 228   # início QUANTIDADE
        PC3 = 370   # início VALOR KG
        PC4 = 480   # início TOTAL

        HDR_H = 22
        ROW_H = 20

        tbl_top = sep_y - 8

        p.setFillColor(CORAL)
        p.rect(MARG, tbl_top - HDR_H, LARG, HDR_H, fill=1, stroke=0)
        p.setFillColor(colors.white)
        p.setFont("Helvetica-Bold", 9)
        hy = tbl_top - HDR_H + 7
        p.drawString(MARG + 10, hy, "PRODUTO")
        p.drawCentredString((PC2 + PC3) / 2, hy, "QUANTIDADE")
        p.drawCentredString((PC3 + PC4) / 2, hy, "VALOR KG")
        p.drawCentredString((PC4 + W - MARG) / 2, hy, "TOTAL")

        preco_atual = obter_preco_base()
        caruru = float(dados.get('Caruru', 0))
        bobo = float(dados.get('Bobo', 0))
        desconto = float(dados.get('Desconto', 0))

        itens = []
        if caruru > 0:
            itens.append(("CARURU", f"{int(caruru)} KG", preco_atual, caruru * preco_atual))
        if bobo > 0:
            itens.append(("BOBÓ DE CAMARÃO", f"{int(bobo)} KG", preco_atual, bobo * preco_atual))

        row_y = tbl_top - HDR_H
        for i, (nome, qtd, preco_kg, total_item) in enumerate(itens):
            row_y -= ROW_H
            p.setFillColor(CINZA_ZEBRA if i % 2 == 0 else colors.white)
            p.rect(MARG, row_y, LARG, ROW_H, fill=1, stroke=0)
            p.setFillColor(colors.black)
            p.setFont("Helvetica", 10)
            ty = row_y + 6
            p.drawString(MARG + 10, ty, nome)
            p.drawCentredString((PC2 + PC3) / 2, ty, qtd)
            p.drawCentredString((PC3 + PC4) / 2, ty, _brl(preco_kg))
            p.drawCentredString((PC4 + W - MARG) / 2, ty, _brl(total_item))
            # separadores verticais internos
            p.setStrokeColor(CINZA_SEP)
            p.setLineWidth(0.3)
            for cx in [PC2, PC3, PC4]:
                p.line(cx, row_y, cx, row_y + ROW_H)

        # borda da tabela
        p.setStrokeColor(CINZA_SEP)
        p.setLineWidth(0.5)
        p.rect(MARG, row_y, LARG, tbl_top - row_y, fill=0, stroke=1)

        # ── TABELA ENTREGA ────────────────────────────────────────────
        DC2 = 165   # início LOCAL
        DC3 = 415   # início HORÁRIO

        del_top = row_y - 10

        p.setFillColor(CORAL)
        p.rect(MARG, del_top - HDR_H, LARG, HDR_H, fill=1, stroke=0)
        p.setFillColor(colors.white)
        p.setFont("Helvetica-Bold", 9)
        dhy = del_top - HDR_H + 7
        p.drawCentredString((MARG + DC2) / 2, dhy, "DATA")
        p.drawCentredString((DC2 + DC3) / 2, dhy, "LOCAL")
        p.drawCentredString((DC3 + W - MARG) / 2, dhy, "HORÁRIO")

        del_row_y = del_top - HDR_H - ROW_H
        p.setFillColor(colors.white)
        p.rect(MARG, del_row_y, LARG, ROW_H, fill=1, stroke=0)
        p.setFillColor(colors.black)
        p.setFont("Helvetica", 10)
        dty = del_row_y + 6

        data = dados.get('Data')
        data_s = data.strftime('%d/%m/%Y') if hasattr(data, 'strftime') else str(data) if data else ""
        local_s = str(dados.get('Local', '')).strip()
        hora_s = str(dados.get('Hora', '')).strip()

        p.drawCentredString((MARG + DC2) / 2, dty, data_s)
        p.drawCentredString((DC2 + DC3) / 2, dty, local_s)
        p.drawCentredString((DC3 + W - MARG) / 2, dty, hora_s)

        p.setStrokeColor(CINZA_SEP)
        p.setLineWidth(0.3)
        for cx in [DC2, DC3]:
            p.line(cx, del_row_y, cx, del_row_y + ROW_H)
        p.setLineWidth(0.5)
        p.rect(MARG, del_row_y, LARG, del_top - del_row_y, fill=0, stroke=1)

        # ── SEÇÃO INFERIOR: OBS (esq) | TOTAL + PAGAMENTO (dir) ──────
        bot_top = del_row_y - 15
        subtotal_bruto = (caruru + bobo) * preco_atual
        desconto_valor = subtotal_bruto * desconto / 100
        total = subtotal_bruto - desconto_valor

        # Coluna direita
        rx = W / 2 + 10       # x início coluna direita
        rw = W - MARG - rx    # largura coluna direita (~238)

        # Caixa TOTAL
        tot_h = 42
        tot_y = bot_top - tot_h
        p.setStrokeColor(CINZA_SEP)
        p.setLineWidth(0.8)
        p.rect(rx, tot_y, rw, tot_h, fill=0, stroke=1)
        p.setFillColor(colors.black)
        p.setFont("Helvetica-Bold", 12)
        total_txt = f"TOTAL: {_brl(total)}"
        p.drawCentredString(rx + rw / 2, tot_y + tot_h / 2 - 4, total_txt)

        # Extenso abaixo da caixa
        extenso = _valor_por_extenso(total)
        ext_lines = _quebrar_texto(p, f"({extenso}).", "Helvetica-Oblique", 7, rw)
        ext_y = tot_y - 10
        p.setFont("Helvetica-Oblique", 7)
        p.setFillColor(colors.HexColor('#555555'))
        for ln in ext_lines:
            p.drawCentredString(rx + rw / 2, ext_y, ln)
            ext_y -= 9

        # Caixa FORMA DE PAGAMENTO
        forma_pag = str(dados.get('FormaPagamento', '')).strip()
        fpag_lines = _quebrar_texto(p, forma_pag, "Helvetica", 8.5, rw - 10) if forma_pag else []
        fpag_h = max(40, 18 + len(fpag_lines) * 11 + 8)
        fpag_y = ext_y - 8 - fpag_h
        p.setStrokeColor(CINZA_SEP)
        p.setLineWidth(0.8)
        p.rect(rx, fpag_y, rw, fpag_h, fill=0, stroke=1)
        # título
        p.setFillColor(CORAL)
        p.rect(rx, fpag_y + fpag_h - 16, rw, 16, fill=1, stroke=0)
        p.setFillColor(colors.white)
        p.setFont("Helvetica-Bold", 8)
        p.drawCentredString(rx + rw / 2, fpag_y + fpag_h - 11, "FORMA DE PAGAMENTO")
        # texto
        p.setFillColor(colors.black)
        p.setFont("Helvetica", 8.5)
        fpag_ty = fpag_y + fpag_h - 28
        for ln in fpag_lines:
            p.drawString(rx + 7, fpag_ty, ln)
            fpag_ty -= 11

        # Coluna esquerda: OBSERVAÇÕES
        obs = str(dados.get('Observacoes', '')).strip()
        if obs:
            p.setFillColor(CORAL)
            p.setFont("Helvetica-Bold", 10)
            p.drawString(MARG, bot_top, "OBSERVAÇÕES:")
            obs_y = bot_top - 15
            p.setFillColor(colors.black)
            p.setFont("Helvetica", 8.5)
            obs_lines = _quebrar_texto(p, obs, "Helvetica", 8.5, rx - MARG - 15)
            for ln in obs_lines:
                if obs_y < 35:
                    break
                p.drawString(MARG, obs_y, ln)
                obs_y -= 11

        # ── RODAPÉ ────────────────────────────────────────────────────
        p.setFont("Helvetica", 7)
        p.setFillColor(colors.grey)
        p.drawCentredString(W / 2, 18,
            f"Cantinho do Caruru  |  Emitido em: {agora_brasil().strftime('%d/%m/%Y %H:%M')}")

        p.showPage()
        p.save()
        buffer.seek(0)
        return buffer
    except Exception as e:
        logger.error(f"Erro gerar orçamento PDF: {e}", exc_info=True)
        return None
