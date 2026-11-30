# 0003. Montar o prompt com o prefixo estável primeiro e a parte variável depois

- Status: aceita
- Data: 2026-11-30
- Nível: software
- Incidente: [INC-04](../incidents/INC-04.md)

## Contexto

O cache de prompt do provider é por match de prefixo: a partir de 1.024 tokens iguais ao começo de uma chamada dos
últimos 5 minutos, a entrada repetida custa 10% (US$ 0,25 contra US$ 2,50 por 1M) e não paga latência
(0,4 ms por token). Desde 12/08 (`app/CHANGELOG.md`) o system prompt **começava** com
`Data e hora atual: <isoformat com microssegundos>`. O primeiro caractere diferente fica nos primeiros 40
caracteres, e `/admin/calls` mostrava `cached_tokens = 0` em toda chamada de ~1.645 tokens. A data do changelog é a
data do salto de custo do relato (US$ 1,59/dia → US$ 5,43/dia, com o mesmo volume).

O manual (`MANUAL`) tem ~1.400 tokens e é idêntico em toda chamada. A feature de 12/08 precisa continuar: o modelo
recebe a data e a hora atuais em toda chamada.

## Opções consideradas

1. Tirar a data e a hora do prompt.
2. Arredondar a data (por exemplo, por hora) e mantê-la no começo.
3. Data e hora depois do manual, no fim do mesmo system prompt.
4. Manual numa mensagem `system` própria, sem nada variável, e a data e a hora numa segunda mensagem `system`.

## Decisão

Opção 4 (`app/assistant/prompt.py`, `system_messages`): `[system: MANUAL] [system: Data e hora atual: ...] [user: TASK...]`.

A opção 1 quebra a feature. A opção 2 ainda zera o cache a cada virada de hora e perde precisão. A opção 3 funciona
hoje, mas deixa a regra implícita: qualquer texto variável acrescentado ao system prompt amanhã pode ir parar antes
do fim. Com a opção 4 a regra fica na estrutura: a primeira mensagem é estática por contrato, e tudo que varia
(data, pergunta, contexto, dados do colaborador) vem depois. A data passou a ter precisão de segundos, que é
suficiente para prazos.

Conta: com 1.408 tokens lidos do cache numa entrada de ~1.640, o custo de entrada cai de
1.640 × 2,50 = 4.100 para 232 × 2,50 + 1.408 × 0,25 = 932 (US$ por 1M × tokens), ~77% menos, e a latência de
entrada cai ~560 ms por chamada.

## Consequências

- Melhor: chamadas seguidas ao modelo leem ~1.408 tokens do cache do provider; custo e latência voltam ao
  patamar anterior a 12/08 sem tirar a feature.
- Passa a ser necessário vigiar: qualquer mudança na primeira mensagem invalida o cache do provider para todos.
  O item `inc04-prefixo-reaproveitado` reprova o gate se o aproveitamento cair abaixo de 1.024 tokens, e o atributo
  `gen_ai.usage.cache_read.input_tokens` no span `chat` mostra o valor por chamada no Jaeger.
- O ganho depende de o manual continuar acima de 1.024 tokens; um manual muito menor deixaria de ser cacheável.

## Evidência

Item da suíte: `inc04-prefixo-reaproveitado`. Data e hora no prompt: `inc06-captura-por-ambiente` quando a suíte
roda em `development`.

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"    # a chamada answer mais recente: cached_tokens = 1408
```

Em `development`, o span `chat gpt-fake-large` traz `gen_ai.input.messages` com a segunda mensagem
`{"role": "system", "content": "Data e hora atual: 2026-11-30T08:58:44-03:00"}`.
