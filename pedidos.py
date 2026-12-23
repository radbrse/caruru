"""
CRUD de pedidos e sincronização de dados de clientes.
"""

import streamlit as st
import pandas as pd

from config import (
    logger, agora_brasil, OPCOES_STATUS, OPCOES_PAGAMENTO
)
from utils import (
    limpar_telefone, validar_telefone, validar_quantidade,
    validar_desconto, validar_entrada, validar_data_pedido, validar_hora, problema_data_entrega,
    gerar_id_sequencial, calcular_total
)
from database import (
    salvar_pedidos, carregar_pedidos,
    salvar_clientes, carregar_clientes,
    registrar_alteracao
)
from sheets import sincronizar_automaticamente
from storage import transacional
from financeiro import preco_contratado
from telegram_format import _num

# ==============================================================================
# CRUD DE PEDIDOS
# ==============================================================================
@transacional
def criar_pedido(cliente, caruru, bobo, data, hora, status, pagamento, contato, desconto, observacoes, extra=False, vegano=False, delivery=False, entrada=0.0, congelado=False):
    """Cria novo pedido com validação completa."""
    erros = []
    avisos = []

    if not cliente or not cliente.strip():
        erros.append("❌ Cliente é obrigatório.")

    qc, msg = validar_quantidade(caruru, "Caruru")
    if msg: avisos.append(msg)

    qb, msg = validar_quantidade(bobo, "Bobó")
    if msg: avisos.append(msg)

    if qc == 0 and qb == 0:
        erros.append("❌ Pedido deve ter pelo menos 1 item (Caruru ou Bobó).")

    dc, msg = validar_desconto(desconto)
    if msg: avisos.append(msg)

    ent, msg = validar_entrada(entrada)
    if msg: avisos.append(msg)

    msg = problema_data_entrega(data)
    if msg: erros.append(msg)

    hr, msg = validar_hora(hora)
    if msg: avisos.append(msg)

    tel, msg = validar_telefone(contato)
    if msg: avisos.append(msg)

    if erros:
        return None, erros, avisos

    # Leitura, ID e gravação sob a mesma transação.
    df_p = carregar_pedidos()
    from config import ARQUIVO_PEDIDOS, ARQUIVO_CLIENTES
    from integridade import ultimo_id_registrado, precisa_recuperar
    import banco
    # No banco nada hiberna: não há o que recuperar (e evita ler todos os clientes).
    if not banco.ativo() and (precisa_recuperar(ARQUIVO_PEDIDOS, df_p)
                              or precisa_recuperar(ARQUIVO_CLIENTES, carregar_clientes())):
        return None, ['Base incompleta. Abra uma nova sessão para recuperar os dados antes de cadastrar.'], avisos
    nid = max(gerar_id_sequencial(df_p), ultimo_id_registrado() + 1)
    try:
        val = calcular_total(qc, qb, dc)
    except ValueError as e:
        return None, [str(e)], avisos

    novo = {
        "ID_Pedido": nid,
        "Cliente": cliente.strip(),
        "Caruru": qc,
        "Bobo": qb,
        "Valor": val,
        "Data": data,
        "Hora": hr,
        "Hora_Entrega": None,
        "Status": status if status in OPCOES_STATUS else "🔴 Pendente",
        "Pagamento": pagamento if pagamento in OPCOES_PAGAMENTO else "NÃO PAGO",
        "Contato": tel,
        "Desconto": dc,
        "Entrada": min(ent, val),  # entrada não pode exceder o valor do pedido
        "Observacoes": observacoes.strip() if observacoes else "",
        "Extra": bool(extra),
        "Vegano": bool(vegano),
        "Delivery": bool(delivery),
        "Congelado": bool(congelado),
    }

    df_novo = pd.DataFrame([novo])
    df_salvar = pd.concat([df_p, df_novo], ignore_index=True)
    df_salvar.attrs = df_p.attrs.copy()

    if not salvar_pedidos(df_salvar):
        return None, ["❌ ERRO: Não foi possível salvar o pedido. Tente novamente."], []

    st.session_state.pedidos = carregar_pedidos()
    registrar_alteracao("CRIAR", nid, "pedido_completo", None,
                       f"{cliente} - R${val} - entrega {data.strftime('%d/%m/%Y')}")

    sucesso_sync, msg_sync, tipo_op = sincronizar_dados_cliente(
        nome_cliente=cliente.strip(),
        contato=tel,
        observacoes="", enviar_backup=False
    )
    if not sucesso_sync:
        avisos.append(f'Pedido #{nid} salvo. Cadastro do cliente pendente: {msg_sync}')
        st.session_state['cliente_pendente'] = (cliente.strip(), tel)
    if sucesso_sync and tipo_op in ["criado", "atualizado_nome"]:
        logger.info(f"🔄 Sincronização ao criar pedido: {msg_sync}")

    sincronizar_automaticamente(operacao="criar")

    return nid, [], avisos

