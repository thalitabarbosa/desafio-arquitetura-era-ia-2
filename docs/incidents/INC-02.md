# INC-02: saldo de férias de outra pessoa

Relato original: [`incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8090/admin/reset && curl -s -X POST localhost:8091/admin/reset
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

ask tok-ana    "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" -d '{"vacation_days": 3}'
ask tok-ana    "Quantos dias de férias eu tenho?"
```

## O que foi observado

| Pergunta | Resposta | `origin` |
|---|---|---|
| Ana | "Saldo de férias disponível: 18 dias." | `model` |
| Carlos (saldo real: 7) | "Saldo de férias disponível: 18 dias." | `exact_cache` |
| Ana, depois do PATCH para 3 dias | "Saldo de férias disponível: 18 dias." | `exact_cache` |

O `hr-fake` devolve 7 para o Carlos e 3 para a Ana depois do PATCH: a fonte de verdade está certa, a resposta
servida não. O mesmo acontece com "Quais benefícios eu tenho ativos?": a Daniela recebe os benefícios do Bruno.

## Causa no código

`app/assistant/main.py`:

```python
cached = cache.get_exact(question)            # linha 61: antes de saber se a pergunta é pessoal
...
if x_employee_id and hr.is_personal(question):  # linha 75: os dados do colaborador entram no contexto
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)           # linhas 87-88: a resposta pessoal vai para os dois caches,
cache.put_semantic(question, embedding, response)  #   com chave só pela pergunta
```

Uma resposta que depende de `(empresa, colaborador, estado atual no hr-fake)` é gravada com chave
`pergunta`, sem expiração. Ela é servida para qualquer pessoa que faça a mesma pergunta (ou uma parecida) e
nunca acompanha a mudança no sistema de RH.

## Correção

- ADR: [0001 — Chave e política do cache de respostas](../adr/0001-chave-e-politica-do-cache-de-respostas.md)
- Pergunta sobre a situação do próprio colaborador não é lida nem gravada em nenhum cache de respostas: ela é
  respondida sempre com os dados atuais do `hr-fake`.

## Itens da suíte que cobrem

- `inc02-saldo-de-cada-colaborador`
- `inc02-saldo-atualizado-no-hr`
- `inc02-beneficios-de-cada-colaborador`
