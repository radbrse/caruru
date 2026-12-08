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
[data-testid="stButtonGroup"] [role="radiogroup"]{flex-wrap:wrap}
.tag{display:inline-flex;align-items:center;gap:4px;font-size:13px;font-weight:800;margin-right:10px;white-space:nowrap}
.producao{color:#6B5A50;font-size:15px;margin:0}
.producao b{color:#2A1A12}
[class*="st-key-linha_"]{border-top:1px solid #F1E6DD;padding-top:.55rem}
.th{font-size:13.5px;font-weight:800;color:#6B5A50}
.cli strong{display:block;font-size:16px;line-height:1.3}
.cli small{display:block;font-size:14px;color:#6B5A50;line-height:1.35}
.cli .meta{display:none;font-size:13.5px;color:#6B5A50;font-weight:700}
.idp{font-weight:800;color:#6B5A50;font-variant-numeric:tabular-nums}
.horap{font-weight:800;font-variant-numeric:tabular-nums}
.valor{text-align:right;line-height:1.35}
.valor b{display:block;font-variant-numeric:tabular-nums;white-space:nowrap}
.valor small{font-size:13.5px;font-weight:800;white-space:nowrap}
.feito{color:#6B5A50;font-size:13.5px;font-weight:700}
[class*="st-key-linha_"][class*="_feito"]{opacity:.55}
.login-marca{background:linear-gradient(160deg,#C94308,#A13506);color:#fff;border-radius:20px;padding:32px;display:flex;flex-direction:column;gap:6px}
.login-marca h1{font-family:"Alfa Slab One",Rockwell,Georgia,serif;font-weight:400;font-size:clamp(28px,3.4vw,40px);line-height:1.05;color:#fff;margin:14px 0 0;padding:0}
.login-marca p{margin:0;font-size:18px;font-weight:700;color:#fff}
.login-marca svg{width:100%;max-width:420px;height:auto;margin-top:18px}
@media (max-width:640px){
  [class*="st-key-linha_"] [data-testid="stHorizontalBlock"]{flex-wrap:wrap;gap:.35rem .75rem}
  [class*="st-key-linha_"] [data-testid="stColumn"]{width:auto!important;flex:1 1 auto!important;min-width:0!important}
  [class*="st-key-linha_"] [data-testid="stColumn"]:has(.idp),[class*="st-key-linha_"] [data-testid="stColumn"]:has(.horap){display:none}
  [class*="st-key-linha_"] [data-testid="stColumn"]:has(.cli){flex-basis:100%!important}
  .cli .meta{display:block}
  .valor{text-align:left}
  .valor b{display:inline;margin-right:8px}
  .login-marca{padding:22px}
  .login-marca svg{display:none}
  .st-key-cab_tabela{display:none}
  .st-key-kpis [data-testid="stHorizontalBlock"]{flex-wrap:wrap;gap:.6rem}
  .st-key-kpis [data-testid="stColumn"]{flex:1 1 calc(50% - .6rem)!important;width:calc(50% - .6rem)!important;min-width:calc(50% - .6rem)!important}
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


_ALGUIDAR = """
<svg viewBox="0 0 420 210" role="img" aria-label="Alguidar de caruru com camarões e quiabo">
<defs>
<radialGradient id="caldo" cx="45%" cy="40%" r="70%"><stop offset="0" stop-color="#F0782B"/><stop offset="1" stop-color="#B8380E"/></radialGradient>
<linearGradient id="barro" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9A5230"/><stop offset="1" stop-color="#6E3418"/></linearGradient>
<g id="quiabo"><circle r="9" fill="#4F8A2B"/><circle r="5.5" fill="#B9D27A"/><circle r="1.8" fill="#4F8A2B"/></g>
<g id="camarao"><path d="M0 0c10-14 32-14 40 2 4 9-1 19-11 20" fill="none" stroke="#FF9F7A" stroke-width="11" stroke-linecap="round"/><path d="M0 0c10-14 32-14 40 2" fill="none" stroke="#FFD2BE" stroke-width="3" stroke-linecap="round"/><path d="M29 22l-6 9 11-3z" fill="#FF9F7A"/></g>
</defs>
<ellipse cx="210" cy="196" rx="170" ry="12" fill="#000" opacity=".18"/>
<path d="M40 92h340c-6 62-70 104-170 104S46 154 40 92z" fill="url(#barro)"/>
<ellipse cx="210" cy="92" rx="172" ry="34" fill="#A65B33"/>
<ellipse cx="210" cy="92" rx="156" ry="26" fill="url(#caldo)"/>
<use href="#quiabo" x="120" y="88"/><use href="#quiabo" x="182" y="104"/><use href="#quiabo" x="262" y="84"/><use href="#quiabo" x="300" y="100"/><use href="#quiabo" x="150" y="106"/>
<use href="#camarao" x="128" y="72"/><use href="#camarao" x="206" y="66"/><use href="#camarao" x="262" y="92" transform="rotate(-12 262 92)"/>
<g fill="#3F7A25"><ellipse cx="236" cy="82" rx="8" ry="4" transform="rotate(-30 236 82)"/><ellipse cx="246" cy="78" rx="7" ry="3.5" transform="rotate(25 246 78)"/><ellipse cx="174" cy="96" rx="7" ry="3.5" transform="rotate(-15 174 96)"/></g>
</svg>
"""


def painel_marca():
    """Painel da tela de entrada: logo, nome, slogan e o alguidar de caruru."""
    st.markdown(f'<div class="login-marca">{logo_html(96)}<h1>Cantinho do Caruru</h1>'
                f'<p>Sabor que conecta!</p>{_ALGUIDAR}</div>', unsafe_allow_html=True)