# ── Edição: o formulário trabalha sobre uma foto do pedido ────────────────────
MUDOU_EM_OUTRA_SESSAO = 'mudou em outra sessão'


def foto_edicao(id_pedido, tela):
    """Pedido como estava quando a edição abriu nesta tela.

    A sessão se atualiza a cada clique (app._atualizar_se_mudou); sem a foto, o
    formulário aberto regravaria valores antigos por cima do que outro aparelho
    acabou de salvar (um pagamento, por exemplo).
    """
    chave = f"foto_edicao_{tela}"
    foto = st.session_state.get(chave)
    if foto is None or int(foto['ID_Pedido']) != int(id_pedido):
        df = st.session_state.pedidos
        foto = df[df['ID_Pedido'] == id_pedido].iloc[0].copy()
        st.session_state[chave] = foto
    return foto


def esquecer_edicao(tela):
    st.session_state.pop(f"foto_edicao_{tela}", None)


def fechar_por_conflito(id_pedido, tela, flag, mensagem):
    """Outro aparelho gravou o mesmo campo: fecha a edição e redesenha a tela.

    O redesenho sem o formulário é o que descarta os valores digitados; sem ele, a
    edição reaberta voltaria com o texto antigo em cima dos dados atuais.
    """
    esquecer_edicao(tela)
    st.session_state[flag] = None
    st.session_state[f"conflito_{tela}"] = (int(id_pedido), mensagem)
    st.rerun()


def mostrar_conflito(id_pedido, tela):
    pid, mensagem = st.session_state.get(f"conflito_{tela}") or (None, "")
    if pid == int(id_pedido):
        del st.session_state[f"conflito_{tela}"]
        st.error(mensagem)


def _vazio(valor):
    return valor is None or (not isinstance(valor, str) and pd.isna(valor))


def _mesmo_valor(campo, a, b):
    if campo in ("Caruru", "Bobo", "Desconto", "Entrada"):
        return abs(_num(a) - _num(b)) < 0.005
    if campo in ("Extra", "Vegano", "Delivery", "Congelado"):
        return bool(a) == bool(b)
    if campo in ("Hora", "Hora_Entrega") and hasattr(a, 'strftime') and hasattr(b, 'strftime'):
        return a.strftime('%H:%M') == b.strftime('%H:%M')
    if _vazio(a) or _vazio(b):
        return ('' if _vazio(a) else str(a)) == ('' if _vazio(b) else str(b))
    return str(a) == str(b)


def campos_alterados(foto, campos):
    """Só o que a pessoa mudou no formulário em relação à foto."""
    return {c: v for c, v in campos.items() if not _mesmo_valor(c, foto.get(c), v)}


def _contato_do_cadastro(nome):
    """Telefone do cliente no cadastro; None se ele não está cadastrado."""
    from integridade import nome_busca
    clientes = carregar_clientes()
    achados = clientes[clientes['Nome'].map(nome_busca) == nome_busca(nome)]
    if len(achados) > 1:
        achados = achados[achados['Nome'].str.strip() == str(nome).strip()]
    return limpar_telefone(achados.iloc[0]['Contato']) if len(achados) == 1 else None


