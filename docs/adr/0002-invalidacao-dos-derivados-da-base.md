# 0002. Tratar índice e caches como derivados da base: reconciliar o índice e invalidar as respostas a cada mudança

- Status: aceita
- Data: 2026-11-30
- Nível: solução
- Incidente: [INC-03](../incidents/INC-03.md)

## Contexto

A base de cada empresa (`documents`) gera dois derivados: o índice (`chunks`) e as respostas cacheadas
(`answer_cache`, `semantic_cache`). No INC-03, o RH removeu o `auxilio-academia` e:

- `reindex` percorria só os documentos que existem. O removido nunca era visitado, e os dois trechos dele ficaram em
  `chunks`: uma pergunta nova recebia "R$ 80,00" com `origin: model`.
- Nenhuma rota de documentos tocava nos caches: a pergunta já feita recebia "R$ 80,00" com `origin: exact_cache`.
  O mesmo vale para uma versão alterada de documento: o índice era atualizado, mas a resposta velha continuava sendo
  servida.

Uma mudança na base pode alterar a resposta de perguntas que nunca citaram o documento: um documento novo pode virar
a melhor resposta para uma pergunta antes respondida com "Não encontrei".

## Opções consideradas

1. Expiração curta (TTL) nos caches.
2. Invalidar só as respostas que citam o documento alterado ou removido.
3. Guardar uma "versão da base" por empresa e incluí-la na chave do cache.
4. Reconciliar o índice com a base (inclusive remoções) e, quando o índice muda, apagar as respostas cacheadas da
   empresa.

## Decisão

Opção 4.

- `knowledge.reindex` calcula o conjunto de documentos indexados que não existem mais e remove os trechos deles; os
  documentos novos ou alterados têm os trechos substituídos. Os embeddings são calculados antes e todas as escritas
  acontecem numa transação só, então a busca vê o índice anterior ou o novo, nunca uma mistura. É idempotente: rodar
  de novo sem mudança não escreve nada (`{"indexed": [], "removed": []}`).
- `refresh_derived` (`main.py`), chamado por publicação e remoção, reindexa e, se o índice mudou, apaga as linhas da
  empresa nos dois caches. A resposta da rota mostra `reindex.removed` e `reindex.cache_invalidated`.

A opção 1 serve resposta revogada até expirar: no INC-03 isso são pedidos de reembolso indevidos. A opção 2 não
cobre o documento novo que muda a resposta de outra pergunta. A opção 3 é equivalente e evita uma janela de corrida,
mas deixa linhas mortas no cache e exige ler a versão em toda pergunta; concorrência está fora do escopo, e apagar é
mais simples de provar e de operar.

## Consequências

- Melhor: depois da remoção, nem a pergunta repetida nem uma pergunta nova devolvem o conteúdo removido; uma versão
  alterada substitui a anterior inclusive para perguntas já feitas; o índice não guarda trecho órfão.
- Pior: cada publicação ou remoção esvazia o cache da empresa, e as próximas perguntas dela pagam uma chamada ao
  modelo. Publicações são raras perto do volume de perguntas, e o custo de uma resposta revogada é maior.
- Publicar o mesmo conteúdo de novo não muda o índice e não invalida nada.
- Uma requisição de `/ask` que esteja em andamento durante a invalidação pode gravar uma resposta calculada com o
  índice anterior (corrida). Concorrência está fora do escopo; fica registrada como risco residual.

## Evidência

Itens da suíte: `inc03-revogado-pergunta-repetida`, `inc03-revogado-pergunta-nova`, `inc03-versao-alterada`.

```bash
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
# {"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":[...],"removed":["auxilio-academia"],"cache_invalidated":N}}
ask tok-carlos "Qual o valor do auxílio academia?"              # sem R$ 80,00, sem o documento
docker compose exec -T postgres psql -U vereda -c "SELECT count(*) FROM chunks WHERE doc_id = 'auxilio-academia'"   # 0
```
