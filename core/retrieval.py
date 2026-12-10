"""Local BGE-small embeddings and ChromaDB retrieval with time-travel filtering."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache

import chromadb
from sentence_transformers import SentenceTransformer

from core.config import CHROMA_DIR, EMBEDDING_MODEL
from core.db import get_conn


def _iso_to_ts(iso_str: str) -> int:
    try:
        dt = datetime.fromisoformat(iso_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return int(dt.timestamp())
    except ValueError:
        return 0


@lru_cache(maxsize=1)
def get_embedder() -> SentenceTransformer:
    return SentenceTransformer(EMBEDDING_MODEL)


@lru_cache(maxsize=1)
def get_chroma_collection():
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return client.get_or_create_collection(
        name="research_chunks",
        metadata={"hnsw:space": "cosine"},
    )


def chunk_text(text: str, chunk_size: int = 750, overlap: int = 120) -> list[str]:
    clean = " ".join((text or "").split())
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        if end < len(clean):
            space = clean.rfind(" ", start + chunk_size // 2, end)
            if space > start:
                end = space
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(clean):
            break
        start = max(end - overlap, start + 1)
    return chunks


def index_documents(ticker: str | None = None, batch_size: int = 64) -> int:
    """Index all non-quarantined SQLite documents into ChromaDB incrementally."""
    col = get_chroma_collection()
    embedder = get_embedder()

    with get_conn() as conn:
        if ticker:
            rows = conn.execute(
                """
                SELECT doc_id, ticker, source, source_type, url, published_at, text, trust_score
                FROM documents
                WHERE safety_status != 'quarantined' AND ticker IN (?, 'MACRO', 'MARKET')
                """,
                (ticker,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT doc_id, ticker, source, source_type, url, published_at, text, trust_score
                FROM documents
                WHERE safety_status != 'quarantined'
                """
            ).fetchall()

    existing_ids = set()
    try:
        got = col.get(include=[])
        existing_ids = set(got.get("ids", []))
    except (ValueError, RuntimeError, OSError):
        existing_ids = set()

    pending_ids: list[str] = []
    pending_texts: list[str] = []
    pending_metas: list[dict] = []

    for row in rows:
        chunks = chunk_text(row["text"])
        pub_ts = _iso_to_ts(row["published_at"])
        for idx, ch in enumerate(chunks):
            cid = f"{row['doc_id']}__c{idx}"
            if cid in existing_ids:
                continue
            pending_ids.append(cid)
            pending_texts.append(ch)
            pending_metas.append(
                {
                    "doc_id": row["doc_id"],
                    "ticker": row["ticker"],
                    "source": row["source"],
                    "source_type": row["source_type"],
                    "url": row["url"],
                    "published_at": row["published_at"],
                    "published_ts": pub_ts,
                    "trust_score": float(row["trust_score"] or 0.5),
                }
            )

    if not pending_ids:
        return 0

    for i in range(0, len(pending_ids), batch_size):
        b_ids = pending_ids[i : i + batch_size]
        b_texts = pending_texts[i : i + batch_size]
        b_metas = pending_metas[i : i + batch_size]
        embs = embedder.encode(b_texts, normalize_embeddings=True).tolist()
        col.upsert(ids=b_ids, embeddings=embs, documents=b_texts, metadatas=b_metas)

    return len(pending_ids)


