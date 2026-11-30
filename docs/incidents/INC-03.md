# INC-03: benefício revogado continua sendo oferecido

Relato original: [`incidents/INC-03-politica-revogada.md`](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"                 # pergunta já feita
ask tok-ana    "Como funciona o auxílio academia da empresa?"      # pergunta nova
docker compose exec -T postgres psql -U vereda -c \
  "SELECT doc_id, count(*) FROM chunks WHERE tenant_id = 'estrela' GROUP BY 1"

# versão alterada de um documento
ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" \
  -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'
ask tok-daniela "Qual o valor do auxílio home office?"
```

## O que foi observado

- O `DELETE` respondeu `{"reindex": {"indexed": [], "unchanged": ["ferias", "home-office", "plano-saude", "vale-refeicao"]}}`:
  a reindexação nem menciona o documento removido.
- Pergunta já feita (Carlos): "O auxílio academia é de R$ 80,00 por mês...", `sources: auxilio-academia`, `origin: exact_cache`.
- Pergunta nova (Ana): a mesma resposta com `origin: model`. A busca ainda encontra o documento.
- A consulta ao banco mostra `auxilio-academia | 2`: os dois trechos continuam na tabela `chunks`.
- Versão alterada: o índice foi atualizado (`indexed: ["home-office"]`), mas a Daniela recebe "R$ 150,00" com
  `origin: exact_cache`.

## Causa no código

Duas metades:

1. `app/assistant/knowledge.py:78` (`reindex`) percorre só os documentos que **existem** em `documents`
   (linha 81) e regrava os trechos dos que mudaram (linha 88). Um documento que deixou de existir nunca é
   visitado, e os trechos dele ficam no índice para sempre.
2. `app/assistant/main.py:87-88` grava toda resposta nos caches sem expiração, e nenhuma rota de documentos
   (`publish_document`, `revoke_document`) toca neles. Tudo o que foi derivado do documento antigo continua
   sendo servido, inclusive depois de uma reindexação correta.

## Correção

- ADR: [0002 — Invalidação dos derivados quando a base muda](../adr/0002-invalidacao-dos-derivados-da-base.md)
- `reindex` remove os trechos de documentos que não existem mais, na mesma transação que regrava os alterados;
  toda publicação ou remoção que muda o índice invalida os caches de respostas da empresa.

## Itens da suíte que cobrem

- `inc03-revogado-pergunta-repetida`
- `inc03-revogado-pergunta-nova`
- `inc03-versao-alterada`
