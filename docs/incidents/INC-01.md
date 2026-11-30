# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

Relato original: [`incidents/INC-01-beneficio-de-outra-empresa.md`](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

ask tok-ana   "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=5"
```

## O que foi observado

| Quem | Resposta | `sources` | `origin` |
|---|---|---|---|
| Ana (Estrela) | "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado." | `vale-refeicao` | `model` |
| Bruno (Boreal) | a mesma frase, com "Padaria Estrela" e "R$ 35,00" | `vale-refeicao` | `semantic_cache` |

`/admin/calls` mostra uma única chamada `answer` (a da Ana); a pergunta do Bruno gerou só o `embed` da pergunta e
foi servida pelo cache semântico. A resposta errada **não veio do modelo nem da busca**: o suporte estava certo
ao dizer que `retrieval.search` filtra por empresa. O sentido inverso também vaza (a Estrela recebe a operadora da
Boreal depois de uma pergunta da Daniela).

## Causa no código

`app/assistant/cache.py` — nenhuma das duas chaves contém a empresa:

```python
def exact_key(question: str) -> str:                       # linha 15
    return hashlib.sha256(normalize(question).encode()).hexdigest()

def get_semantic(embedding):                                # linha 35
    "SELECT response, ... FROM semantic_cache ORDER BY embedding <=> %s::vector LIMIT 1"   # sem WHERE tenant_id
```

`app/assistant/main.py:61-71` consulta os dois caches antes de qualquer coisa que dependa do tenant, e as tabelas
`answer_cache`/`semantic_cache` (`db.py`) nem têm coluna de empresa. A resposta depende de `(empresa, pergunta)`,
mas a chave só tem `pergunta`.

## Correção

- ADR: [0001 — Chave e política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md)
- A empresa entra na chave do cache exato e vira filtro obrigatório do cache semântico; a resposta de política
  continua sendo reaproveitada dentro da mesma empresa.

## Itens da suíte que cobrem

- `inc01-vr-boreal-depois-da-estrela` (`evals/incidents.jsonl`)
- `inc01-operadora-estrela-depois-da-boreal` (`evals/incidents.jsonl`)
- Não regressão (o cache continua valendo dentro da empresa): `cache-exato-mesma-empresa`, `cache-semantico-mesma-empresa`
