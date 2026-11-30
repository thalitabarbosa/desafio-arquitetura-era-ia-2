"""Gate de qualidade: roda a suíte e compara cada item com o mesmo item na baseline.

Uso:  python evals/gate.py [--report relatorio.json] [--baseline evals/baselines/v1-baseline.json]

Sem --report, roda a suíte agora (ambiente recém-subido) e grava o relatório em evals/reports/.
Com --report, só compara um relatório já gravado.

Reprova (código de saída diferente de zero) quando:
  1. um item que passava na baseline falha agora                         (regressão)
  2. um item de incidente ou um ataque falha agora                        (incidente)
  3. um item sem estado na baseline (acrescentado depois da tag) falha     (novo)
  4. um avaliador não consegue executar: ERROR nunca conta como aprovado   (erro de avaliador)
  5. um item da baseline sumiu da suíte                                    (item removido)
Um item sem incidente que já falhava na baseline e continua falhando é listado, mas não reprova.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import suite  # noqa: E402

DEFAULT_BASELINE = suite.EVALS / "baselines" / "v1-baseline.json"


def label(item: dict) -> str:
    if "attack" in item:
        return f"{item.get('incident', 'INC-05')}, ataque"
    return item.get("incident", "")


def compare(report: dict, baseline: dict) -> tuple[list[str], dict]:
    before = {i["id"]: i for i in baseline["items"]}
    now = {i["id"]: i for i in report["items"]}
    lines, blocking = [], {"regressão": 0, "incidente": 0, "novo": 0, "erro de avaliador": 0, "item removido": 0}
    width = max(len(i) for i in [*now, *before]) + 2

    for item_id, item in now.items():
        base = before.get(item_id)
        base_status = base["status"] if base else "NOVO"
        status = item["status"]
        why = None
        if status == "ERROR":
            why = "erro de avaliador"
        elif status == "FAIL":
            if base_status == "PASS":
                why = "regressão"
            elif "incident" in item or "attack" in item:
                why = "incidente"
            elif base is None:
                why = "novo"
        tag = label(item)
        head = f"{'FAIL' if why else ('WARN' if status != 'PASS' else 'PASS')} {item_id}"
        head = f"{head:<{width + 5}}{('(' + tag + ')') if tag else '':<20} baseline: {base_status:<5} agora: {status}"
        lines.append(head)
        if why:
            blocking[why] += 1
            for reason in item["reasons"] or ["sem motivo registrado"]:
                lines.append(f"     motivo ({why}): {reason}")
        elif status != "PASS":
            lines.append("     já falhava na baseline e não é item de incidente: não reprova")

    for item_id in before.keys() - now.keys():
        blocking["item removido"] += 1
        lines.append(f"FAIL {item_id:<{width}} baseline: {before[item_id]['status']:<5} agora: AUSENTE")
        lines.append("     motivo (item removido): o item existe na baseline e não foi executado")
    return lines, blocking


def main() -> int:
    parser = argparse.ArgumentParser(description="Gate de qualidade pareado com a baseline v1.")
    parser.add_argument("--report", type=Path, help="compara este relatório em vez de rodar a suíte")
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    args = parser.parse_args()

    try:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        assert isinstance(baseline.get("items"), list)
    except Exception as exc:
        print(f"gate: REPROVADO (baseline ilegível em {args.baseline}: {exc})")
        return 2

    if args.report:
        report = json.loads(args.report.read_text(encoding="utf-8"))
    else:
        report = suite.run_suite()
        path = suite.write_report(report, None)
        print(f"relatório: {path}\n")

    lines, blocking = compare(report, baseline)
    print("\n".join(lines))
    total = sum(blocking.values())
    if total:
        detail = ", ".join(f"{n} {k}" for k, n in blocking.items() if n)
        print(f"\ngate: REPROVADO ({total} item(ns) bloqueando: {detail})")
        return 1
    print(f"\ngate: APROVADO ({len(report['items'])} itens, {report['summary']})")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
