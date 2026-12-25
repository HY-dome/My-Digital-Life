import app.main  # noqa: F401
import pytest
import httpx

from app.ai.embeddings import EmbeddingProviderError, MockEmbeddingProvider, OpenAICompatibleEmbeddingProvider
from app.ai.memory_retrieval import retrieve_hybrid_memories, memory_content_fingerprint


def test_openai_compatible_embedding_adapter_parses_vector():
    def handler(request):
        assert request.url.path == "/v1/embeddings"
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2, 0.3]}]})
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="test-key",
        model="test-embedding",
        transport=httpx.MockTransport(handler),
    )
    import asyncio
    assert asyncio.run(provider.embed("test text")) == [0.1, 0.2, 0.3]


def test_embedding_adapter_rejects_non_finite_vector():
    def handler(request):
        return httpx.Response(200, json={"data": [{"embedding": [0.1, float("nan")]}]})
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="https://embedding.example/v1",
        api_key="test-key",
        model="test-embedding",
        transport=httpx.MockTransport(handler),
    )
    import asyncio
    with pytest.raises(EmbeddingProviderError):
        asyncio.run(provider.embed("test text"))


def test_mock_embedding_provider_is_explicit_and_deterministic():
    import asyncio
    provider = MockEmbeddingProvider({"hello": [1.0, 0.0]})
    assert asyncio.run(provider.embed("hello")) == [1.0, 0.0]


def test_hybrid_retrieval_uses_vectors_and_keeps_lexical_fallback():
    from uuid import uuid4
    from app.database import SessionLocal
    from app.models import LifeRecord, MemoryRecord, MemoryEmbeddingRecord

    with SessionLocal() as db:
        entity_id = str(uuid4())
        life = LifeRecord(entity_id=entity_id)
        db.add(life)
        db.flush()
        first_id, second_id = str(uuid4()), str(uuid4())
        db.add_all([
            MemoryRecord(memory_id=first_id, entity_id=entity_id, memory_type="episodic", memory_tier="long_term", content="A quiet blue room.", importance=0.5, confidence=0.8, source="test", context={}),
            MemoryRecord(memory_id=second_id, entity_id=entity_id, memory_type="episodic", memory_tier="long_term", content="A noisy red street.", importance=0.5, confidence=0.8, source="test", context={}),
        ])
        db.flush()
        db.add(MemoryEmbeddingRecord(embedding_id=str(uuid4()), memory_id=first_id, entity_id=entity_id, provider="test", model="v1", dimensions=2, content_sha256=memory_content_fingerprint("A quiet blue room."), vector=[1.0, 0.0]))
        db.add(MemoryEmbeddingRecord(embedding_id=str(uuid4()), memory_id=second_id, entity_id=entity_id, provider="test", model="v1", dimensions=2, content_sha256=memory_content_fingerprint("A noisy red street."), vector=[0.0, 1.0]))
        db.commit()

        result = retrieve_hybrid_memories(db, entity_id=entity_id, objective="unrelated topic", query_embedding=[1.0, 0.0], provider="test", model="v1")
        assert result["retrieval"]["mode"] == "hybrid"
        assert result["memories"][0]["memory_id"] == first_id
        assert result["memories"][0]["retrieval_mode"] == "hybrid"

        lexical = retrieve_hybrid_memories(db, entity_id=entity_id, objective="blue room")
        assert lexical["retrieval"]["mode"] == "lexical"
        assert all(item["retrieval_mode"] == "lexical_fallback" for item in lexical["memories"])


def test_hybrid_retrieval_rejects_invalid_query_vector():
    from app.database import SessionLocal
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            retrieve_hybrid_memories(db, entity_id="not-used", objective="search", query_embedding=[float("inf")], provider="p", model="m")



