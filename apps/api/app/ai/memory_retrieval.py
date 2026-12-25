"""Bounded hybrid memory retrieval with lexical-only fallback."""

import hashlib
import math
from uuid import uuid4
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import MemoryEmbeddingRecord, MemoryRecord


def _terms(value: str) -> set[str]:
    import re
    lowered = value.casefold()
    terms = set(re.findall(r"[a-z0-9_]{2,}", lowered))
    for phrase in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(phrase) == 1:
            terms.add(phrase)
        else:
            terms.update(phrase[index:index + 2] for index in range(len(phrase) - 1))
    return terms


def _lexical_score(memory: MemoryRecord, objective_terms: set[str]) -> float:
    overlap = len(_terms(memory.content) & objective_terms) / len(objective_terms) if objective_terms else 0.0
    return round(0.55 * float(memory.importance) + 0.20 * float(memory.confidence) + 0.25 * overlap, 6)


def _cosine(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or not left:
        return 0.0
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return None
    return sum(a * b for a, b in zip(left, right)) / (left_norm * right_norm)


def retrieve_hybrid_memories(
    db: Session,
    *,
    entity_id: str,
    objective: str,
    limit: int = 8,
    pool_limit: int = 500,
    query_embedding: list[float] | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> dict:
    if not objective.strip() or len(objective) > 2000:
        raise ValueError("Objective must contain 1 to 2000 characters")
    if not 1 <= limit <= 12 or not 1 <= pool_limit <= 1000:
        raise ValueError("Retrieval limits are outside the supported range")
    if query_embedding is not None:
        if not provider or not model or not 1 <= len(query_embedding) <= 4096:
            raise ValueError("A query vector requires provider, model, and valid dimensions")
        try:
            query_embedding = [float(value) for value in query_embedding]
        except (TypeError, ValueError) as exc:
            raise ValueError("Query embedding must contain numeric values") from exc
        if any(not math.isfinite(value) for value in query_embedding):
            raise ValueError("Query embedding contains non-finite values")
        if math.sqrt(sum(value * value for value in query_embedding)) == 0:
            raise ValueError("Query embedding must not be a zero vector")

    now = datetime.now(timezone.utc)
    memories = db.scalars(select(MemoryRecord).where(
        MemoryRecord.entity_id == entity_id,
        MemoryRecord.is_archived.is_(False),
        (MemoryRecord.expires_at.is_(None)) | (MemoryRecord.expires_at > now),
    ).order_by(MemoryRecord.created_at.desc()).limit(pool_limit)).all()
    objective_terms = _terms(objective)
    vectors = {}
    semantic_available = query_embedding is not None
    if semantic_available and memories:
        rows = db.scalars(select(MemoryEmbeddingRecord).where(
            MemoryEmbeddingRecord.entity_id == entity_id,
            MemoryEmbeddingRecord.provider == provider,
            MemoryEmbeddingRecord.model == model,
            MemoryEmbeddingRecord.memory_id.in_([item.memory_id for item in memories]),
        )).all()
        vectors = {row.memory_id: row for row in rows}

    ranked = []
    for memory in memories:
        lexical = _lexical_score(memory, objective_terms)
        semantic = None
        if semantic_available and memory.memory_id in vectors:
            row = vectors[memory.memory_id]
            if (
                row.dimensions == len(query_embedding)
                and isinstance(row.vector, list)
                and len(row.vector) == row.dimensions
                and row.content_sha256 == memory_content_fingerprint(memory.content)
            ):
                try:
                    stored_vector = [float(value) for value in row.vector]
                except (TypeError, ValueError):
                    stored_vector = []
                if len(stored_vector) == row.dimensions and all(math.isfinite(value) for value in stored_vector):
                    cosine = _cosine(query_embedding, stored_vector)
                    if cosine is not None:
                        semantic = max(0.0, min(1.0, (cosine + 1.0) / 2.0))
        if semantic is None:
            score = lexical
        else:
            score = 0.40 * lexical + 0.60 * semantic
        ranked.append({
            "memory_id": memory.memory_id,
            "memory_type": memory.memory_type,
            "memory_tier": memory.memory_tier,
            "content": memory.content,
            "source": memory.source,
            "occurred_at": memory.occurred_at.isoformat() if memory.occurred_at else None,
            "context": memory.context,
            "importance": float(memory.importance),
            "confidence": float(memory.confidence),
            "lexical_score": lexical,
            "semantic_score": semantic,
            "relevance_score": round(score, 6),
            "retrieval_mode": "hybrid" if semantic is not None else "lexical_fallback",
        })
    ranked.sort(key=lambda item: (-item["relevance_score"], item["memory_id"]))
    return {
        "memories": ranked[:limit],
        "retrieval": {
            "mode": "hybrid" if any(item["semantic_score"] is not None for item in ranked) else "lexical",
            "candidate_pool": len(memories),
            "embedded_candidates": len(vectors),
            "provider": provider if vectors else None,
            "model": model if vectors else None,
            "semantic_scores_used": sum(item["semantic_score"] is not None for item in ranked),
        },
    }


def memory_content_fingerprint(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()



async def index_memory_embedding(db: Session, *, memory_id: str, provider) -> MemoryEmbeddingRecord:
    """Index one eligible memory only when an explicit embedding provider is supplied."""
    memory = db.get(MemoryRecord, memory_id)
    if memory is None:
        raise ValueError("Memory not found")
    if memory.is_archived:
        raise ValueError("Archived memory cannot be embedded")
    now = datetime.now(timezone.utc)
    if memory.expires_at is not None and memory.expires_at <= now:
        raise ValueError("Expired memory cannot be embedded")
    provider_name = getattr(provider, "name", None)
    model_name = getattr(provider, "model", None)
    if not isinstance(provider_name, str) or not provider_name or not isinstance(model_name, str) or not model_name:
        raise ValueError("Embedding provider identity is invalid")

    content_hash = memory_content_fingerprint(memory.content)
    existing = db.scalar(select(MemoryEmbeddingRecord).where(
        MemoryEmbeddingRecord.memory_id == memory_id,
        MemoryEmbeddingRecord.provider == provider_name,
        MemoryEmbeddingRecord.model == model_name,
    ))
    if existing is not None and existing.content_sha256 == content_hash:
        return existing

    vector = await provider.embed(memory.content)
    if not isinstance(vector, list) or not 1 <= len(vector) <= 4096:
        raise ValueError("Embedding provider returned an invalid vector")
    try:
        vector = [float(value) for value in vector]
    except (TypeError, ValueError) as exc:
        raise ValueError("Embedding provider returned non-numeric values") from exc
    if any(not math.isfinite(value) for value in vector):
        raise ValueError("Embedding provider returned non-finite values")
    if math.sqrt(sum(value * value for value in vector)) == 0:
        raise ValueError("Embedding provider returned a zero vector")

    if existing is None:
        existing = MemoryEmbeddingRecord(
            embedding_id=str(uuid4()),
            memory_id=memory.memory_id,
            entity_id=memory.entity_id,
            provider=provider_name,
            model=model_name,
            dimensions=len(vector),
            content_sha256=content_hash,
            vector=vector,
            created_at=now,
        )
        db.add(existing)
    else:
        existing.dimensions = len(vector)
        existing.content_sha256 = content_hash
        existing.vector = vector
        existing.created_at = now
    db.commit()
    db.refresh(existing)
    return existing
