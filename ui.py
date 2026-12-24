"""Identidade visual: estilo global e blocos de interface reutilizados pelas telas.

As cores-base vêm de .streamlit/config.toml. Aqui fica só o que o tema não cobre:
degradê e menu da lateral, cabeçalho das telas, cartões de indicadores, selos e
linhas de pedidos. Seletores usam data-testid estáveis; se o Streamlit mudar a
estrutura, o pior caso é perder o detalhe visual, nunca o conteúdo.
"""
import base64
from functools import lru_cache
from pathlib import Path

import streamlit as st

from icones import NOMES, svg

# (fundo, texto) de cada cor com significado; espelha o config.toml.
CORES = {
    'laranja': ('#FFE9DC', '#C94308'),
    'verde': ('#E3F5E5', '#1F6A2C'),
    'vermelho': ('#FDE4E8', '#B3263A'),
    'amarelo': ('#FFF1C6', '#8A5A00'),
    'azul': ('#E1ECFD', '#1756B0'),
    'violeta': ('#EFE7FB', '#5B3299'),
    'cinza': ('#EEF0F2', '#4B5260'),
    'neutro': ('#F3E9E0', '#6B5A50'),
}

_CSS = """
<style>
section[data-testid="stSidebar"]{background:linear-gradient(180deg,#C94308 0%,#A13506 100%)}
[data-testid="stSidebarContent"]{background:transparent}
.marca-lateral{display:flex;flex-direction:column;align-items:center;gap:10px;margin:0 0 4px}
.marca-lateral span{font-weight:700;font-size:14px;color:#fff}
.logo-c{border-radius:50%;background:#fff;overflow:hidden;display:grid;place-items:center;flex:none}
.logo-c img{width:100%;height:100%;object-fit:cover}
[data-testid="stSidebar"] [data-testid="stRadio"],[data-testid="stSidebar"] [data-testid="stRadioGroup"]{width:100%}
[data-testid="stSidebar"] [data-testid="stRadioGroup"]{align-items:stretch}
[data-testid="stSidebar"] [data-testid="stRadioGroup"]>div{width:100%}
[data-testid="stSidebar"] [data-testid="stRadioOption"]{display:flex;width:100%;align-self:stretch;box-sizing:border-box;padding:.5rem .75rem;margin:1px 0;border-radius:12px}
[data-testid="stSidebar"] [data-testid="stRadioOption"] [data-testid="stIconMaterial"]{font-size:1.25rem;margin-right:.35rem;vertical-align:-.25rem}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:hover{background:rgba(255,255,255,.13)}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"]{background:#FFE9DC}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] p{color:#2A1A12}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] [data-testid="stIconMaterial"]{color:#C94308}
[data-testid="stSidebar"] [data-testid="stRadioOption"]>div>div:first-child:not([data-testid="stMarkdownContainer"]){display:none}
[data-testid="stSidebar"] [data-testid="stRadioOption"] p{font-weight:700;font-size:15px}
.cab{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:flex-end}
.cab h1{font-family:"Alfa Slab One",Rockwell,Georgia,serif;font-weight:400;font-size:clamp(28px,3.2vw,38px);line-height:1.05;margin:0;padding:0;color:#2A1A12;letter-spacing:-.01em}
.cab p{margin:6px 0 0;color:#6B5A50;font-size:16px}
.kc{background:#fff;border:1px solid #E6D6C9;border-radius:18px;padding:16px;display:flex;gap:14px;align-items:center;margin-bottom:.4rem}
.kc .ico{width:50px;height:50px;border-radius:50%;display:grid;place-items:center;flex:none;font-weight:800;font-size:18px}
.kc b{display:block;font-weight:800;font-size:26px;line-height:1.15;white-space:nowrap;font-variant-numeric:tabular-nums;color:#2A1A12}
.kc span{display:block;font-size:14px;color:#6B5A50;font-weight:700;line-height:1.3}
.kc em{display:block;font-style:normal;font-size:13.5px;font-weight:800;margin-top:2px;white-space:nowrap}
.pill{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:4px 12px 4px 8px;font-weight:800;font-size:13.5px;white-space:nowrap;line-height:1.4}
[data-testid="stButtonGroup"] [role="radiogroup"],[data-testid="stButtonGroup"] [role="toolbar"]{flex-wrap:wrap}
.tag{display:inline-flex;align-items:center;gap:4px;font-size:13px;font-weight:800;margin-right:10px;white-space:nowrap}
.grupo{color:#6B5A50;font-size:14px;margin:0;padding:.7rem .65rem .3rem}
[data-testid="stMarkdownContainer"]:has(>.grupo){margin-bottom:0}
.grupo b{color:#2A1A12;font-size:15px;margin-right:.35rem}
[class*="st-key-lista_"]{gap:0}
[class*="st-key-lista_"] [data-testid="stExpander"],[class*="st-key-lista_"] [data-testid="stAlert"],[class*="st-key-lista_"] [data-testid="stForm"]{margin:.45rem 0}
[class*="st-key-linha_"],[class*="st-key-clirow_"]{padding:.5rem .65rem;border-radius:12px}
[class*="st-key-"][class*="_listra"]{background:#F4E8DD}
/* O Streamlit compensa a margem do último parágrafo com margin-bottom:-16px no bloco de texto.
   Os blocos das linhas (cliente, valor, selos) não têm essa margem: no celular, com as colunas
   quebradas em várias linhas, o bloco seguinte subia 16px sobre o anterior (Chrome/Android). */
[class*="st-key-linha_"] [data-testid="stMarkdownContainer"],[class*="st-key-clirow_"] [data-testid="stMarkdownContainer"]{margin-bottom:0}
[class*="st-key-linha_"] [data-testid="stMarkdownContainer"] p:last-child,[class*="st-key-clirow_"] [data-testid="stMarkdownContainer"] p:last-child{margin-bottom:0}
[class*="st-key-linha_"]:hover,[class*="st-key-clirow_"]:hover{background:#FFEFE3}
.th{font-size:13.5px;font-weight:800;color:#6B5A50}
.cli strong{display:block;font-size:16px;line-height:1.3}
.cli small{display:block;font-size:14px;color:#6B5A50;line-height:1.35}
.cli .meta{display:none;font-size:13.5px;color:#6B5A50;font-weight:700}
.idp{font-weight:800;color:#6B5A50;font-variant-numeric:tabular-nums;white-space:nowrap}
.horap{font-weight:800;font-variant-numeric:tabular-nums}
.horap small{display:block;font-weight:700;color:#6B5A50;font-size:13.5px;white-space:nowrap}
.valor{text-align:right;line-height:1.35}
.valor b{display:block;font-variant-numeric:tabular-nums;white-space:nowrap}
.valor small{font-size:13.5px;font-weight:800;white-space:nowrap}
.feito{color:#6B5A50;font-size:13.5px;font-weight:700}
[class*="st-key-linha_"][class*="_feito"]{opacity:.55}
.cli-av{width:40px;height:40px;border-radius:50%;background:#FFE9DC;color:#A93A08;font-weight:800;display:grid;place-items:center;font-size:1rem}
.cli-nome{font-weight:700;color:#2A1A12;font-size:.95rem;line-height:1.25;overflow-wrap:anywhere}
.cli-tel{color:#6B5A50;font-size:.84rem;line-height:1.3;font-variant-numeric:tabular-nums}
.cli-total{font-family:"Nunito",sans-serif;font-size:1rem;color:#6B5A50;font-weight:700;margin-left:4px}
[class*="st-key-clirow_"] button{min-height:40px;min-width:40px}
.st-key-login_card{background:#fff;border:1px solid #E6D6C9;border-radius:24px;overflow:hidden;padding:0 1.5rem 1.4rem;margin-top:3vh;box-shadow:0 20px 44px -30px rgba(42,26,18,.5)}
.login-topo{margin:0 -1.5rem;background:linear-gradient(180deg,#FFE9DC 0%,#FFF8F3 100%);text-align:center;padding:28px 20px 2px;display:flex;flex-direction:column;align-items:center}
.login-topo h1{font-family:"Alfa Slab One",Rockwell,Georgia,serif;font-weight:400;color:#C94308;font-size:clamp(26px,6vw,34px);line-height:1.05;margin:14px 0 0;padding:0}
.login-topo p{margin:6px 0 0;color:#6B5A50;font-weight:700;font-size:16px}
.login-topo svg{width:100%;max-width:300px;height:auto;margin-top:4px}
.login-acesso{text-align:center;color:#2A1A12;font-weight:800;font-size:17px;margin:.9rem 0 0}
.login-dica{text-align:center;color:#6B5A50;font-size:13.5px;margin:0}
/* Calendário de pedidos: 7 colunas sempre lado a lado, inclusive no celular. */
.st-key-calendario [data-testid="stHorizontalBlock"]{flex-wrap:nowrap!important;gap:4px!important}
.st-key-calendario [data-testid="stColumn"]{flex:1 1 0!important;width:auto!important;min-width:0!important}
/* Topo do calendário: setas e "Hoje" do tamanho do conteúdo, mês no meio sem quebrar. */
.st-key-cal_topo [data-testid="stHorizontalBlock"]{flex-wrap:nowrap!important;gap:6px!important}
.st-key-cal_topo [data-testid="stColumn"]{flex:0 0 auto!important;width:auto!important;min-width:0!important}
.st-key-cal_topo [data-testid="stColumn"]:nth-child(2){flex:1 1 0!important}
.cal-mes{text-align:center;font-weight:800;font-size:17px;white-space:nowrap}
.cal-sem{text-align:center;font-size:12px;font-weight:700;color:#6B5A50;text-transform:uppercase}
.cal-fora{min-height:36px}
[class*="st-key-cald_"] button{min-height:36px;padding:0;border-radius:10px;font-weight:700;width:100%}
[class*="st-key-cald_"] button *{color:inherit}
[class*="st-key-cald_"] button:hover{filter:brightness(.94)}
[class*="st-key-cald_pend_"] button,[class*="st-key-cald_pend_"] button:hover,[class*="st-key-cald_pend_"] button:focus{background:#E1ECFD;color:#1756B0}
[class*="st-key-cald_feito_"] button,[class*="st-key-cald_feito_"] button:hover,[class*="st-key-cald_feito_"] button:focus{background:#E3F5E5;color:#1F6A2C}
[class*="st-key-cald_livre_"] button,[class*="st-key-cald_livre_"] button:hover,[class*="st-key-cald_livre_"] button:focus{color:#9A8A80;font-weight:600}
[class*="st-key-cald_sel_"] button,[class*="st-key-cald_sel_"] button:hover,[class*="st-key-cald_sel_"] button:focus{background:#C94308;color:#fff}
[class*="st-key-cald_livre_"] button:hover{background:#F4E8DD}
[class*="st-key-cald_"][class*="_hoje_"] button{box-shadow:inset 0 0 0 2px #C94308}
.cal-legenda{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px;font-size:13px;color:#6B5A50;margin-top:4px}
.cal-legenda span{display:inline-block;width:12px;height:12px;border-radius:4px;margin-right:-8px;vertical-align:middle}
.cal-legenda .pend{background:#E1ECFD;border:1px solid #1756B0}
.cal-legenda .feito{background:#E3F5E5;border:1px solid #1F6A2C}
.cal-legenda .hoje{box-shadow:inset 0 0 0 2px #C94308}
.cal-legenda em{font-style:normal;margin-left:auto}
/* Pedidos do dia: "Falta entregar" em destaque; "Dia inteiro" discreto, com os totais. */
.qd{background:#fff;border:1px solid #E6D6C9;border-radius:18px;padding:16px 20px;margin-bottom:1rem;color:#2A1A12}
.qd-falta{border:2px solid #C94308}
.qd-tit{font-size:18px;font-weight:800;margin-bottom:10px}
.qd-falta .qd-tit{color:#C94308}
.qd-grade{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px 24px;align-items:center}
.qd-num>div:first-child{display:flex;align-items:baseline;gap:8px}
.qd-num b{font-size:52px;line-height:1;font-weight:800;font-variant-numeric:tabular-nums}
.qd-num span{font-size:20px;font-weight:800}
.qd-num p{margin:0!important;font-size:14px;color:#6B5A50;font-weight:700;line-height:1.45}
.qd-num em{font-style:normal;color:#8A5A00;font-weight:800}
.qd-barra{height:8px;border-radius:99px;background:#F3E9E0;overflow:hidden;margin:10px 0 6px}
.qd-barra i{display:block;height:100%;background:#2E8B3E;border-radius:99px}
.qd-item{display:flex;align-items:center;gap:12px}
.qd .ico{width:50px;height:50px;border-radius:50%;display:grid;place-items:center;flex:none;font-weight:800;font-size:18px}
.qd-item b{display:block;font-size:28px;font-weight:800;line-height:1.15;white-space:nowrap;font-variant-numeric:tabular-nums}
.qd-item span{display:block;font-size:15px;font-weight:700;line-height:1.3}
.qd-item small{display:block;font-size:13.5px;color:#6B5A50;font-weight:600}
.qd-marcas{display:flex;flex-wrap:wrap;align-items:center;gap:6px 18px;margin-top:14px;padding-top:12px;border-top:1px solid #E6D6C9;font-size:14.5px;font-weight:700;color:#6B5A50}
.qd-marcas i{font-style:normal}
.qd-marcas span{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.qd-marcas b{font-size:18px;color:#2A1A12}
.qd-dia{background:#FBF3EC;padding:12px 20px}
.qd-dia .qd-tit{font-size:14.5px;color:#6B5A50;margin-bottom:8px}
.qd-dia .ico{width:38px;height:38px;font-size:14px}
.qd-dia .qd-item b{font-size:20px}
.qd-dia .qd-item span{font-size:14px}
.qd-feito{display:flex;align-items:center;gap:14px;background:#E3F5E5;border-color:#BFE3C5}
.qd-feito .ico{background:#fff!important}
.qd-feito b{display:block;font-size:20px;font-weight:800;color:#1F6A2C}
.qd-feito span{font-size:15px;font-weight:700}
@media (max-width:640px){
  .qd{padding:14px}
  .qd-falta .qd-grade{grid-template-columns:1fr 1fr;gap:14px 10px}
  .qd-num{grid-column:1/-1}
  .qd-falta .qd-item{gap:8px}
  .qd-falta .ico{width:40px;height:40px}
  .qd-falta .qd-item b{font-size:24px}
  [class*="st-key-linha_"] [data-testid="stHorizontalBlock"]{flex-wrap:wrap;gap:.35rem .75rem}
  [class*="st-key-linha_"] [data-testid="stColumn"]{width:auto!important;flex:0 1 auto!important;min-width:0!important}
  [class*="st-key-linha_"] [data-testid="stColumn"]:has(.idp),[class*="st-key-linha_"] [data-testid="stColumn"]:has(.horap){display:none}
  [class*="st-key-linha_"] [data-testid="stColumn"]:has(.cli){flex-basis:100%!important}
  [class*="st-key-linha_"] [data-testid="stColumn"]:has([data-testid="stCheckbox"]){flex:0 0 auto!important}
  [class*="st-key-linha_"] [data-testid="stColumn"] [data-testid="stColumn"]{flex:0 0 auto!important;width:auto!important}
  [class*="st-key-linha_"] [data-testid="stColumn"]:has([data-testid="stButton"]):not(:has([data-testid="stCheckbox"])){margin-left:auto}
  [class*="st-key-linha_"]:has([data-testid="stCheckbox"]) [data-testid="stColumn"]:has(.cli){flex-basis:calc(100% - 3rem)!important}
  .cli .meta{display:block}
  .valor{text-align:left}
  .valor b{display:inline;margin-right:8px}
  [class*="st-key-clirow_"] [data-testid="stHorizontalBlock"]{flex-wrap:nowrap!important;gap:.5rem!important;align-items:center!important}
  [class*="st-key-clirow_"] [data-testid="stColumn"]{width:auto!important;min-width:0!important;flex:0 0 auto!important}
  [class*="st-key-clirow_"] [data-testid="stColumn"]:has(.cli-nome){flex:1 1 auto!important}
  .st-key-login_card{padding:0 1.1rem 1.2rem;margin-top:0}
  .login-topo{margin:0 -1.1rem}
  .st-key-cab_tabela{display:none}
  [class*="st-key-kpis"] [data-testid="stHorizontalBlock"]{flex-wrap:wrap;gap:.6rem}
  [class*="st-key-kpis"] [data-testid="stColumn"]{flex:1 1 calc(50% - .6rem)!important;width:calc(50% - .6rem)!important;min-width:calc(50% - .6rem)!important}
  .kc{flex-direction:column;align-items:flex-start;padding:12px;gap:8px}
  .kc .ico{width:40px;height:40px}
  .kc b{font-size:22px}
  .kc em{white-space:normal}
}
</style>
"""


