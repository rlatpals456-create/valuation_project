from unittest.mock import patch

import numpy as np

from peer_similarity import rank_by_similarity


def _candidate(ticker, summary="some business"):
    return {"ticker": ticker, "market_cap": 100.0, "country": "US", "summary": summary}


@patch("peer_similarity.embed_texts")
def test_rank_by_similarity_orders_by_descending_similarity(mock_embed):
    mock_embed.return_value = np.array([
        [1.0, 0.0],   # target
        [0.0, 1.0],   # candidate A: orthogonal, similarity 0
        [0.9, 0.1],   # candidate B: close, similarity ~0.9
        [1.0, 0.0],   # candidate C: identical, similarity 1.0
    ])
    candidates = [_candidate("A"), _candidate("B"), _candidate("C")]

    result = rank_by_similarity("target business", candidates, count=3)

    assert [c["ticker"] for c in result] == ["C", "B", "A"]


@patch("peer_similarity.embed_texts")
def test_rank_by_similarity_limits_to_count(mock_embed):
    mock_embed.return_value = np.array([
        [1.0, 0.0],
        [1.0, 0.0],
        [0.9, 0.1],
        [0.0, 1.0],
    ])
    candidates = [_candidate("A"), _candidate("B"), _candidate("C")]

    result = rank_by_similarity("target business", candidates, count=2)

    assert [c["ticker"] for c in result] == ["A", "B"]


@patch("peer_similarity.embed_texts")
def test_rank_by_similarity_excludes_candidates_with_empty_summary(mock_embed):
    mock_embed.return_value = np.array([
        [1.0, 0.0],   # target
        [1.0, 0.0],   # candidate A: has summary, kept
    ])
    candidates = [_candidate("A"), _candidate("B", summary="")]

    result = rank_by_similarity("target business", candidates, count=5)

    assert [c["ticker"] for c in result] == ["A"]
    mock_embed.assert_called_once_with(["target business", "some business"])


def test_rank_by_similarity_returns_empty_when_no_usable_candidates():
    result = rank_by_similarity("target business", [_candidate("A", summary="")], count=5)

    assert result == []
