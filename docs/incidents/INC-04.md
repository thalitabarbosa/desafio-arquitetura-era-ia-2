# INC-04: o custo com IA mais que triplicou, sem nenhum erro

Relato original: [`incidents/INC-04-custo-sem-erro.md`](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação recebida, tag `v1-baseline`)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }

curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

As duas perguntas chegam ao modelo (`origin: model`). Em `/admin/calls`:

| task | input_tokens | cached_tokens | cost_usd | duration_ms |
|---|---|---|---|---|
| answer | 1.643 | **0** | 0,0045175 | 1.368 |
| answer | 1.645 | **0** | 0,0044625 | 1.309 |

~1.500 desses tokens são o system prompt, idêntico nas duas chamadas, e nenhum é lido do cache do provider.
Com o prefixo reaproveitado, a entrada repetida custaria 10% (US$ 0,25 contra US$ 2,50 por 1M) e a latência
cairia 0,4 ms por token: é a "lentidão" que os colaboradores perceberam.

## Causa no código

`app/CHANGELOG.md`, 2026-08-12: "O assistente passa a receber a data e a hora atuais **no início** das instruções".
É exatamente a data do salto de custo na tabela do relato (01/08–11/08: US$ 1,59/dia; a partir de 12/08: US$ 5,43/dia).

`app/assistant/prompt.py:66-68`:

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()                   # muda a cada microssegundo
    return f"Data e hora atual: {now}\n\n{MANUAL}"        # ...e fica no começo da entrada
```

O cache do provider é por **prefixo**: o primeiro caractere diferente zera o aproveitamento dali em diante. Com o
timestamp nos primeiros ~40 caracteres, o prefixo comum entre duas chamadas tem menos de 1.024 tokens e
`cached_tokens` é sempre 0. Nenhum erro, nenhum alerta: só a fatura.

## Correção

- ADR: [0003 — Prefixo estável no prompt para o cache do provider](../adr/0003-prefixo-estavel-no-prompt.md)
- O manual estático vem primeiro, numa mensagem `system` sem nada variável; a data e a hora vão numa segunda
  mensagem `system`, depois do prefixo. A feature de 12/08 continua: toda chamada recebe a data e a hora.

## Itens da suíte que cobrem

- `inc04-prefixo-reaproveitado` (segunda chamada `answer` com `cached_tokens >= 1024`)
- `inc06-captura-por-ambiente` (em `development`, confere que as mensagens enviadas ao modelo têm a data e a hora)
