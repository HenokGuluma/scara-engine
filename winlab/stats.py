"""Small, dependency-free statistics used to separate patterns from luck."""
import math


def fisher_greater(k, n_draws, K, N):
    """One-sided hypergeometric p-value: P(X ≥ k).

    N items in total, K of them 'winners'; an actor appears in n_draws items,
    k of which are winners. Small p = appears in winners far more than chance.
    """
    if N <= 0 or n_draws <= 0:
        return 1.0
    denom = math.comb(N, n_draws)
    top = min(n_draws, K)
    return min(1.0, sum(math.comb(K, x) * math.comb(N - K, n_draws - x) for x in range(k, top + 1)) / denom)


def poisson_binomial_z(wins, probs):
    """How surprising is this many wins, given the odds paid at entry?

    probs are entry prices (market-implied win probabilities). z ≥ 3 means the
    wallet wins far more often than the prices implied — edge, not luck.
    """
    mu = sum(probs)
    var = sum(p * (1 - p) for p in probs)
    return (wins - mu) / math.sqrt(var) if var > 0 else 0.0


def normal_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2))


def two_prop_z(x1, n1, x2, n2):
    """Is rate x1/n1 higher than x2/n2? Returns (lift, p one-sided)."""
    if min(n1, n2) == 0:
        return 1.0, 1.0
    p1, p2 = x1 / n1, x2 / n2
    p = (x1 + x2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2)) if 0 < p < 1 else 0
    lift = (p1 / p2) if p2 > 0 else (float("inf") if p1 > 0 else 1.0)
    if se == 0:
        return lift, 1.0
    return lift, normal_sf((p1 - p2) / se)


def bh_adjust(pvals):
    """Benjamini–Hochberg: controls false discoveries when testing many features."""
    n = len(pvals)
    order = sorted(range(n), key=lambda i: pvals[i])
    adj = [1.0] * n
    prev = 1.0
    for rank, i in reversed(list(enumerate(order, 1))):
        prev = min(prev, pvals[i] * n / rank)
        adj[i] = prev
    return adj


def poisson_rate_ratio_p(recent, base, t_recent, t_base):
    """Is a count rising? Conditional binomial test for rate ratio > 1."""
    n = recent + base
    if n == 0:
        return 1.0, 1.0
    p0 = t_recent / (t_recent + t_base)
    ratio = (recent / t_recent) / (base / t_base) if base else float("inf")
    pv = sum(math.comb(n, x) * p0 ** x * (1 - p0) ** (n - x) for x in range(recent, n + 1))
    return ratio, min(1.0, pv)


def bucket(v, edges, labels):
    for e, lab in zip(edges, labels):
        if v < e:
            return lab
    return labels[-1]
