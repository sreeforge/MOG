"""Two reproducible classifiers trained only on invented load shapes."""
from collections import Counter
from fractions import Fraction
from itertools import product

from lfe.catalog import encode, require, sha
from .context import BLOCK_KWH, ORIGINAL, QUARTERS, SITES

MODEL = "mog.shift-neighbor/v1"
MAX_DISTANCE = 60
MAX_DEPTH = 3
MIN_LEAF = 4
CLASSIFIERS = ("neighbor", "tree")


def features(readings):
    return tuple(value - readings[ORIGINAL - 1] for i, value in enumerate(readings, 1)
                 if i != ORIGINAL)


def train():
    """Learn the least peak, then least movement, on a coarse synthetic lattice.

    The labels deliberately ignore consent, feeder limits and simultaneous
    measurement error. This baseline may make inadmissible suggestions.
    """
    rows = []
    for a, b, d in product((-60, -40, -20, 0), repeat=3):
        load = (a, b, 0, d)
        candidates = []
        for first, second in product(QUARTERS, repeat=2):
            moves = int(first != ORIGINAL) + int(second != ORIGINAL)
            predicted = max(value + BLOCK_KWH * ((first == i) + (second == i)
                                                  - 2 * (i == ORIGINAL))
                            for i, value in enumerate(load, 1))
            candidates.append((predicted, moves, first, second))
        rows.append(((a, b, d), min(candidates)[2:]))
    return tuple(rows)


TRAINING = train()
MANIFEST = dict(model=MODEL, algorithm="one-nearest-neighbor", input="differences-from-q3-kwh",
                distance="manhattan", max_distance_kwh=MAX_DISTANCE, tie_break="ascending-features",
                training="generated-peak-labels", samples=len(TRAINING),
                table_sha256=sha(encode(TRAINING)), field_data=False)


def impurity(labels):
    """Number of samples times Gini impurity, with exact rational arithmetic."""
    counts = Counter(labels)
    n = sum(counts.values())
    return n - Fraction(sum(k * k for k in counts.values()), n)


def fit_tree(rows, depth=0):
    """Greedy binary splits with a fixed depth, minimum leaf size and total tie order."""
    labels = [pair for _, pair in rows]
    parent = impurity(labels)
    splits = []
    if depth < MAX_DEPTH and parent:
        for column in range(3):
            distinct = sorted({x[column] for x, _ in rows})
            for low, high in zip(distinct, distinct[1:]):
                cut = (low + high) // 2
                left = [p for x, p in rows if x[column] <= cut]
                right = [p for x, p in rows if x[column] > cut]
                if min(len(left), len(right)) < MIN_LEAF:
                    continue
                cost = impurity(left) + impurity(right)
                if cost < parent:
                    splits.append((cost, column, cut))
    if not splits:
        counts = Counter(labels)
        choice = min(counts, key=lambda label: (-counts[label], label))
        return dict(pair=choice, support=len(rows), votes=counts[choice])
    _, column, cut = min(splits)
    return dict(column=column, cut_kwh=cut,
                left=fit_tree([r for r in rows if r[0][column] <= cut], depth + 1),
                right=fit_tree([r for r in rows if r[0][column] > cut], depth + 1))


TREE = fit_tree(TRAINING)
TREE_MANIFEST = dict(MANIFEST, model="mog.shift-tree/v1", algorithm="binary-classification-tree",
                     max_depth=MAX_DEPTH, min_leaf=MIN_LEAF, loss="weighted-gini",
                     tie_break="ascending-feature-cut-and-class", tree_sha256=sha(encode(TREE)))


def manifest(classifier):
    require(classifier in CLASSIFIERS, "invalid-classifier")
    return (TREE_MANIFEST if classifier == "tree" else MANIFEST).copy()


def infer(frame, classifier="neighbor"):
    require(classifier in CLASSIFIERS, "invalid-classifier")
    if frame.holds:
        return None, {"reason": "context-withheld"}
    query = features(frame.readings_kwh)
    distance, match, pair = min(
        (sum(abs(a - b) for a, b in zip(query, vector, strict=True)), vector, label)
        for vector, label in TRAINING
    )
    trace = {"distance_kwh": distance, "neighbor_kwh": list(match)}
    if distance > MAX_DISTANCE:
        return None, dict(trace, reason="outside-training-neighborhood")
    if classifier == "tree":
        # Same coverage gate as the neighbor model. Agreement is correlated.
        steps = []
        node = TREE
        while "column" in node:
            column, cut = node["column"], node["cut_kwh"]
            branch = "left" if query[column] <= cut else "right"
            steps.append(dict(quarter=(1, 2, 4)[column], difference_kwh=query[column],
                              cut_kwh=cut, branch=branch))
            node = node[branch]
        trace.update(path=steps, support=node["support"], votes=node["votes"])
        pair = node["pair"]
    return pair, trace


def reconsider(frame, previous):
    """After a veto, try one new pair using observed peak demand and consent.

    This second strategy has no access to the AC ranking. It may still fail.
    """
    candidates = []
    for pair in product(QUARTERS, repeat=2):
        if pair == previous or any(site not in frame.participants and slot != ORIGINAL
                                   for site, slot in zip(SITES, pair, strict=True)):
            continue
        peak = max(load + BLOCK_KWH * (pair.count(i) - 2 * (i == ORIGINAL))
                   for i, load in enumerate(frame.readings_kwh, 1))
        candidates.append((peak, 2 - pair.count(ORIGINAL), pair))
    return min(candidates)[2]