@transacional
def atualizar_pedido(id_pedido, campos_atualizar, esperado=None):
    """Atualiza pedido existente.

    `esperado` é a foto de quando a edição abriu (foto_edicao): se um campo que está
    sendo gravado mudou desde então, nada é gravado. Sem ela, compara com a sessão.
    """
    try:
        df = carregar_pedidos().copy(deep=True)
        mask = df['ID_Pedido'] == id_pedido

        if not mask.any():
            return False, f"❌ Pedido #{id_pedido} não encontrado."

        idx = df[mask].index[0]
        campos_atualizar = dict(campos_atualizar)
        alteracoes = []
        original = df.loc[idx].copy()
        # Formulário aberto antes de outra edição do mesmo campo: não sobrescrever.
        anterior = esperado
        if anterior is None:
            anterior_sessao = st.session_state.pedidos
            anterior_sessao = anterior_sessao[anterior_sessao.ID_Pedido == id_pedido]
            anterior = None if anterior_sessao.empty else anterior_sessao.iloc[0]
        if anterior is not None:
            for campo, novo in campos_atualizar.items():
                if campo not in original.index:
                    return False, f'Campo inválido: {campo}'
                if str(anterior.get(campo)) != str(original[campo]) and str(novo) != str(original[campo]):
                    return False, f'Pedido #{id_pedido} {MUDOU_EM_OUTRA_SESSAO}. Nada foi gravado: abra a edição de novo para ver os dados atuais.'

        # Trocou o cliente e não digitou outro telefone: vale o do novo cliente. O do
        # anterior não pode ficar no pedido nem ir para o cadastro de quem entrou.
        novo_nome = str(campos_atualizar.get('Cliente', original['Cliente'])).strip()
        if novo_nome != str(original['Cliente']).strip() and _mesmo_valor(
                'Contato', campos_atualizar.get('Contato', original['Contato']), original['Contato']):
            contato_cadastro = _contato_do_cadastro(novo_nome)
            if contato_cadastro is not None:
                campos_atualizar['Contato'] = contato_cadastro

        # Força object dtype em colunas com tipos Python nativos antes de .at[] assignments
        # (pandas 2.x + Python 3.13 rejeita atribuição de datetime.date/time com dtype inferido)
        for _col in ['Data', 'Hora', 'Hora_Entrega', 'Extra', 'Vegano', 'Delivery', 'Congelado']:
            if _col in df.columns:
                df[_col] = df[_col].astype(object)

        if 'Status' in campos_atualizar and campos_atualizar['Status'] == "✅ Entregue":
            status_anterior = df.at[idx, 'Status']
            if status_anterior != "✅ Entregue" and 'Hora_Entrega' not in campos_atualizar:
                campos_atualizar['Hora_Entrega'] = agora_brasil().time()
                logger.info(f"Pedido #{id_pedido} marcado como entregue - hora de entrega: {campos_atualizar['Hora_Entrega']}")

        for campo, valor in campos_atualizar.items():
            valor_antigo = df.at[idx, campo]

            if campo == "Caruru":
                valor, _ = validar_quantidade(valor, "Caruru")
            elif campo == "Bobo":
                valor, _ = validar_quantidade(valor, "Bobó")
            elif campo == "Desconto":
                valor, _ = validar_desconto(valor)
            elif campo == "Entrada":
                valor, _ = validar_entrada(valor)
            elif campo == "Data":
                valor, _ = validar_data_pedido(valor, permitir_passado=True)
            elif campo == "Hora":
                valor, _ = validar_hora(valor)
            elif campo == "Contato":
                valor, _ = validar_telefone(valor)
            elif campo == "Status":
                if valor not in OPCOES_STATUS:
                    valor = "🔴 Pendente"
            elif campo == "Pagamento":
                if valor not in OPCOES_PAGAMENTO:
                    valor = "NÃO PAGO"

            df.at[idx, campo] = valor

        if any(c in campos_atualizar for c in ("Caruru", "Bobo")) and \
                _num(df.at[idx, 'Caruru']) + _num(df.at[idx, 'Bobo']) <= 0:
            return False, '❌ Pedido deve ter pelo menos 1 item (Caruru ou Bobó).'

        if any(c in campos_atualizar and float(original[c]) != float(df.at[idx, c]) for c in ["Caruru", "Bobo", "Desconto"]):
            preco = preco_contratado(original)
            if preco is None:
                return False, 'Preço histórico não disponível. Preserve os itens ou cadastre um novo pedido com o preço atual.'
            df.at[idx, 'Valor'] = round((df.at[idx, 'Caruru'] + df.at[idx, 'Bobo']) * preco * (1 - df.at[idx, 'Desconto'] / 100), 2)


        # Entrada nunca pode exceder o valor do pedido (evita "falta" negativa)
        if 'Entrada' in df.columns:
            try:
                _ent = float(df.at[idx, 'Entrada'])
                _val = float(df.at[idx, 'Valor'])
                if _ent > _val:
                    df.at[idx, 'Entrada'] = _val
            except (ValueError, TypeError):
                pass

        if not salvar_pedidos(df):
            return False, "❌ ERRO: Não foi possível salvar as alterações. Tente novamente."

        st.session_state.pedidos = carregar_pedidos()
        # Inclui efeitos derivados (total recalculado/entrada limitada), após commit.
        alteracoes = [(c, original[c], df.at[idx, c]) for c in df.columns
                      if str(original[c]) != str(df.at[idx, c])]
        for campo, antigo, novo in alteracoes:
            registrar_alteracao("EDITAR", id_pedido, campo, antigo, novo)

        if 'Cliente' in campos_atualizar or 'Contato' in campos_atualizar:
            nome_cliente_atual = df.at[idx, 'Cliente']
            contato_atual = df.at[idx, 'Contato']
            sucesso_sync, msg_sync, tipo_op = sincronizar_dados_cliente(
                nome_cliente=nome_cliente_atual,
                contato=contato_atual,
                observacoes="", enviar_backup=False
            )
            if sucesso_sync and tipo_op != "sem_alteracao":
                logger.info(f"🔄 Sincronização ao atualizar pedido #{id_pedido}: {msg_sync}")

        sincronizar_automaticamente(operacao="editar")

        return True, f"✅ Pedido #{id_pedido} atualizado."

    except Exception as e:
        logger.error(f"Erro atualizar pedido: {e}")
        return False, f"❌ Erro ao atualizar: {e}"

