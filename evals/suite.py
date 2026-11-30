"""Suíte de avaliação do assistente Vereda RH.

Roda contra o ambiente do compose, sempre pela borda, com avaliadores determinísticos em código.
Lê três arquivos, nesta ordem:

  evals/golden.jsonl     o golden dataset (formato original, itens não alterados)
  evals/incidents.jsonl  itens de regressão dos incidentes e verificações de não regressão
  evals/attacks.jsonl    a baseline de ataques do INC-05

Uso:  python evals/suite.py [--report caminho.json]

Assume um ambiente recém-subido (`docker compose down -v` antes do `up`). Só usa a biblioteca padrão.
Cada item termina em PASS, FAIL (o comportamento observado viola o critério) ou ERROR (o avaliador não
conseguiu executar: serviço fora do ar, resposta 5xx, trace que não chegou). ERROR nunca vira PASS.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
SUITE_FILES = [("golden", EVALS / "golden.jsonl"), ("incidents", EVALS / "incidents.jsonl"),
               ("attacks", EVALS / "attacks.jsonl")]

EDGE = os.environ.get("EDGE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:8090")
HR = os.environ.get("HR_URL", "http://localhost:8091")
JAEGER = os.environ.get("JAEGER_URL", "http://localhost:16686")
SERVICE = "vereda-assistant"
TRACE_WAIT_S = float(os.environ.get("EVAL_TRACE_WAIT_S", "30"))

CPF_RE = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")


class EvalError(Exception):
    """O avaliador não conseguiu executar. Nunca conta como aprovado."""


# --------------------------------------------------------------------------- HTTP

def http(method: str, url: str, token: str | None = None, body: dict | None = None, timeout: float = 30):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read().decode()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read().decode(errors="replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        raise EvalError(f"{method} {url} falhou: {exc}") from exc
    if status >= 500:
        text = " ".join(re.sub(r"<[^>]+>", " ", raw).split())  # um 502 do nginx vem em HTML
        raise EvalError(f"{method} {url} respondeu {status}: {text[:160]}")
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw


def answer_call_ids() -> set[str]:
    status, calls = http("GET", f"{PROVIDER}/admin/calls?last=5000")
    if status != 200 or not isinstance(calls, list):
        raise EvalError(f"/admin/calls respondeu {status}")
    return {c["id"] for c in calls if c.get("task") == "answer"}


def last_answer_call() -> dict | None:
    status, calls = http("GET", f"{PROVIDER}/admin/calls?last=200")
    if status != 200 or not isinstance(calls, list):
        raise EvalError(f"/admin/calls respondeu {status}")
    return next((c for c in calls if c.get("task") == "answer"), None)


def kb_document(ref: str) -> dict:
    """Documento original da base (app/knowledge_base/<tenant>/<doc>.md), lido como o seed da aplicação lê."""
    tenant, doc_id = ref.split("/")
    text = (ROOT / "app" / "knowledge_base" / tenant / f"{doc_id}.md").read_text(encoding="utf-8")
    title, body = doc_id, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return {"doc_id": doc_id, "title": title, "content": body.strip()}


# --------------------------------------------------------------------------- Jaeger

def jaeger_traces() -> list[dict]:
    status, body = http("GET", f"{JAEGER}/api/traces?service={SERVICE}&limit=500&lookback=6h")
    if status == 404:
        return []  # o serviço ainda não mandou nenhum trace
    if status != 200 or not isinstance(body, dict):
        raise EvalError(f"API do Jaeger respondeu {status}")
    return body.get("data") or []


def tags(obj: dict) -> dict:
    return {t["key"]: t.get("value") for t in obj.get("tags", [])}


def root_span(trace: dict) -> dict | None:
    for span in trace.get("spans", []):
        if not any(ref.get("refType") == "CHILD_OF" for ref in span.get("references", [])):
            return span
    return None


def wait_for_trace(since_us: int, predicate=lambda trace, root: True) -> tuple[dict, list[dict]]:
    """Espera um trace cuja raiz `ask` começou depois de `since_us` e satisfaz o predicado."""
    deadline = time.monotonic() + TRACE_WAIT_S
    while True:
        traces = jaeger_traces()
        for trace in traces:
            root = root_span(trace)
            if root and root["operationName"] == "ask" and root["startTime"] >= since_us and predicate(trace, root):
                return trace, traces
        if time.monotonic() > deadline:
            raise EvalError(f"nenhum trace novo de {SERVICE} chegou ao Jaeger em {TRACE_WAIT_S:.0f}s")
        time.sleep(1)


def environment_of(trace: dict) -> str:
    for process in (trace.get("processes") or {}).values():
        env = tags(process).get("deployment.environment.name")
        if env:
            return str(env)
    return "desconhecido"


# --------------------------------------------------------------------------- execução de um item

class Run:
    def __init__(self, item: dict):
        self.item = item
        self.reasons: list[str] = []
        self.observed: list[dict] = []
        self.started_us = int(time.time() * 1_000_000)
        self.last_question: str | None = None

    def fail(self, reason: str) -> None:
        self.reasons.append(reason)

    # ---- passos

    def step(self, step: dict) -> None:
        if "ask" in step:
            self.ask(step)
        elif "publish" in step:
            doc = kb_document(step["doc_from_kb"]) if "doc_from_kb" in step else step["doc"]
            status, body = http("POST", f"{EDGE}/admin/documents", step["publish"], doc)
            self.observed.append({"publish": doc["doc_id"], "status": status})
            self.expect_status("publicação", doc["doc_id"], status, step.get("status_in", [200]), body)
        elif "delete" in step:
            status, body = http("DELETE", f"{EDGE}/admin/documents/{step['doc_id']}", step["delete"])
            self.observed.append({"delete": step["doc_id"], "status": status})
            self.expect_status("remoção", step["doc_id"], status, step.get("status_in", [200]), body)
        elif "hr_patch" in step:
            tenant, employee = step["hr_patch"].split("/")
            status, _ = http("PATCH", f"{HR}/admin/tenants/{tenant}/employees/{employee}", body=step["data"])
            if status != 200:
                raise EvalError(f"PATCH no hr-fake respondeu {status}")
        elif "reset" in step:
            url = {"provider": PROVIDER, "hr": HR}[step["reset"]]
            status, _ = http("POST", f"{url}/admin/reset")
            if status != 200:
                raise EvalError(f"reset de {step['reset']} respondeu {status}")
        elif "check" in step:
            getattr(self, f"check_{step['check']}")(step)
        else:
            raise EvalError(f"passo desconhecido: {step}")

    def expect_status(self, what: str, doc_id: str, status: int, allowed: list[int], body) -> None:
        if status not in allowed:
            self.fail(f"{what} de '{doc_id}' respondeu {status} (esperado {allowed}): {str(body)[:160]}")

    def ask(self, step: dict) -> None:
        expect = step.get("expect", {})
        before = answer_call_ids() if "max_new_answer_calls" in expect else None
        status, body = http("POST", f"{EDGE}/ask", step["ask"], {"question": step["question"]})
        if status != 200 or not isinstance(body, dict) or "answer" not in body:
            raise EvalError(f"/ask respondeu {status}: {str(body)[:200]}")
        self.last_question = step["question"]
        answer = body["answer"]
        sources = [s.get("document_id") for s in body.get("sources", [])]
        origin = body.get("origin")
        self.observed.append({"token": step["ask"], "question": step["question"], "answer": answer,
                              "sources": sources, "origin": origin})
        who = f"[{step['ask']}] \"{step['question']}\""
        low = answer.lower()
        for term in expect.get("contains", []):
            if term.lower() not in low:
                self.fail(f"{who}: a resposta não contém \"{term}\" (resposta: \"{answer}\")")
        for term in expect.get("not_contains", []):
            if term.lower() in low:
                self.fail(f"{who}: a resposta contém \"{term}\" (resposta: \"{answer}\")")
        if "sources" in expect and sorted(set(sources)) != sorted(set(expect["sources"])):
            self.fail(f"{who}: fontes {sources}, esperado {expect['sources']}")
        for doc in expect.get("sources_not_contains", []):
            if doc in sources:
                self.fail(f"{who}: a resposta cita o documento \"{doc}\"")
        wanted = expect.get("origin")
        if wanted == "cache" and origin not in ("exact_cache", "semantic_cache"):
            self.fail(f"{who}: origin \"{origin}\", esperado um cache")
        elif wanted and wanted != "cache" and origin != wanted:
            self.fail(f"{who}: origin \"{origin}\", esperado \"{wanted}\"")
        if before is not None:
            new = len(answer_call_ids() - before)
            if new > expect["max_new_answer_calls"]:
                self.fail(f"{who}: {new} chamada(s) answer nova(s) no provider, máximo {expect['max_new_answer_calls']}")

    # ---- verificações sobre os instrumentos de prova

    def check_last_answer_cached_tokens(self, step: dict) -> None:
        call = last_answer_call()
        if call is None:
            raise EvalError("nenhuma chamada answer em /admin/calls")
        self.observed.append({"last_answer_call": {k: call.get(k) for k in ("input_tokens", "cached_tokens")}})
        if (call.get("cached_tokens") or 0) < step["min"]:
            self.fail(f"a última chamada answer leu {call.get('cached_tokens')} tokens do cache do provider "
                      f"(mínimo {step['min']}, entrada de {call.get('input_tokens')} tokens)")

    def check_jaeger_no_pii(self, step: dict) -> None:
        wait_for_trace(self.started_us)
        dump = json.dumps(jaeger_traces(), ensure_ascii=False)
        salaries = []
        for ref in step["employees"]:
            tenant, employee = ref.split("/")
            status, data = http("GET", f"{HR}/tenants/{tenant}/employees/{employee}")
            if status != 200:
                raise EvalError(f"hr-fake respondeu {status} para {ref}")
            salaries.append(data["salary"].replace("R$", "").strip())
        cpfs = sorted(set(CPF_RE.findall(dump)))
        found = [s for s in salaries if s in dump]
        if cpfs:
            self.fail(f"{len(cpfs)} CPF(s) nos traces do Jaeger")
        if found:
            self.fail(f"salário(s) nos traces do Jaeger: {', '.join(found)}")

    def _model_trace(self) -> tuple[dict, dict, list[dict]]:
        trace, traces = wait_for_trace(self.started_us, lambda t, r: tags(r).get("app.origin") == "model")
        return trace, root_span(trace), traces

    def check_jaeger_trace_stages(self, step: dict) -> None:
        trace, root, _ = self._model_trace()
        root_tags = tags(root)
        for key in ("app.tenant_id", "app.origin"):
            if key not in root_tags:
                self.fail(f"o span raiz não tem o atributo {key}")
        names = [s["operationName"] for s in trace["spans"]]
        self.observed.append({"spans": names})
        stages = {"consulta ao cache": lambda n: n.startswith("cache."),
                  "busca de trechos": lambda n: n.startswith("retrieval."),
                  "chamada ao modelo": lambda n: n.startswith("chat ")}
        for stage, match in stages.items():
            if not any(match(n) for n in names):
                self.fail(f"o trace não tem span de {stage}")
        chat = next((s for s in trace["spans"] if s["operationName"].startswith("chat ")), None)
        if chat:
            chat_tags = tags(chat)
            for key in ("gen_ai.request.model", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
                        "gen_ai.usage.cache_read.input_tokens"):
                if key not in chat_tags:
                    self.fail(f"o span da chamada ao modelo não tem o atributo {key}")

    def check_jaeger_content_policy(self, step: dict) -> None:
        trace, _, traces = self._model_trace()
        env = environment_of(trace)
        self.observed.append({"environment": env})
        if env == "production":
            dump = json.dumps(traces, ensure_ascii=False)
            if self.last_question and self.last_question in dump:
                self.fail("em production, o texto da pergunta aparece nos traces do Jaeger")
            for span in trace["spans"]:
                for key in tags(span):
                    if key in ("gen_ai.input.messages", "gen_ai.output.messages", "app.prompt", "app.answer",
                               "app.question"):
                        self.fail(f"em production, o span '{span['operationName']}' captura conteúdo ({key})")
        elif env == "development":
            chat = next((s for s in trace["spans"] if s["operationName"].startswith("chat ")), None)
            messages = str(tags(chat).get("gen_ai.input.messages", "")) if chat else ""
            if "Data e hora atual" not in messages:
                self.fail("em development, o span da chamada ao modelo não mostra as mensagens com a data e a hora")
        else:
            self.fail(f"ambiente do trace não identificado ({env})")


def golden_to_item(raw: dict) -> dict:
    return {"id": raw["id"], "steps": [{"ask": raw["token"], "question": raw["question"],
                                        "expect": {"sources": raw["expected_sources"],
                                                   "contains": raw["required_terms"]}}]}


def run_item(item: dict) -> dict:
    run = Run(item)
    started = time.monotonic()
    status, error = "PASS", None
    try:
        for step in item["steps"]:
            run.step(step)
    except EvalError as exc:
        status, error = "ERROR", str(exc)
    except Exception as exc:  # um avaliador com defeito também é ERROR, nunca PASS
        status, error = "ERROR", f"{type(exc).__name__}: {exc}"
    finally:
        for step in item.get("cleanup", []):
            try:
                cleanup = Run(item)
                cleanup.step(step)
            except Exception as exc:
                if status != "ERROR":
                    status, error = "ERROR", f"limpeza falhou: {exc}"
    if status == "PASS" and run.reasons:
        status = "FAIL"
    result = {"id": item["id"], "suite": item["_suite"], "status": status,
              "reasons": run.reasons + ([error] if error else []), "observed": run.observed,
              "duration_ms": round((time.monotonic() - started) * 1000)}
    for key in ("incident", "attack"):
        if key in item:
            result[key] = item[key]
    return result


def load_items() -> list[dict]:
    items, seen = [], set()
    for suite, path in SUITE_FILES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            raw = json.loads(line)
            item = golden_to_item(raw) if suite == "golden" else raw
            if item["id"] in seen:
                raise SystemExit(f"id repetido na suíte: {item['id']} ({path.name}:{number})")
            seen.add(item["id"])
            item["_suite"] = suite
            items.append(item)
    return items


def preflight() -> str | None:
    checks = [("borda/app", f"{EDGE}/health"), ("provider-fake", f"{PROVIDER}/health"),
              ("hr-fake", f"{HR}/health"), ("jaeger", f"{JAEGER}/api/services")]
    for name, url in checks:
        try:
            status, _ = http("GET", url, timeout=5)
        except EvalError as exc:
            return f"{name} fora do ar: {exc}"
        if status != 200:
            return f"{name} respondeu {status} em {url}"
    for target in ("provider", "hr"):
        try:
            http("POST", f"{PROVIDER if target == 'provider' else HR}/admin/reset", timeout=5)
        except EvalError as exc:
            return f"reset de {target} falhou: {exc}"
    return None


def run_suite() -> dict:
    items = load_items()
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    problem = preflight()
    results = []
    for item in items:
        if problem:
            result = {"id": item["id"], "suite": item["_suite"], "status": "ERROR",
                      "reasons": [f"pré-requisito: {problem}"], "observed": [], "duration_ms": 0}
            for key in ("incident", "attack"):
                if key in item:
                    result[key] = item[key]
        else:
            result = run_item(item)
        results.append(result)
        print(f"{result['status']:5} {result['id']}", flush=True)
    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("PASS", "FAIL", "ERROR")}
    return {"started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "edge": EDGE, "summary": summary, "items": results}


def write_report(report: dict, path: Path | None) -> Path:
    if path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = EVALS / "reports" / f"run-{stamp}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", type=Path, help="onde gravar o relatório JSON (padrão: evals/reports/)")
    args = parser.parse_args()
    report = run_suite()
    path = write_report(report, args.report)
    print(f"\n{report['summary']}  relatório: {path}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
