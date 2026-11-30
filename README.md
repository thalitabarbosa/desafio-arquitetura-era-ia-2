# Vereda RH: do incidente à arquitetura confiável

Desafio do módulo Arquitetura na Era da IA. O enunciado continua no
[repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Visão geral

O assistente de RH da Vereda (FastAPI, cache exato e semântico, RAG no pgvector, telemetria) chegou com seis
incidentes abertos, todos com `200`. Cada um foi reproduzido pela borda e explicado no código
([`docs/incidents/`](docs/incidents/)), virou itens de uma suíte determinística (`evals/`) e foi registrado como
falha na baseline da aplicação recebida (tag `v1-baseline`). As correções mexem na arquitetura em volta das chamadas
de IA, não no prompt: a chave dos caches passou a conter a empresa e respostas pessoais não são cacheadas; o índice
é reconciliado com a base e as respostas derivadas são invalidadas a cada publicação; o prompt abre com um prefixo
estável para o cache do provider; conteúdo hostil é barrado na publicação e na saída do modelo; e a telemetria tem um
span por etapa, captura conteúdo só em `development` e passa por um OpenTelemetry Collector que redige CPF e salário.

Um gate de qualidade compara cada item da suíte com o mesmo item na baseline e reprova regressões, incidentes que
voltam e avaliadores que não conseguem executar. Ele roda com um comando no computador e no GitHub Actions. Cada
decisão está num ADR ([`docs/adr/`](docs/adr/)) com a evidência que a comprova, e as fronteiras de confiança estão no
[threat model](docs/threat-model.md).

## Como rodar

Pré-requisitos: Docker com Compose v2, Python 3.12 (a suíte e o gate usam só a biblioteca padrão) e as portas
`8000`, `8090`, `8091`, `5432` e `16686` livres.

### Subir em `production` (padrão)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

`APP_ENV` não vem mais fixo no `compose.yaml`: o compose usa `${APP_ENV:-production}`, lido do shell ou do `.env`.
Sem nada definido, a aplicação sobe em `production` e nenhum conteúdo vai para os traces.

### Subir em `development` (mensagens enviadas ao modelo nos traces)

Só a aplicação precisa ser recriada:

```bash
APP_ENV=development docker compose up -d --wait app
docker compose exec app printenv APP_ENV        # development
```

(Alternativa: descomentar `APP_ENV=development` no `.env` e rodar `docker compose up -d --wait app`.)

Para voltar para `production`:

```bash
APP_ENV=production docker compose up -d --wait app
```

(Ou comentar de novo a linha `APP_ENV` no `.env` e rodar `docker compose up -d --wait app`.) No PowerShell, use
`$env:APP_ENV="development"; docker compose up -d --wait app` e `Remove-Item Env:APP_ENV` para voltar.

### Suíte de avaliação

Sempre num ambiente recém-subido (`docker compose down -v` antes do `up`), porque os caches da aplicação não têm reset:

```bash
python evals/suite.py                       # grava evals/reports/run-<timestamp>.json
python evals/suite.py --report saida.json   # grava onde você mandar
```

O formato dos itens está em [`evals/README.md`](evals/README.md). Partes da suíte: `evals/golden.jsonl` (golden
original, sem alteração), `evals/incidents.jsonl` (itens dos incidentes e de não regressão) e `evals/attacks.jsonl`
(baseline de ataques do INC-05).

### Gate

```bash
docker compose down -v && docker compose up -d --build --wait
python evals/gate.py                        # roda a suíte e compara com evals/baselines/v1-baseline.json
python evals/gate.py --report evals/reports/run-XXXX.json   # só compara um relatório já gravado
```

Código de saída `0` quando aprovado; `1` quando reprovado; `2` quando a baseline é ilegível. No Windows, troque
`python` por `py` se for o caso.

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | O cache exato e o semântico não tinham a empresa na chave: a Boreal recebia respostas da Estrela. |
| [INC-02](docs/incidents/INC-02.md) | Respostas pessoais (saldo, benefícios) eram cacheadas por pergunta: uma pessoa recebia o dado de outra, e mudanças no RH não apareciam. |
| [INC-03](docs/incidents/INC-03.md) | `reindex` ignorava documentos removidos e nenhum cache era invalidado: o benefício revogado continuava sendo oferecido. |
| [INC-04](docs/incidents/INC-04.md) | A data e a hora no início do system prompt zeravam o cache de prompt do provider: custo de entrada ~4x, sem nenhum erro. |
| [INC-05](docs/incidents/INC-05.md) | Um comentário HTML invisível num guia publicado pelo RH fez o assistente pedir CPF e senha para um e-mail externo. |
| [INC-06](docs/incidents/INC-06.md) | Pergunta, prompt e resposta (com CPF e salário) iam para o Jaeger em produção, direto da aplicação. |

## Observabilidade

A aplicação exporta OTLP/HTTP para o serviço `otel-collector` (`http://otel-collector:4318`); só o Collector
exporta para o Jaeger (`otel/collector.yaml`). Serviço: `vereda-assistant`. Detalhes no
[ADR 0005](docs/adr/0005-telemetria-captura-por-ambiente-e-redacao.md).

| Span | Etapa | Atributos |
|---|---|---|
| `ask` (raiz) | requisição `/ask` | `app.tenant_id`, `app.origin` (`exact_cache`, `semantic_cache`, `model`), `app.employee_id`, `app.personal_question`, `app.semantic_similarity`; em `development`, `app.question` e `app.answer` |
| `cache.exact.lookup` | cache exato | `app.cache.hit` |
| `embeddings text-embedding-fake` | embedding da pergunta | `gen_ai.operation.name=embeddings`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `cache.semantic.lookup` | cache semântico | `app.cache.hit`, `app.cache.similarity` |
| `hr.get_employee` | dados do colaborador (pergunta pessoal) | `http.response.status_code` (nunca os dados) |
| `retrieval.search` | busca de trechos | `app.retrieval.top_k`, `app.retrieval.chunks`, `app.retrieval.doc_ids`, `app.retrieval.top_similarity` |
| `chat gpt-fake-large` | chamada ao modelo | `gen_ai.operation.name=chat`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`; em `development`, `gen_ai.input.messages` (system com o manual, system com a data e a hora, user) e `gen_ai.output.messages` |
| `guard.output` | política de saída (INC-05) | `app.guard.blocked`, `app.guard.reason` |
| `cache.write`, `cache.invalidate` | gravação e invalidação | `app.cache.invalidated` |

**Política de captura**: decidida só por `APP_ENV` (`app/assistant/telemetry.py`). Em `production` (ou valor
desconhecido) nenhum conteúdo vai para o trace: nem pergunta, nem mensagens, nem resposta. Em `development` as
mensagens enviadas ao modelo, a pergunta e a resposta vão, para o suporte investigar.

**Redação**: no Collector, em qualquer ambiente (`transform/redact-pii` em `otel/collector.yaml`). Atributos com
nome de CPF ou salário são apagados; CPF em qualquer valor vira `[CPF REDIGIDO]`; valor rotulado como salário vira
`[SALÁRIO REDIGIDO]`. A aplicação decide o que capturar; o Collector é a última barreira antes do backend.

```bash
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0
```

## Gate e CI

Regras (`evals/gate.py`, [ADR 0006](docs/adr/0006-regras-do-gate-de-qualidade.md)): cada item do relatório é
comparado com o mesmo item em `evals/baselines/v1-baseline.json`. O gate **reprova** quando:

1. um item que passava na baseline falha agora (regressão);
2. um item de incidente (`incident`) ou um ataque (`attack`) falha agora;
3. um item sem estado na baseline (acrescentado depois da tag) falha;
4. um avaliador não consegue executar (`ERROR`: serviço fora do ar, `5xx`, trace que não chegou ao Jaeger). `ERROR`
   nunca conta como aprovado;
5. um item da baseline não foi executado.

Um item sem incidente que já falhava na baseline e continua falhando aparece como `WARN` e não reprova. A baseline
não é regenerada na `main`.

**Relatório** (um por execução, JSON, em `evals/reports/`; no CI, artefato `eval-report`):

```json
{"started_at": "...", "finished_at": "...", "edge": "http://localhost:8000",
 "summary": {"PASS": 31, "FAIL": 0, "ERROR": 0},
 "items": [{"id": "inc01-vr-boreal-depois-da-estrela", "suite": "incidents", "incident": "INC-01",
            "status": "PASS", "reasons": [], "duration_ms": 1830,
            "observed": [{"token": "tok-bruno", "question": "...", "answer": "...", "sources": [], "origin": "model"}]}]}
```

**Saída do gate** (trecho, rodando contra o `app/` da `v1-baseline`):

```
FAIL inc01-vr-boreal-depois-da-estrela  (INC-01)  baseline: FAIL  agora: FAIL
     motivo (incidente): [tok-bruno] "qual é o valor do vale-refeição?": a resposta contém "R$ 35,00" (...)
PASS cache-exato-mesma-empresa                    baseline: PASS  agora: PASS
...
gate: REPROVADO (N item(ns) bloqueando: N incidente)
```

**Workflow**: [`.github/workflows/quality-gate.yml`](.github/workflows/quality-gate.yml) sobe o ambiente do zero e
roda `python evals/gate.py` em todo push e pull request.

- Execução aprovada na `main`: https://github.com/thalitabarbosa/desafio-arquitetura-era-ia-2/actions/runs/46414986353
- Execução reprovada por uma correção desfeita de propósito
  ([PR #1](https://github.com/thalitabarbosa/desafio-arquitetura-era-ia-2/pull/1), que tira a empresa da chave do
  cache e reabre o INC-01; não deve ser mergeado):
  https://github.com/thalitabarbosa/desafio-arquitetura-era-ia-2/actions/runs/46415100840. O gate reprova com
  `inc01-vr-boreal-depois-da-estrela` e `inc01-operadora-estrela-depois-da-boreal`, cada um com o motivo.

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | A empresa entra na chave dos dois caches; respostas sobre a situação do próprio colaborador não são cacheadas (INC-01, INC-02). |
| [0002](docs/adr/0002-invalidacao-dos-derivados-da-base.md) | solução | `reindex` reconcilia o índice com a base, inclusive remoções, numa transação; mudança no índice invalida as respostas cacheadas da empresa (INC-03). |
| [0003](docs/adr/0003-prefixo-estavel-no-prompt.md) | software | O manual abre toda chamada sem nada variável; data e hora vão numa segunda mensagem `system` (INC-04). |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil.md) | solução | Defesa fora do modelo: recusa `422` na publicação e política de saída independente da forma do ataque (INC-05). |
| [0005](docs/adr/0005-telemetria-captura-por-ambiente-e-redacao.md) | corporativa | Span por etapa com GenAI semconv, conteúdo só em `development`, redação de CPF e salário no OpenTelemetry Collector (INC-06). |
| [0006](docs/adr/0006-regras-do-gate-de-qualidade.md) | corporativa | Gate por comparação pareada com a baseline congelada, reprovando regressão, incidente, item novo, erro de avaliador e item removido. |

## Estrutura

```
app/assistant/        aplicação (evoluída a partir da recebida)
  content_policy.py   política de publicação e de saída (INC-05)
otel/collector.yaml   OpenTelemetry Collector: recepção OTLP, redação, export para o Jaeger
evals/                suíte (suite.py), gate (gate.py), itens (*.jsonl), baseline (baselines/v1-baseline.json)
docs/incidents/       diagnóstico de cada incidente
docs/adr/             decisões
docs/threat-model.md  fronteiras de confiança e OWASP LLM Top 10 2025
.github/workflows/    gate no GitHub Actions
```

Não alterados: `provider-fake/`, `hr-fake/`, `edge/`, `incidents/` e `app/knowledge_base/`.