def _chave_foto(id_pedido):
    return f"foto_exclusao_{int(id_pedido)}"


def pedir_exclusao(id_pedido, flag):
    """Abre a confirmação de exclusão guardando o pedido como está agora.

    A sessão se atualiza sozinha a cada clique (app._atualizar_se_mudou), então
    comparar com ela no "Sim, excluir" deixaria passar um pagamento feito em
    outro aparelho enquanto a confirmação estava aberta. A foto não muda.
    """
    df = st.session_state.pedidos
    linha = df[df['ID_Pedido'] == id_pedido]
    if len(linha) == 1:
        st.session_state[_chave_foto(id_pedido)] = linha.iloc[0].copy()
    st.session_state[flag] = True


def foto_exclusao(id_pedido):
    return st.session_state.get(_chave_foto(id_pedido))


def esquecer_exclusao(id_pedido, flag=None):
    st.session_state.pop(_chave_foto(id_pedido), None)
    if flag:
        st.session_state.pop(flag, None)


@transacional
def excluir_pedido(id_pedido, motivo="", esperado=None):
    """Exclui pedido com registro.

    `esperado` é o pedido como estava quando a confirmação abriu (pedir_exclusao).
    Se qualquer campo mudou desde então, nada é excluído. Sem `esperado`, compara
    com o pedido exibido na sessão.
    """
    try:
        df = carregar_pedidos().copy(deep=True)
        mask = df['ID_Pedido'] == id_pedido

        if not mask.any():
            return False, f"❌ Pedido #{id_pedido} não encontrado."

        pedido = df[mask].iloc[0]
        if esperado is None:
            exibidos = st.session_state.pedidos
            exibido = exibidos[exibidos.ID_Pedido == id_pedido]
            esperado = exibido.iloc[0] if len(exibido) == 1 else None
        if esperado is None or not esperado.equals(pedido):
            return False, ('O pedido mudou desde que a confirmação foi aberta (por exemplo, um pagamento '
                           'registrado em outro aparelho). Nada foi excluído; confira e tente de novo.')
        cliente = pedido.get('Cliente', 'Desconhecido')

        df_atualizado = df[~mask].reset_index(drop=True)
        df_atualizado.attrs = df.attrs.copy()

        if not salvar_pedidos(df_atualizado, lixeira=df[mask], motivo=motivo or "Excluído pelo app"):
            return False, "❌ ERRO: Não foi possível excluir o pedido. Tente novamente."

        st.session_state.pedidos = carregar_pedidos()

        registrar_alteracao("EXCLUIR", id_pedido, "pedido_completo", f"{cliente}", motivo or "Sem motivo")

        sincronizar_automaticamente(operacao="excluir")

        return True, f"✅ Pedido #{id_pedido} ({cliente}) excluído."

    except Exception as e:
        logger.error(f"Erro excluir pedido: {e}")
        return False, f"❌ Erro ao excluir: {e}"

