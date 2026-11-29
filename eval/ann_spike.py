"""Single-threaded, active-vector ANN spike. Run from the repository root."""
import json
import os
import random
import sys
from pathlib import Path
from time import perf_counter

for variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[variable] = "1"

import faiss
import numpy as np
from usearch.index import Index

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.retrieval import _local_embed

N, Q, K = 10_000, 200, 5


def corpus():
    rng = random.Random(82)
    facts = []
    prompts = []
    for i in range(N + 64):
        team, project, topic, owner = [rng.randrange(n) for n in (80, 400, 120, 200)]
        facts.append(f"Team {team} discussed project {project} topic {topic} with owner {owner} in meeting {i}.")
        if i < Q:
            prompts.append(f"Who discussed topic {topic} for project {project} on team {team}?")
    return [np.asarray([_local_embed(t) for t in texts], dtype="float32")
            for texts in (facts, prompts)]


def timed(fn, *args):
    start = perf_counter()
    value = fn(*args)
    return (perf_counter() - start) * 1000, value


class IVF:
    def __init__(self, vectors):
        dim = vectors.shape[1]
        self.index = faiss.IndexIVFFlat(faiss.IndexFlatIP(dim), dim, 64, faiss.METRIC_INNER_PRODUCT)
        self.index.nprobe = 16
        self.index.train(vectors)
        self.index.add(vectors)

    def search(self, q):
        return self.index.search(q[None], K)[1][0]

    def add(self, key, vector):
        self.index.add_with_ids(vector[None], np.array([key], dtype="int64"))

    def remove(self, key):
        return self.index.remove_ids(np.array([key], dtype="int64"))


class Graph:
    def __init__(self, vectors):
        self.index = Index(ndim=vectors.shape[1], metric="cos", dtype="f32",
                           connectivity=16, expansion_add=128, expansion_search=64)
        self.index.add(np.arange(len(vectors), dtype="uint64"), vectors, threads=1)

    def search(self, q):
        return self.index.search(q, K, threads=1).keys

    def add(self, key, vector):
        self.index.add(key, vector, threads=1)

    def remove(self, key):
        return self.index.remove(key, compact=False, threads=1)


def run(backend, vectors, queries, scores, truth):
    build, index = timed(backend, vectors[:N])
    for query in queries[:20]:
        index.search(query)
    measurements = [timed(index.search, q) for q in queries]
    latency = [duration for duration, _ in measurements]
    strict, ties = [], []
    for (_, ids), row, expected in zip(measurements, scores, truth):
        found = set(ids)
        if len(found) != K or any(key < 0 or key >= N for key in found):
            raise ValueError(f"Invalid top-{K} result: {ids}")
        strict.append(len(found.intersection(expected)) / K)
        threshold = float(row[expected[-1]])
        # Use float64 for tolerance comparisons so both boundaries agree.
        gaps = row.astype("float64") - threshold
        required = set(np.flatnonzero(gaps > 1e-6))
        hits = len(found.intersection(required))
        interchangeable = np.count_nonzero(np.abs(gaps[ids]) <= 1e-6)
        ties.append((hits + min(K - len(required), interchangeable)) / K)

    updates = {}
    # Use disjoint, seeded samples of existing records across the entire store.
    old_keys = random.Random(83).sample(range(N), 64)
    for action, keys in (("add", range(N, N + 64)), ("invalidate", old_keys[:32]),
                         ("delete", old_keys[32:])):
        times = []
        for key in keys:
            if action == "add":
                duration, _ = timed(index.add, key, vectors[key])
            else:
                duration, removed = timed(index.remove, key)
                if removed != 1:
                    raise RuntimeError(f"{action}({key}) removed {removed} records")
            times.append(duration)
        updates[action + "_us"] = (np.percentile(times, [50, 95]) * 1000).tolist()
    # Check that each newly inserted ID exists and each retired ID is gone.
    for key in range(N, N + 64):
        if index.remove(key) != 1:
            raise RuntimeError(f"Missing newly added ID {key}")
    for key in old_keys:
        if index.remove(key) != 0:
            raise RuntimeError(f"Retired ID {key} remained in the active index")
    return dict(build_s=build/1000, query_ms=np.percentile(latency, [50, 95]).tolist(),
                recall5=float(np.mean(strict)), tie_recall5=float(np.mean(ties)), **updates)


if __name__ == "__main__":
    faiss.omp_set_num_threads(1)
    vectors, queries = corpus()
    for matrix in (vectors, queries):
        if not np.allclose(np.linalg.norm(matrix, axis=1), 1, rtol=0, atol=1e-6):
            raise ValueError("Cosine and inner product require unit vectors")
    scores = queries @ vectors[:N].T
    truth = np.argsort(-scores, axis=1, kind="stable")[:, :K]
    # Exact reference uses the same single-query API and thread count.
    exact = faiss.IndexFlatIP(vectors.shape[1])
    exact.add(vectors[:N])
    for repeat in range(3):
        for q in queries[:20]:
            exact.search(q[None], K)
        times = [timed(exact.search, q[None], K)[0] for q in queries]
        print(json.dumps(dict(repeat=repeat+1, backend="exact",
                              query_ms=np.percentile(times, [50, 95]).tolist())), flush=True)
        for backend in ((IVF, Graph) if repeat % 2 == 0 else (Graph, IVF)):
            print(json.dumps(dict(repeat=repeat+1, backend=backend.__name__,
                                  **run(backend, vectors, queries, scores, truth))), flush=True)