def test_explicit_indexer_persists_and_refreshes_embedding_only_for_eligible_memory():
    import asyncio
    from uuid import uuid4
    from app.database import SessionLocal
    from app.models import LifeRecord, MemoryRecord, MemoryEmbeddingRecord

    class Provider:
        name = "unit-test"
        model = "embedding-v1"
        def __init__(self):
            self.calls = 0
        async def embed(self, text):
            self.calls += 1
            return [1.0, 0.0]

    from app.ai.memory_retrieval import index_memory_embedding
    with SessionLocal() as db:
        entity_id = str(uuid4())
        memory_id = str(uuid4())
        db.add(LifeRecord(entity_id=entity_id))
        db.flush()
        db.add(MemoryRecord(
            memory_id=memory_id, entity_id=entity_id, memory_type="episodic",
            memory_tier="long_term", content="A stable memory.", importance=0.5,
            confidence=0.8, source="test", context={}, is_archived=False,
        ))
        db.commit()
        provider = Provider()
        first = asyncio.run(index_memory_embedding(db, memory_id=memory_id, provider=provider))
        second = asyncio.run(index_memory_embedding(db, memory_id=memory_id, provider=provider))
        assert first.embedding_id == second.embedding_id
        assert provider.calls == 1
        memory = db.get(MemoryRecord, memory_id)
        memory.content = "A revised stable memory."
        db.commit()
        refreshed = asyncio.run(index_memory_embedding(db, memory_id=memory_id, provider=provider))
        assert refreshed.embedding_id == first.embedding_id
        assert refreshed.content_sha256 == memory_content_fingerprint(memory.content)
        assert provider.calls == 2
        assert db.query(MemoryEmbeddingRecord).filter_by(memory_id=memory_id).count() == 1


def test_indexer_refuses_archived_memories():
    import asyncio
    from uuid import uuid4
    from app.database import SessionLocal
    from app.models import LifeRecord, MemoryRecord
    from app.ai.memory_retrieval import index_memory_embedding

    class Provider:
        name = "test"
        model = "v1"
        async def embed(self, text):
            return [1.0, 0.0]

    with SessionLocal() as db:
        entity_id, memory_id = str(uuid4()), str(uuid4())
        db.add(LifeRecord(entity_id=entity_id))
        db.flush()
        db.add(MemoryRecord(
            memory_id=memory_id, entity_id=entity_id, memory_type="episodic",
            memory_tier="short_term", content="Archived.", importance=0.5,
            confidence=0.8, source="test", context={}, is_archived=True,
        ))
        db.commit()
        with pytest.raises(ValueError, match="Archived"):
            asyncio.run(index_memory_embedding(db, memory_id=memory_id, provider=Provider()))



def test_stale_embedding_is_ignored_and_lexical_fallback_is_used():
    from uuid import uuid4
    from app.database import SessionLocal
    from app.models import LifeRecord, MemoryRecord, MemoryEmbeddingRecord
    from app.ai.memory_retrieval import memory_content_fingerprint

    with SessionLocal() as db:
        entity_id, memory_id = str(uuid4()), str(uuid4())
        db.add(LifeRecord(entity_id=entity_id))
        db.flush()
        memory = MemoryRecord(
            memory_id=memory_id, entity_id=entity_id, memory_type="episodic",
            memory_tier="long_term", content="Updated content.", importance=0.5,
            confidence=0.8, source="test", context={},
        )
        db.add(memory)
        db.flush()
        db.add(MemoryEmbeddingRecord(
            embedding_id=str(uuid4()), memory_id=memory_id, entity_id=entity_id,
            provider="test", model="v1", dimensions=2,
            content_sha256=memory_content_fingerprint("Old content."), vector=[1.0, 0.0],
        ))
        db.commit()
        result = retrieve_hybrid_memories(
            db, entity_id=entity_id, objective="updated content",
            query_embedding=[1.0, 0.0], provider="test", model="v1",
        )
        assert result["retrieval"]["mode"] == "lexical"
        assert result["memories"][0]["semantic_score"] is None
