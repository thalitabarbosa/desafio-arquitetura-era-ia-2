"""Cache de respostas: exato (chave pela empresa e pela pergunta) e semântico (pgvector, filtrado pela empresa).

Política (ADR 0001): só respostas sobre as políticas da empresa entram no cache, e a chave contém tudo de que
elas dependem: a empresa e a pergunta. Respostas sobre a situação do próprio colaborador não são cacheadas.
Invalidação (ADR 0002): quando a base de uma empresa muda, todas as respostas da empresa saem do cache.
"""

import hashlib
import re

from psycopg.types.json import Jsonb

from . import config, db
from .telemetry import tracer


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def exact_key(tenant_id: str, question: str) -> str:
    return hashlib.sha256(f"{tenant_id}\n{normalize(question)}".encode()).hexdigest()


def get_exact(tenant_id: str, question: str) -> dict | None:
    with tracer.start_as_current_span("cache.exact.lookup") as span, db.connect() as conn:
        row = conn.execute("SELECT response FROM answer_cache WHERE cache_key = %s AND tenant_id = %s",
                           (exact_key(tenant_id, question), tenant_id)).fetchone()
        span.set_attribute("app.cache.hit", row is not None)
    return row[0] if row else None


def get_semantic(tenant_id: str, embedding: list[float]) -> tuple[dict, float] | None:
    vector = db.vector_literal(embedding)
    with tracer.start_as_current_span("cache.semantic.lookup") as span, db.connect() as conn:
        row = conn.execute(
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "WHERE tenant_id = %s ORDER BY embedding <=> %s::vector LIMIT 1",
            (vector, tenant_id, vector),
        ).fetchone()
        hit = bool(row and row[1] >= config.SEMANTIC_CACHE_THRESHOLD)
        span.set_attribute("app.cache.hit", hit)
        if row:
            span.set_attribute("app.cache.similarity", float(row[1]))
    return (row[0], float(row[1])) if hit else None


def put(tenant_id: str, question: str, embedding: list[float], response: dict) -> None:
    with tracer.start_as_current_span("cache.write"), db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (cache_key, tenant_id, question, response) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = NOW()",
            (exact_key(tenant_id, question), tenant_id, question, Jsonb(response)),
        )
        conn.execute("INSERT INTO semantic_cache (tenant_id, question, embedding, response) "
                     "VALUES (%s, %s, %s::vector, %s)",
                     (tenant_id, question, db.vector_literal(embedding), Jsonb(response)))


def invalidate_tenant(tenant_id: str) -> int:
    """Remove todas as respostas cacheadas da empresa. Devolve quantas linhas saíram."""
    with tracer.start_as_current_span("cache.invalidate") as span, db.connect() as conn:
        removed = conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s", (tenant_id,)).rowcount
        removed += conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s", (tenant_id,)).rowcount
        span.set_attribute("app.cache.invalidated", removed)
    return removed
