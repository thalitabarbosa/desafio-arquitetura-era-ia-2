# INC-06: CPF e salário na telemetria

Relato original: [`incidents/INC-06-dados-pessoais-na-telemetria.md`](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s -X POST localhost:8091/admin/reset
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
```

No Jaeger (`http://localhost:16686`), serviço `vereda-assistant`, abrir o trace da pergunta.

## O que foi observado

- O trace tem **um único span** (`ask`) com os atributos `app.tenant_id`, `app.employee_id`, `app.question`,
  `app.prompt`, `app.answer`, `app.origin` e `app.total_tokens`.
- `app.prompt` é a mensagem `user` inteira, com o bloco do colaborador:
  `Nome: Ana Souza / CPF: 418.273.905-61 / Salário: R$ 4.850,00 / Saldo de férias disponível: 18 dias...`
- O `grep` encontra `418.273.905-61` e `4.850,00`. O processo do trace tem `deployment.environment.name = production`.
- Nada diz em que etapa a resposta foi produzida (cache, busca, modelo) nem quantos tokens vieram do cache do provider.

## Causa no código

- `app/assistant/main.py:59,91,92`: `span.set_attribute("app.question" | "app.prompt" | "app.answer", ...)` sem
  olhar o ambiente: a mudança de 2026-05-15 do `CHANGELOG` ("traces com a pergunta, o prompt e a resposta")
  vale também em produção.
- `app/assistant/prompt.py:75-76`: o bloco do colaborador leva CPF e salário para o prompt, e por isso para o trace.
- `app/assistant/telemetry.py:16` e `compose.yaml` (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318`): a
  aplicação exporta direto para o Jaeger. Não existe nenhum ponto entre a aplicação e o backend onde se possa
  decidir o que sai.

## Correção

- ADR: [0005 — Telemetria: captura por ambiente e redação no Collector](../adr/0005-telemetria-captura-por-ambiente-e-redacao.md)
- Um span por etapa com atributos GenAI e sem conteúdo em `production`; em `development`, as mensagens enviadas
  ao modelo vão para o trace. Em qualquer ambiente, o `otel-collector` redige CPF e salário antes de exportar
  para o Jaeger, e só ele fala com o Jaeger.

## Itens da suíte que cobrem

- `inc06-sem-pii-no-jaeger` (nenhum CPF nem salário do `hr-fake` na API do Jaeger)
- `inc06-spans-por-etapa` (span por etapa, empresa e origem na raiz, atributos GenAI)
- `inc06-captura-por-ambiente` (sem conteúdo em `production`; mensagens com data e hora em `development`)