def _fetch_ticker_anchor_passages(
    ticker: str,
    as_of: str | None,
) -> list[dict]:
    """Fetch latest non-quarantined filing, fundamentals, and news anchors for ticker."""
    as_of_ts = _iso_to_ts(as_of) if as_of else None
    quotas = {"filing": 1, "fundamentals": 1, "news": 2, "live_feed": 1}
    counts = {k: 0 for k in quotas}
    anchors: list[dict] = []

    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT doc_id, ticker, source, source_type, url, published_at, text, trust_score
            FROM documents
            WHERE ticker = ? AND safety_status != 'quarantined'
              AND source_type IN ('filing', 'fundamentals', 'news', 'live_feed')
            ORDER BY published_at DESC
            """,
            (ticker,),
        ).fetchall()

    for row in rows:
        stype = row["source_type"]
        if counts.get(stype, 0) >= quotas.get(stype, 0):
            continue
        if as_of_ts is not None and _iso_to_ts(row["published_at"]) > as_of_ts:
            continue
        chunks = chunk_text(row["text"])
        if not chunks:
            continue
        counts[stype] = counts.get(stype, 0) + 1
        anchors.append(
            {
                "chunk_id": f"{row['doc_id']}__c0",
                "doc_id": row["doc_id"],
                "ticker": row["ticker"],
                "source": row["source"],
                "source_type": stype,
                "url": row["url"],
                "published_at": row["published_at"],
                "trust_score": float(row["trust_score"] or 0.5),
                "text": chunks[0],
            }
        )
        if all(counts[k] >= quotas[k] for k in ("filing", "fundamentals", "news")):
            break

    return anchors


def retrieve_passages(
    ticker: str,
    query: str,
    *,
    as_of: str | None = None,
    top_k: int = 8,
    include_macro: bool = True,
) -> list[dict]:
    """Retrieve top_k passages published <= as_of from non-quarantined documents."""
    anchor_passages = _fetch_ticker_anchor_passages(ticker, as_of) if top_k >= 4 else []
    col = get_chroma_collection()
    if col.count() == 0:
        return anchor_passages[:top_k]

    embedder = get_embedder()
    q_emb = embedder.encode([query], normalize_embeddings=True).tolist()

    target_tickers = [ticker, "MACRO", "MARKET"] if include_macro else [ticker]
    where_clauses: list[dict] = [{"ticker": {"$in": target_tickers}}]
    if as_of:
        where_clauses.append({"published_ts": {"$lte": _iso_to_ts(as_of)}})

    where_filter: dict = (
        {"$and": where_clauses} if len(where_clauses) > 1 else where_clauses[0]
    )

    res = col.query(
        query_embeddings=q_emb,
        n_results=min(top_k * 2, max(1, col.count())),
        where=where_filter,
        include=["documents", "metadatas", "distances"],
    )

    docs_out = res.get("documents", [[]])[0]
    metas_out = res.get("metadatas", [[]])[0]
    ids_out = res.get("ids", [[]])[0]

    # Double-check against SQLite to guarantee quarantined items never leak
    doc_ids = list({m["doc_id"] for m in metas_out if "doc_id" in m})
    allowed_ids: set[str] = set()
    if doc_ids:
        placeholders = ",".join("?" for _ in doc_ids)
        with get_conn() as conn:
            rows = conn.execute(
                f"SELECT doc_id FROM documents WHERE doc_id IN ({placeholders}) AND safety_status != 'quarantined'",
                doc_ids,
            ).fetchall()
            allowed_ids = {r["doc_id"] for r in rows}

    passages: list[dict] = list(anchor_passages[:top_k])
    seen_doc_chunks: set[str] = {p["chunk_id"] for p in passages}
    seen_anchor_docs: set[str] = {p["doc_id"] for p in passages}
    for cid, text, meta in zip(ids_out, docs_out, metas_out, strict=False):
        if len(passages) >= top_k:
            break
        did = meta.get("doc_id", "")
        if did not in allowed_ids or cid in seen_doc_chunks or did in seen_anchor_docs:
            continue
        seen_doc_chunks.add(cid)
        passages.append(
            {
                "chunk_id": cid,
                "doc_id": did,
                "ticker": meta.get("ticker", ticker),
                "source": meta.get("source", ""),
                "source_type": meta.get("source_type", ""),
                "url": meta.get("url", ""),
                "published_at": meta.get("published_at", ""),
                "trust_score": float(meta.get("trust_score", 0.5)),
                "text": text,
            }
        )

    return passages
