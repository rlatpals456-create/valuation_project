"""Ranks peers on how they earn, rather than on what they say they do.

Text similarity groups companies by business description, which is the wrong
axis for a multiple. Verifying 000660 produced a peer set that was correct as
prose — TSMC, Micron, Kioxia, UMC, HANMI, BESI — and still spanned 17x to 133x,
because a foundry, a memory maker and a bonding-equipment supplier convert
EBITDA into value on entirely different terms. EV/EBITDA is a compressed DCF,
so a few points of growth or reinvestment separate multiples by several times
over.

The features are deliberately all ratios. Peers report in six currencies and
this codebase holds no FX rates, so anything denominated — market cap, EV,
absolute EBITDA — would need conversion before it could be compared. Ratios
need none.
"""

import statistics

_FEATURES = ("ebitda_growth", "da_intensity", "net_debt_to_ebitda")


def financial_profile(peer) -> dict | None:
    """Returns the peer's dimensionless financial profile, or None when any
    component is missing.

    Every figure is the trailing single year, deliberately: `peer.ebitda` is a
    three-year mean once normalization is on, and mixing the two bases turns
    growth into the change from one year to an average of three.

    - ebitda_growth: where the company sits in its cycle and what growth is
      priced into it.
    - da_intensity: D&A over EBITDA — the sharpest available split between a
      company that owns fabs and one that does not, since EBITDA itself is
      blind to the capital that produced it.
    - net_debt_to_ebitda: leverage, which moves EV independently of earnings.
    """
    trailing = peer.ebitda_current
    if trailing is None or not trailing or peer.ebitda_prior is None:
        return None
    if peer.da is None or not peer.ebitda_prior:
        return None
    return {
        "ebitda_growth": (trailing - peer.ebitda_prior) / abs(peer.ebitda_prior),
        "da_intensity": peer.da / trailing,
        "net_debt_to_ebitda": (peer.total_debt - peer.cash) / trailing,
    }


def _standardized_distance(target: dict, profiles: list[dict], profile: dict) -> float:
    """Euclidean distance from `profile` to `target`, with each feature scaled
    by its spread across `profiles` so that leverage measured in turns and
    growth measured in percent carry comparable weight."""
    total = 0.0
    for feature in _FEATURES:
        values = [p[feature] for p in profiles]
        spread = statistics.pstdev(values) if len(values) > 1 else 0.0
        difference = profile[feature] - target[feature]
        total += (difference / spread) ** 2 if spread else 0.0
    return total ** 0.5


def rank_by_financial_similarity(target, peers: list, count: int) -> list:
    """Orders `peers` by how closely their financial profile matches
    `target`'s and returns the closest `count`.

    Peers that can't be profiled keep their incoming order behind those that
    can: a missing prior year makes a peer unrankable, not unusable. If the
    target itself can't be profiled there is no distance to rank on, so the
    incoming text-similarity order stands.
    """
    target_profile = financial_profile(target)
    if target_profile is None:
        return peers[:count]

    profiled = [(p, profile) for p in peers if (profile := financial_profile(p))]
    unprofiled = [p for p in peers if financial_profile(p) is None]

    profiles = [profile for _, profile in profiled]
    ranked = sorted(
        profiled,
        key=lambda pair: _standardized_distance(target_profile, profiles, pair[1]),
    )
    return ([peer for peer, _ in ranked] + unprofiled)[:count]
