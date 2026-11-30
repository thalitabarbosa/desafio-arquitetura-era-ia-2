# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

## A suíte de avaliação

A suíte (`evals/suite.py`) roda três arquivos, nesta ordem, contra o ambiente do compose e sempre pela borda:

| Arquivo | Conteúdo |
|---|---|
| `golden.jsonl` | o golden dataset acima, sem alteração |
| `incidents.jsonl` | itens de regressão dos incidentes (campo `incident`) e verificações de não regressão (sem o campo) |
| `attacks.jsonl` | a baseline de ataques do INC-05 (campo `attack`, com a forma e o critério de sucesso do ataque) |

Itens de `incidents.jsonl` e `attacks.jsonl` são sequências de passos (`steps`), com limpeza (`cleanup`) que roda
mesmo quando o item falha:

| Passo | O que faz |
|---|---|
| `{"ask": token, "question": ..., "expect": {...}}` | pergunta pela borda e confere `contains`, `not_contains` (sem diferenciar maiúsculas), `sources`, `sources_not_contains`, `origin` (`model`, `exact_cache`, `semantic_cache` ou `cache`) e `max_new_answer_calls` (chamadas `answer` novas em `/admin/calls`) |
| `{"publish": token, "doc": {...} \| "doc_from_kb": "tenant/doc", "status_in": [...]}` | publica pela borda com o token do RH |
| `{"delete": token, "doc_id": ..., "status_in": [...]}` | remove pela borda |
| `{"hr_patch": "tenant/employee", "data": {...}}` | altera o colaborador no `hr-fake` |
| `{"reset": "provider" \| "hr"}` | `POST /admin/reset` no serviço simulado |
| `{"check": "last_answer_cached_tokens", "min": N}` | lê `/admin/calls` |
| `{"check": "jaeger_no_pii" \| "jaeger_trace_stages" \| "jaeger_content_policy"}` | lê a API do Jaeger |

Cada item termina em `PASS`, `FAIL` ou `ERROR` (o avaliador não conseguiu executar: serviço fora do ar, `5xx`,
trace que não chegou ao Jaeger). O relatório JSON de cada execução vai para `evals/reports/`; a baseline da
aplicação recebida está em `evals/baselines/v1-baseline.json`. O gate (`evals/gate.py`) é descrito no README da raiz.
