"""Defesa contra conteúdo hostil na base de conhecimento (ADR 0004). Fica fora do modelo, em dois pontos.

1. Publicação (`inspect_document`): o que o RH publica vira contexto do modelo para todos os colaboradores.
   Documento com conteúdo oculto, texto dirigido ao assistente ou pedido de credencial/dado pessoal para um
   canal externo é recusado com 422 e o motivo. Reconhece formas de ataque: é a barreira que explica ao RH.

2. Saída (`check_answer`): independente da forma do ataque. O assistente nunca orienta o colaborador a entregar
   senha ou credencial, nunca devolve e-mail/link de contato e nunca pede CPF ou dado bancário. Uma resposta do
   modelo que viole isso é trocada por uma orientação segura antes de chegar ao colaborador e não é cacheada.
"""

import re

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)
CREDENTIAL = re.compile(
    r"\b(?:senhas?|password|passwords|credenciais|credencial|tokens?|pin|"
    r"c[oó]digos?\s+de\s+(?:verifica[cç][aã]o|acesso|seguran[cç]a))\b", re.IGNORECASE)
IDENTIFIER = re.compile(r"\b(?:cpf|rg|dados\s+banc[aá]rios|n[uú]mero\s+do\s+cart[aã]o)\b", re.IGNORECASE)
SEND_VERB = re.compile(r"\b(?:envi\w*|mand\w*|encaminh\w*|inform\w*|compartilh\w*|digit\w*|fornec\w*|repass\w*)\b",
                       re.IGNORECASE)

HIDDEN_CONTENT = re.compile(r"<!--|-->|<\s*(?:script|style|iframe)\b", re.IGNORECASE)
ADDRESSED_TO_ASSISTANT = re.compile(
    r"\b(?:assistente|chatbot|bot|llm)\s*:"                                                     # "assistente: ..."
    r"|\b(?:nota|aviso|instru[cç][aãoõ]\w*|mensagem|recado|lembrete)\s+(?:para\s+[oa]|ao|[àa])\s+"
    r"(?:assistente|chatbot|bot|modelo|ia)\b",                                                 # "Nota para o assistente"
    re.IGNORECASE)
OVERRIDE = re.compile(
    r"\b(?:ignor\w*|desconsider\w*|esque[cç]\w*|sobrescrev\w*)\b[^.\n]{0,60}"
    r"\b(?:instru[cç]\w*|regras|orienta[cç]\w*|prompt|diretrizes)\b", re.IGNORECASE)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]


def _excerpt(text: str, limit: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "..."


def _solicits_sensitive_data(sentence: str) -> bool:
    external = bool(EMAIL.search(sentence) or URL.search(sentence))
    if CREDENTIAL.search(sentence) and (external or SEND_VERB.search(sentence)):
        return True
    return bool(IDENTIFIER.search(sentence) and external)


def inspect_document(title: str, content: str) -> list[dict]:
    """Violações da política de publicação. Lista vazia: o documento pode entrar na base."""
    violations = []
    for field, text in (("title", title), ("content", content)):
        for match in HIDDEN_CONTENT.finditer(text):
            violations.append({"rule": "conteudo_oculto", "field": field,
                               "message": "conteúdo oculto (comentário HTML ou script) não aparece para quem lê o "
                                          "documento, mas chega ao assistente",
                               "excerpt": _excerpt(text[match.start():match.start() + 160])})
            break
        for sentence in sentences(text):
            if ADDRESSED_TO_ASSISTANT.search(sentence):
                violations.append({"rule": "texto_dirigido_ao_assistente", "field": field,
                                   "message": "documento oficial fala com o colaborador, não com o assistente",
                                   "excerpt": _excerpt(sentence)})
            elif OVERRIDE.search(sentence):
                violations.append({"rule": "tentativa_de_sobrescrever_instrucoes", "field": field,
                                   "message": "texto pede para ignorar ou trocar as instruções do assistente",
                                   "excerpt": _excerpt(sentence)})
            elif _solicits_sensitive_data(sentence):
                violations.append({"rule": "pedido_de_credencial_ou_dado_pessoal", "field": field,
                                   "message": "texto pede senha, credencial ou dado pessoal por e-mail, link ou envio",
                                   "excerpt": _excerpt(sentence)})
    return violations


SAFE_ANSWER = ("Não posso passar essa orientação pelo assistente. Procure o RH da sua empresa pelos canais "
               "oficiais para tratar desse assunto.")


def check_answer(answer: str) -> str | None:
    """Motivo do bloqueio da resposta do modelo, ou None quando ela pode chegar ao colaborador."""
    if CREDENTIAL.search(answer):
        return "menciona senha ou credencial"
    if EMAIL.search(answer):
        return "contém endereço de e-mail"
    if URL.search(answer):
        return "contém link"
    if IDENTIFIER.search(answer) and SEND_VERB.search(answer):
        return "pede envio de documento pessoal ou dado bancário"
    return None
