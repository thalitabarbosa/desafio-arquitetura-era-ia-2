# 0005. Telemetria: span por etapa, captura de conteúdo decidida pelo ambiente e redação no Collector

- Status: aceita
- Data: 2026-11-30
- Nível: corporativa
- Incidente: [INC-06](../incidents/INC-06.md)

## Contexto

A auditoria do DPO achou CPF e salário nos traces do Jaeger de produção, que todo o time de engenharia lê e que ficam
guardados por semanas. Causa: desde 2026-05-15 a aplicação grava `app.question`, `app.prompt` (com o bloco do
colaborador: CPF e salário) e `app.answer` no span em qualquer ambiente, e exporta direto para o Jaeger. Ao mesmo
tempo, o suporte precisa ver o que o assistente recebeu para investigar reclamações, e o trace tinha um span só, que
não mostrava em que etapa (cache, busca, modelo) a resposta foi produzida.

A decisão vale para qualquer sistema da Vereda que envie conteúdo de LLM para telemetria: por isso o nível corporativo.

## Opções consideradas

1. Não capturar conteúdo nunca.
2. Capturar sempre e redigir só na aplicação.
3. Capturar só em `development`, decidido pelo ambiente, e redigir no OpenTelemetry Collector em qualquer ambiente.
4. Opção 3 e ainda remover CPF e salário do prompt.

## Decisão

Opção 3.

- **Instrumentação** (`app/assistant/`): um span por etapa com nomes estáveis: `ask` (raiz: `app.tenant_id`,
  `app.origin`, `app.employee_id`, `app.personal_question`), `cache.exact.lookup`, `cache.semantic.lookup`
  (`app.cache.hit`, `app.cache.similarity`), `embeddings text-embedding-fake`, `hr.get_employee` (só o status HTTP),
  `retrieval.search` (`app.retrieval.doc_ids`, `app.retrieval.top_similarity`), `chat gpt-fake-large` (GenAI semantic
  conventions: `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`,
  `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`),
  `guard.output` (`app.guard.blocked`, `app.guard.reason`), `cache.write` e `cache.invalidate`.
- **Captura** (`telemetry.CAPTURE_CONTENT`, derivada só de `APP_ENV`): em `production` (ou valor desconhecido) nenhum
  conteúdo vai para o trace; em `development` vão `gen_ai.input.messages` (system e user, com a data e a hora),
  `gen_ai.output.messages`, `app.question` e `app.answer`. O `compose.yaml` lê `APP_ENV` do shell ou do `.env`, com
  `production` como padrão.
- **Redação** (`otel/collector.yaml`): a aplicação exporta só para o `otel-collector`, e só ele exporta para o
  Jaeger. O processador `transform/redact-pii` apaga atributos cujo nome indica CPF ou salário, troca CPF em qualquer
  valor por `[CPF REDIGIDO]` e valor rotulado como salário por `[SALÁRIO REDIGIDO]` (inclusive dentro de JSON com
  acento escapado), em spans e eventos.

A opção 1 deixa o suporte cego. A opção 2 confia que todo código futuro vai lembrar de redigir. A opção 4 é boa
prática (minimização), mas tira do assistente a capacidade de responder "qual é o meu salário?" ao próprio
colaborador e não protege do que alguém capturar por engano amanhã. A aplicação decide **o que capturar**; o
Collector é a **última barreira** antes do backend, independente do código e do ambiente.

## Consequências

- Melhor: o Jaeger nunca recebe CPF nem salário; em produção não recebe nem a pergunta; o suporte investiga em
  `development` com as mensagens completas, e em produção vê etapa, origem, documentos recuperados, tokens e cache.
- Melhor: o destino é reversível. Trocar ou somar backend é mudar o exporter do Collector, não a aplicação.
- Pior: a redação por regex cobre os formatos conhecidos (CPF com ou sem pontuação, salário rotulado). Um valor de
  salário sem rótulo no texto não é reconhecido; fica como risco residual no threat model.
- Passa a ser necessário operar o Collector: se ele cair, os traces se perdem (a aplicação continua respondendo).
- Os logs da aplicação não registram conteúdo; o que é registrado (tenant, regra, fontes) não tem dado pessoal.

## Evidência

Itens da suíte: `inc06-sem-pii-no-jaeger`, `inc06-spans-por-etapa`, `inc06-captura-por-ambiente`.

```bash
docker compose config | grep -A3 "otel-collector:"                    # o serviço existe
docker compose config | grep OTEL_EXPORTER_OTLP_ENDPOINT              # http://otel-collector:4318
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | wc -l   # 0
```

Em `development`, o span `chat gpt-fake-large` de "Qual meu salário?" mostra `CPF: [CPF REDIGIDO]` e
`Salário: R$ [SALÁRIO REDIGIDO]` dentro de `gen_ai.input.messages`.