def aplicar_estilo():
    st.markdown(_CSS, unsafe_allow_html=True)


@lru_cache(maxsize=1)
def _logo_base64():
    caminho = Path(__file__).with_name('logo.png')
    return base64.b64encode(caminho.read_bytes()).decode() if caminho.exists() else ''


def logo_html(tamanho=118):
    dados = _logo_base64()
    if not dados:
        return ''
    return (f'<div class="logo-c" style="width:{tamanho}px;height:{tamanho}px">'
            f'<img src="data:image/png;base64,{dados}" alt="Cantinho do Caruru"></div>')


def marca_lateral():
    st.markdown(f'<div class="marca-lateral">{logo_html(118)}<span>Painel administrativo</span></div>',
                unsafe_allow_html=True)


def zebra(n):
    """Sufixo da chave de uma linha de lista: linhas ímpares ganham fundo listrado."""
    return "_listra" if n % 2 else ""


PASSO_LISTA = 30


def paginar(df, chave, passo=PASSO_LISTA):
    """Primeiras linhas da lista; cada linha de pedido desenha ~10 elementos, então
    centenas de linhas deixam cada clique lento no servidor e no navegador."""
    limite = st.session_state.get(chave, passo)
    return df.head(limite), max(0, len(df) - limite)


def mostrar_mais(chave, restantes, passo=PASSO_LISTA):
    if restantes > 0:
        def _mais():
            st.session_state[chave] = st.session_state.get(chave, passo) + passo
        st.button(f"Mostrar mais {min(passo, restantes)} de {restantes}", icon=":material/expand_more:",
                  key=f"{chave}_mais", on_click=_mais, use_container_width=True)


