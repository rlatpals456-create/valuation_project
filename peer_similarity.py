import numpy as np

_MODEL_NAME = "all-MiniLM-L6-v2"
_model = None


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(_MODEL_NAME)
    return _model


def embed_texts(texts: list[str]) -> np.ndarray:
    """Returns an (N, D) array of normalized embedding vectors for `texts`,
    using the local sentence-transformers model. Because the vectors are
    normalized, cosine similarity between any two rows reduces to their dot
    product.
    """
    return _get_model().encode(texts, normalize_embeddings=True)


def rank_by_similarity(target_summary: str, candidates: list[dict], count: int) -> list[dict]:
    """Ranks `candidates` (each a dict with a "summary" key) by cosine
    similarity of their "summary" text to `target_summary`, descending, and
    returns the top `count` candidate dicts unchanged (in ranked order).
    Candidates with an empty/missing summary are excluded before ranking.
    """
    usable = [c for c in candidates if c.get("summary")]
    if not usable:
        return []

    texts = [target_summary] + [c["summary"] for c in usable]
    vectors = embed_texts(texts)
    target_vector = vectors[0]
    candidate_vectors = vectors[1:]

    similarities = candidate_vectors @ target_vector
    ranked_indices = np.argsort(-similarities)
    ranked = [usable[i] for i in ranked_indices]
    return ranked[:count]
