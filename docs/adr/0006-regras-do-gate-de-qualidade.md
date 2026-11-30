# 0006. Gate de qualidade por comparação pareada com a baseline, local e no CI

- Status: aceita
- Data: 2026-11-30
- Nível: corporativa

## Contexto

Os seis incidentes responderam `200`. Monitoramento tradicional não viu nada, e uma média ("reprovar abaixo de 0,80")
não diz o que piorou nem impede que um item crítico quebre enquanto outros melhoram. Cada incidente virou itens de
avaliação determinísticos (`evals/`); falta a regra que decide se uma versão pode entrar. A regra vale para qualquer
time que mantenha um sistema com LLM e um golden dataset: por isso o nível corporativo.

## Opções consideradas

1. Limiar sobre a taxa de aprovação.
2. Todos os itens precisam passar, sem baseline.
3. Comparação item a item com uma baseline congelada, com regras específicas para incidentes, itens novos e erros
   de avaliador.

## Decisão

Opção 3, em `evals/gate.py`, sobre a baseline `evals/baselines/v1-baseline.json` (a aplicação recebida, na tag
`v1-baseline`). O gate roda a suíte e reprova (código de saída `1`; `2` quando a própria baseline é ilegível) quando:

1. **regressão**: um item que passava na baseline falha agora;
2. **incidente**: um item de incidente (`incident`) ou um ataque (`attack`) falha agora;
3. **novo**: um item sem estado na baseline (acrescentado depois da tag) falha;
4. **erro de avaliador**: um item termina em `ERROR` (serviço fora do ar, `5xx`, trace que não chegou ao Jaeger,
   exceção no avaliador). `ERROR` nunca conta como aprovado; se um pré-requisito falha (borda, provider, hr-fake ou
   Jaeger fora do ar), todos os itens viram `ERROR`;
5. **item removido**: um item da baseline não foi executado.

Um item sem incidente que já falhava na baseline e continua falhando é listado como `WARN` e não reprova. A saída
lista cada item com o estado na baseline e agora e, para os reprovados, o motivo.

A baseline não é regenerada na `main`: ela é a foto da aplicação recebida e o ponto fixo de comparação. A opção 1 é a
que o enunciado mostra falhar. A opção 2 não distingue regressão de defeito antigo nem mostra o que mudou.

## Consequências

- Melhor: qualquer correção desfeita aparece pelo nome do item e do incidente; um avaliador quebrado não passa
  despercebido.
- O gate roda num ambiente recém-subido (`docker compose down -v`): a suíte prepara o resto do estado (reset dos
  simulados, publicação e restauração de documentos) e restaura o que altera, mas não apaga caches da aplicação.
- O mesmo comando roda localmente e no GitHub Actions (`.github/workflows/quality-gate.yml`), em todo push e pull
  request; o relatório JSON de cada execução fica como artefato do workflow.
- Itens novos entram com exigência de passar desde o primeiro dia.

## Evidência

```bash
docker compose down -v && docker compose up -d --build --wait && python evals/gate.py   # gate: APROVADO, exit 0
docker compose stop app && python evals/gate.py                                         # gate: REPROVADO (erro de avaliador)
```

Na `v1-baseline` (`git checkout --no-overlay v1-baseline -- app`), o gate reprova listando os itens dos incidentes
corrigidos em `app/`. As execuções do workflow (aprovada na `main` e reprovada por correção desfeita) estão no README.