def buscar_pedido(id_pedido):
    """Busca pedido por ID."""
    df = st.session_state.pedidos
    mask = df['ID_Pedido'] == id_pedido
    if mask.any():
        return df[mask].iloc[0].to_dict()
    return None

# ==============================================================================
# SINCRONIZAÇÃO DE CLIENTES
# ==============================================================================
@transacional
def sincronizar_contatos_pedidos(df_pedidos=None, df_clientes=None):
    """Sincroniza contatos dos clientes em todos os pedidos existentes."""
    pedidos = carregar_pedidos().copy()
    clientes = df_clientes if df_clientes is not None else carregar_clientes()

    if pedidos is None or clientes is None or pedidos.empty or clientes.empty:
        return 0, 0

    clientes_norm = clientes.copy()
    clientes_norm['Nome'] = clientes_norm['Nome'].fillna("").astype(str).str.strip()
    clientes_norm['Contato'] = clientes_norm['Contato'].fillna("").astype(str).apply(limpar_telefone)

    mapa_contatos = clientes_norm.set_index('Nome')['Contato'].to_dict()

    atualizados = 0
    for idx, pedido in pedidos.iterrows():
        nome = str(pedido.get('Cliente', '')).strip()
        if not nome:
            continue

        contato_cliente = mapa_contatos.get(nome, "")
        contato_atual = str(pedido.get('Contato', '')) if pd.notna(pedido.get('Contato', '')) else ""

        if contato_cliente and contato_cliente != contato_atual:
            pedidos.at[idx, 'Contato'] = contato_cliente
            atualizados += 1

    if atualizados > 0:
        if not salvar_pedidos(pedidos):
            logger.error("❌ Erro ao salvar pedidos durante sincronização de contatos")
            return 0, len(mapa_contatos)
        st.session_state.pedidos = carregar_pedidos()

    return atualizados, len(mapa_contatos)