def cabecalho(titulo, subtitulo=''):
    sub = f'<p>{subtitulo}</p>' if subtitulo else ''
    st.markdown(f'<div class="cab"><div><h1>{titulo}</h1>{sub}</div></div>', unsafe_allow_html=True)


def pill(texto, cor, icone=None):
    fundo, tinta = CORES[cor]
    ic = svg(icone, 17) if icone else ''
    return f'<span class="pill" style="background:{fundo};color:{tinta}">{ic}{texto}</span>'


def tag(texto, cor, icone=None):
    tinta = CORES[cor][1]
    ic = svg(icone, 15) if icone else ''
    return f'<span class="tag" style="color:{tinta}">{ic}{texto}</span>'


def cartao(icone, cor, valor, rotulo, sub='', cor_sub='cinza'):
    """Cartão de indicador. `icone` é o nome em icones.py ou um texto curto (ex.: R$)."""
    fundo, tinta = CORES[cor]
    simbolo = svg(icone, 26) if icone in NOMES else icone
    linha = f'<em style="color:{CORES[cor_sub][1]}">{sub}</em>' if sub else ''
    return (f'<div class="kc"><div class="ico" style="background:{fundo};color:{tinta}">{simbolo}</div>'
            f'<div><b>{valor}</b><span>{rotulo}</span>{linha}</div></div>')


