"""Sentence-transformer text embedding for the ensemble VLM pipeline.

Embeds VLM text descriptions into 768-dim vectors using all-mpnet-base-v2,
then computes cosine similarity curves between consecutive frame embeddings.

Model choice: all-mpnet-base-v2 (768-dim, ~420MB) was selected over the lighter
all-MiniLM-L6-v2 (384-dim, ~80MB) because boundary detection accuracy benefits
from higher-dimensional embeddings — the cosine similarity curves are smoother
and PELT changepoint detection produces fewer false positives. The model loads
once as a lazy singleton, so the startup cost is amortized across all pipeline runs.
The model name is configurable via PipelineConfig.embedding_model.
"""

from __future__ import annotations

import numpy as np
from sentence_transformers import SentenceTransformer

# Module-level lazy singleton -- heavy model, load once
_model: SentenceTransformer | None = None
_model_name: str | None = None

# Default model (matches PipelineConfig.embedding_model default)
DEFAULT_EMBEDDING_MODEL = "all-mpnet-base-v2"


def get_embedding_model(model_name: str | None = None) -> SentenceTransformer:
    """Return the shared SentenceTransformer instance (lazy-loaded).

    If *model_name* differs from the currently loaded model, the old
    model is replaced (rare — only happens if config changes between runs).
    """
    global _model, _model_name
    name = model_name or DEFAULT_EMBEDDING_MODEL
    if _model is None or _model_name != name:
        _model = SentenceTransformer(name)
        _model_name = name
    return _model


def embed_descriptions(descriptions: list[str]) -> np.ndarray:
    """Embed text descriptions into L2-normalised 768-dim vectors.

    Parameters
    ----------
    descriptions:
        List of N free-text descriptions from VLM annotations.

    Returns
    -------
    np.ndarray
        Shape ``(N, 768)`` with L2-normalised embeddings.
        Empty list returns shape ``(0, 768)``.
    """
    if not descriptions:
        return np.empty((0, 768), dtype=np.float32)

    model = get_embedding_model()
    embeddings = model.encode(descriptions, normalize_embeddings=True)
    return np.asarray(embeddings, dtype=np.float32)


def semantic_consensus(
    phrases: list[str],
    threshold: float = 0.6,
) -> tuple[str, float, bool]:
    """Find the most semantically central phrase via embedding similarity.

    Parameters
    ----------
    phrases:
        Free-text action phrases from different VLMs (one per VLM).
    threshold:
        Minimum mean similarity for the winner to be considered
        consensus (below this → disagreement).

    Returns
    -------
    tuple[str, float, bool]
        ``(winning_phrase, mean_similarity, is_disagreement)``
    """
    if not phrases:
        return "", 0.0, True
    if len(phrases) == 1:
        return phrases[0], 1.0, False

    embeddings = embed_descriptions(phrases)  # (N, 768) L2-normalised
    # Pairwise cosine similarity (dot product of normalised vectors)
    sim_matrix = embeddings @ embeddings.T  # (N, N)

    n = len(phrases)
    # Per-phrase mean similarity to all *other* phrases
    mean_sims = np.array([
        np.mean([sim_matrix[i, j] for j in range(n) if j != i])
        for i in range(n)
    ])

    winner_idx = int(np.argmax(mean_sims))
    winner_sim = float(mean_sims[winner_idx])
    is_disagreement = winner_sim < threshold

    return phrases[winner_idx], winner_sim, is_disagreement


def map_to_vocabulary(
    phrase: str,
    vocab_labels: list[str],
    threshold: float = 0.75,
) -> str | None:
    """Map a free-text phrase to the closest vocabulary label if similar enough.

    Parameters
    ----------
    phrase:
        Free-text action phrase to match.
    vocab_labels:
        List of valid vocabulary label names.
    threshold:
        Minimum cosine similarity to accept a mapping.

    Returns
    -------
    str | None
        Matched vocabulary label name, or ``None`` if no match above threshold.
    """
    if not phrase or not vocab_labels:
        return None

    all_texts = [phrase] + vocab_labels
    embeddings = embed_descriptions(all_texts)  # (1 + V, 768)

    phrase_emb = embeddings[0:1]  # (1, 768)
    label_embs = embeddings[1:]  # (V, 768)

    similarities = (phrase_emb @ label_embs.T).flatten()  # (V,)
    best_idx = int(np.argmax(similarities))
    best_sim = float(similarities[best_idx])

    if best_sim >= threshold:
        return vocab_labels[best_idx]
    return None


def embed_against_vocabulary(
    descriptions: list[str],
    vocab_labels: list[str],
    *,
    softmax_temperature: float = 0.1,
) -> np.ndarray:
    """Compute vocab-anchored distributions for frame descriptions.

    For each frame description, computes cosine similarity against every
    vocabulary label, then applies softmax to produce a probability
    distribution.  The resulting signal is stable within an action phase
    (same dominant label) and shifts sharply at real phase transitions.

    Parameters
    ----------
    descriptions:
        N free-text frame descriptions from a VLM adapter.
    vocab_labels:
        V vocabulary label strings (e.g. "approach cup", "grasp cup").
    softmax_temperature:
        Lower values produce sharper distributions.  Default 0.1.

    Returns
    -------
    np.ndarray
        Shape ``(N, V)`` softmax-normalised similarity distributions.
        Empty ``(N, 0)`` if *vocab_labels* is empty.
    """
    if not descriptions or not vocab_labels:
        return np.empty((len(descriptions), max(len(vocab_labels), 0)), dtype=np.float32)

    # Embed all texts in one batch for efficiency
    all_texts = descriptions + vocab_labels
    all_embeddings = embed_descriptions(all_texts)

    frame_embs = all_embeddings[: len(descriptions)]  # (N, 768)
    vocab_embs = all_embeddings[len(descriptions) :]  # (V, 768)

    # Cosine similarities (already L2-normalised)
    similarities = frame_embs @ vocab_embs.T  # (N, V)

    # Softmax with temperature scaling
    scaled = similarities / softmax_temperature
    exp_scaled = np.exp(scaled - np.max(scaled, axis=1, keepdims=True))
    distributions = exp_scaled / np.sum(exp_scaled, axis=1, keepdims=True)

    return distributions.astype(np.float32)


def compute_similarity_curve(embeddings: np.ndarray) -> np.ndarray:
    """Compute cosine similarity between consecutive frame embeddings.

    Since embeddings are already L2-normalised, cosine similarity equals
    the dot product of adjacent rows.

    Parameters
    ----------
    embeddings:
        Shape ``(N, D)`` L2-normalised embeddings.

    Returns
    -------
    np.ndarray
        Shape ``(N-1,)`` cosine similarities.
        If fewer than 2 embeddings, returns empty array.
    """
    if len(embeddings) < 2:
        return np.array([], dtype=np.float32)

    similarities = np.sum(embeddings[:-1] * embeddings[1:], axis=1)
    return similarities.astype(np.float32)