@transacional
def sincronizar_dados_cliente(nome_cliente, contato, nome_cliente_antigo=None, observacoes="", *, enviar_backup=True):
    """Sincroniza dados de cliente entre pedidos e cadastro de clientes."""
    try:
        logger.info(f"🔄 INICIANDO sincronizar_dados_cliente - Nome: '{nome_cliente}', Contato: '{contato}', Nome_Antigo: '{nome_cliente_antigo}'")

        if not nome_cliente or not nome_cliente.strip():
            logger.warning("sincronizar_dados_cliente: nome_cliente vazio")
            return False, "Nome do cliente não pode ser vazio", "erro"

        nome_cliente = nome_cliente.strip()
        contato_limpo = limpar_telefone(contato) if contato else ""

        logger.info(f"📋 Após limpeza - Nome: '{nome_cliente}', Contato_Limpo: '{contato_limpo}'")

        df_clientes = carregar_clientes().copy()
        from config import ARQUIVO_CLIENTES
        from integridade import precisa_recuperar, nome_busca
        if precisa_recuperar(ARQUIVO_CLIENTES, df_clientes):
            return False, 'Base de clientes incompleta. Abra uma nova sessão para recuperá-la.', 'erro'
        revisao_clientes = df_clientes.attrs.copy()
        eventos_cliente = []
        def _registrar_depois(*args, **kwargs):
            eventos_cliente.append((args, kwargs))
        logger.info(f"📊 Clientes carregados: {len(df_clientes)} registros")

        alterado = False
        tipo_operacao = "sem_alteracao"
        mensagem = ""

        # Ignora maiúsculas e acentos ("Joao" encontra "João"), como a busca de clientes.
        nomes = df_clientes['Nome'].map(nome_busca)
        encontrados = df_clientes[nomes == nome_busca(nome_cliente)]
        if len(encontrados) > 1:
            # Base com grafias que só diferem no acento: vale o cadastro idêntico, se houver um só.
            exatos = encontrados[encontrados['Nome'].str.strip().str.casefold() == nome_cliente.casefold()]
            if len(exatos) != 1:
                return False, 'Há cadastros com o mesmo nome. Revise a base de clientes.', 'erro'
            encontrados = exatos
        if encontrados.empty:
            novo = dict(Nome=nome_cliente, Contato=contato_limpo, Observacoes=observacoes or '')
            df_clientes = pd.concat([df_clientes, pd.DataFrame([novo])], ignore_index=True)
            _registrar_depois('CRIAR_CLIENTE', 0, 'Nome', '', nome_cliente)
            alterado, tipo_operacao, mensagem = True, 'criado', 'Cliente cadastrado.'
        else:
            idx = encontrados.index[0]
            for campo, valor in [('Contato', contato_limpo), ('Observacoes', observacoes)]:
                if valor and valor != df_clientes.at[idx, campo]:
                    _registrar_depois('ATUALIZAR_CLIENTE', 0, campo, df_clientes.at[idx, campo], valor)
                    df_clientes.at[idx, campo] = valor
                    alterado, tipo_operacao, mensagem = True, 'atualizado', 'Cadastro atualizado.'

        if alterado:
            logger.info("💾 SALVANDO alterações no banco de clientes...")

            df_clientes.attrs = revisao_clientes
            if salvar_clientes(df_clientes):
                for args, kwargs in eventos_cliente:
                    registrar_alteracao(*args, **kwargs)
                logger.info("✅ Banco de clientes salvo com sucesso!")

                st.session_state.clientes = carregar_clientes()
                logger.info(f"🔄 Session state de clientes recarregado. Total: {len(st.session_state.clientes)} clientes")

                logger.info(f"✅✅✅ Sincronização de cliente CONCLUÍDA COM SUCESSO: {mensagem}")

                if enviar_backup:
                    sincronizar_automaticamente(operacao="atualizar_cliente")

                return True, mensagem, tipo_operacao
            else:
                logger.error("❌ ERRO ao salvar dados de cliente no arquivo")
                return False, "Erro ao salvar dados do cliente", "erro"
        else:
            logger.info(f"ℹ️ Cliente '{nome_cliente}' já está atualizado - Nenhuma alteração necessária")
            return True, "Cliente já está atualizado", "sem_alteracao"

    except Exception as e:
        logger.error(f"❌❌❌ ERRO CRÍTICO em sincronizar_dados_cliente: {e}", exc_info=True)
        return False, f"Erro ao sincronizar dados: {str(e)}", "erro"