def _circulo(icone, cor, tamanho=26):
    fundo, tinta = CORES[cor]
    simbolo = svg(icone, tamanho) if icone in NOMES else icone
    return f'<div class="ico" style="background:{fundo};color:{tinta}">{simbolo}</div>'


def quadro_entregas(quando, total, falta, itens, marcas, proximo=None, passados=0):
    """Quadro principal do dia: quantos pedidos faltam entregar, com quilos, marcas e andamento.

    `itens`: [(ícone, valor, nome, detalhe)]; `marcas`: [(ícone, quantidade, texto)].
    """
    if not falta:
        texto = f"Os {total} pedidos foram entregues." if total > 1 else "O pedido foi entregue."
        return (f'<div class="qd qd-feito">{_circulo("ok", "verde")}'
                f'<div><b>Tudo entregue {quando}</b><span>{texto}</span></div></div>')
    feitos = total - falta
    andamento = (f'{feitos} de {total} já entregue{"s" if feitos != 1 else ""}' if feitos
                 else "Nenhum entregue ainda")
    horas = [f"Próximo às {proximo}"] if proximo else []
    avisos = ([f'<em>{passados} com horário já passado</em>'] if passados else [])
    quilos = ''.join(f'<div class="qd-item">{_circulo(icone, "laranja")}<div><b>{valor}</b><span>{nome}</span>'
                     f'<small>{detalhe}</small></div></div>' for icone, valor, nome, detalhe in itens)
    selos = ''.join(f'<span>{svg(icone, 18)}<b>{n}</b>{texto}</span>' for icone, n, texto in marcas)
    selos = f'<div class="qd-marcas"><i>Entre eles:</i>{selos}</div>' if selos else ''
    return (f'<div class="qd qd-falta"><div class="qd-tit">Falta entregar {quando}</div><div class="qd-grade">'
            f'<div class="qd-num"><div><b>{falta}</b><span>pedido{"s" if falta != 1 else ""}</span></div>'
            f'<div class="qd-barra"><i style="width:{100 * feitos / total:.0f}%"></i></div>'
            f'<p>{andamento}</p><p>{" · ".join(horas + avisos)}</p></div>{quilos}</div>{selos}</div>')


