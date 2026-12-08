"""
Sistema de autenticação do Cantinho do Caruru.
"""

import time
import secrets as _secrets
import streamlit as st


def check_password():
    MAX_TENTATIVAS = 5

    def password_entered():
        # Rate-limit: aplica delay crescente após tentativas falhas (mitigação anti brute-force)
        tentativas = st.session_state.get("auth_tentativas", 0)
        if tentativas > 0:
            time.sleep(min(2 ** tentativas, 30))  # 2s, 4s, 8s, 16s, 30s (cap)

        # Comparação em tempo constante (mitiga timing attack)
        if _secrets.compare_digest(
            str(st.session_state["password"]),
            str(st.secrets["password"]),
        ):
            st.session_state["password_correct"] = True
            st.session_state["auth_tentativas"] = 0
            del st.session_state["password"]
        else:
            st.session_state["password_correct"] = False
            st.session_state["auth_tentativas"] = tentativas + 1

    if st.session_state.get("password_correct", False):
        return True

    tentativas = st.session_state.get("auth_tentativas", 0)
    bloqueado = tentativas >= MAX_TENTATIVAS

    # Cartão único e centralizado: marca + ilustração em cima, senha embaixo.
    from ui import topo_entrada
    _, centro, _ = st.columns([1, 1.3, 1])
    with centro, st.container(key="login_card"):
        topo_entrada()
        st.markdown('<p class="login-acesso">Acesso da equipe</p>', unsafe_allow_html=True)
        if bloqueado:
            st.error(f"Muitas tentativas falhas ({tentativas}). Recarregue a página para tentar novamente.",
                     icon=":material/block:")
            return False
        # Formulário: o botão e o Enter enviam pelo mesmo callback (uma tentativa por envio).
        with st.form("form_login", border=False):
            st.text_input("Senha", type="password", key="password", placeholder="Senha da equipe",
                          label_visibility="collapsed")
            st.form_submit_button("Entrar", icon=":material/login:", type="primary",
                                  use_container_width=True, on_click=password_entered)
        if "password_correct" in st.session_state and not st.session_state["password_correct"]:
            st.error(f"Senha incorreta. ({tentativas}/{MAX_TENTATIVAS} tentativas)")
        st.markdown('<p class="login-dica">Digite a senha e toque em Entrar.</p>', unsafe_allow_html=True)
    return False
