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

    from ui import painel_marca
    col_marca, col_form = st.columns([1.1, 1], gap="large", vertical_alignment="center")
    with col_marca:
        painel_marca()
    with col_form:
        st.markdown('<div class="cab"><div><h1>Entrar</h1><p>Acesso da equipe do Cantinho.</p></div></div>',
                    unsafe_allow_html=True)
        if bloqueado:
            st.error(f"Muitas tentativas falhas ({tentativas}). Recarregue a página para tentar novamente.",
                     icon=":material/block:")
            return False
        st.text_input("Senha", type="password", key="password", on_change=password_entered)
        if "password_correct" in st.session_state and not st.session_state["password_correct"]:
            st.error(f"Senha incorreta. ({tentativas}/{MAX_TENTATIVAS} tentativas)")
    return False