def quadro_dia(titulo, itens):
    """Quadro discreto com os totais do dia. `itens`: [(ícone, cor, valor, nome, detalhe)]."""
    corpo = ''.join(f'<div class="qd-item">{_circulo(icone, cor, 20)}<div><b>{valor}</b><span>{nome}</span>'
                    f'<small>{detalhe}</small></div></div>' for icone, cor, valor, nome, detalhe in itens)
    return f'<div class="qd qd-dia"><div class="qd-tit">{titulo}</div><div class="qd-grade">{corpo}</div></div>'


_CARURU = """<svg viewBox="0 0 320 210" role="img" aria-label="Alguidar de caruru com camarões, quiabo e vapor">
<defs>
<linearGradient id="cx-barro" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#A9582F"/><stop offset="1" stop-color="#6B2E14"/></linearGradient>
<radialGradient id="cx-caldo" cx="42%" cy="38%" r="75%"><stop offset="0" stop-color="#F58A3C"/><stop offset=".6" stop-color="#D9531A"/><stop offset="1" stop-color="#A93A0B"/></radialGradient>
<g id="cx-quiabo"><circle r="8" fill="#4E8C2A"/><circle r="5.8" fill="#D2E59B"/><g fill="#6FA23B"><circle cx="0" cy="-3.2" r="1.3"/><circle cx="3" cy="-1" r="1.3"/><circle cx="1.9" cy="2.6" r="1.3"/><circle cx="-1.9" cy="2.6" r="1.3"/><circle cx="-3" cy="-1" r="1.3"/></g></g>
<g id="cx-camarao"><path d="M0 0c8-13 30-15 38 0 4 8 0 17-9 19" fill="none" stroke="#F47C54" stroke-width="10" stroke-linecap="round"/><path d="M8-6l2 8M17-9l1 9M26-8l-1 9M33-4l-3 8" stroke="#FFC7B0" stroke-width="1.6" stroke-linecap="round"/><path d="M27 18l-8 7 12-1z" fill="#F47C54"/><circle cx="2" cy="-1" r="1.6" fill="#5A2111"/></g>
</defs>
<g fill="none" stroke="#E7A985" stroke-width="3.5" stroke-linecap="round" opacity=".85"><path d="M118 62c-9-9 9-15 0-25s9-15 0-25"/><path d="M160 56c-9-9 9-15 0-25s9-15 0-25"/><path d="M202 62c-9-9 9-15 0-25s9-15 0-25"/></g>
<ellipse cx="160" cy="199" rx="118" ry="9" fill="#5A2111" opacity=".16"/>
<path d="M24 100h272c-5 56-56 96-136 96S29 156 24 100z" fill="url(#cx-barro)"/>
<path d="M50 140c22 30 60 44 110 44" fill="none" stroke="#C47447" stroke-width="3" stroke-linecap="round" opacity=".5"/>
<ellipse cx="160" cy="100" rx="138" ry="28" fill="#C77A4D"/>
<ellipse cx="160" cy="101" rx="126" ry="21" fill="#7E3A1A"/>
<ellipse cx="160" cy="104" rx="120" ry="17" fill="url(#cx-caldo)"/>
<ellipse cx="128" cy="98" rx="38" ry="3.5" fill="#fff" opacity=".22"/>
<use href="#cx-quiabo" transform="translate(84 106) scale(1 .6)"/><use href="#cx-quiabo" transform="translate(150 113) scale(1 .6)"/><use href="#cx-quiabo" transform="translate(212 108) scale(1 .6)"/><use href="#cx-quiabo" transform="translate(250 104) scale(1 .6)"/><use href="#cx-quiabo" transform="translate(126 99) scale(.8 .5)"/>
<use href="#cx-camarao" transform="translate(98 96) scale(.9)"/><use href="#cx-camarao" transform="translate(162 89)"/><use href="#cx-camarao" transform="translate(222 98) rotate(-10) scale(.85)"/>
<g fill="#3F7A25"><ellipse cx="204" cy="95" rx="7" ry="3.2" transform="rotate(-28 204 95)"/><ellipse cx="212" cy="91" rx="6" ry="3" transform="rotate(22 212 91)"/><ellipse cx="140" cy="110" rx="6" ry="3" transform="rotate(-12 140 110)"/></g>
<path d="M30 104c18 14 70 22 130 22s112-8 130-22" fill="none" stroke="#E0A07A" stroke-width="2.5" stroke-linecap="round" opacity=".7"/>
</svg>"""


def topo_entrada():
    """Topo da tela de senha: logo, nome, slogan e a ilustração de caruru."""
    st.markdown(f'<div class="login-topo">{logo_html(88)}<h1>Cantinho do Caruru</h1>'
                f'<p>Sabor que conecta!</p>{_CARURU}</div>', unsafe_allow_html=True)
