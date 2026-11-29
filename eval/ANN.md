# ANN options for the active-memory index

With 10,000 synthetic memories, Faiss IVF achieved 81.3% strict recall@5 and USearch achieved 85.9%. The exact scan is a native-library reference for vector candidate selection. Memline's HTTP API, lexical and graph signals, and temporal filtering are outside these timings.

| Index | Build (s) | Query p50 / p95 (ms) | Strict recall@5 | With cutoff ties |
|---|---:|---:|---:|---:|
| Faiss IVFFlat (64 lists, 16 probes) | 0.493 | 0.467 / 1.034 | 81.3% | 88.1% |
| USearch (f32, connectivity 16, expansion 128 build / 64 search) | 8.458 | 0.752 / 1.418 | 85.9% | 93.2% |
| Faiss FlatIP (exact latency reference) | — | 1.773 / 3.173 | — | — |

| Index | Add p50 / p95 (µs) | Invalidate p50 / p95 (µs) | Delete p50 / p95 (µs) |
|---|---:|---:|---:|
| Faiss IVFFlat | 16.4 / 58.0 | 120.1 / 206.8 | 118.5 / 190.0 |
| USearch | 1547.0 / 2161.9 | 96.6 / 211.1 | 66.2 / 125.0 |

**Method.** Seed 82 generates 10,000 short synthetic meeting facts. Each of 200 queries rephrases the project, team and topic fields from one fact. The project's local hashing embedder encodes memories and queries as normalized 256-dimensional float32 vectors. Exact ground truth ranks every vector by inner product, breaking exact ties by increasing ID. Strict recall is the mean fraction of the five reference IDs returned. The tie-aware score accepts interchangeable neighbors within 1e-6 of the fifth score, while reserving a slot for every strictly higher-scoring neighbor.

Each of three repetitions builds each ANN index, including IVF training, warms it with 20 queries and times 200 individual top-five requests. The tables show the median of three run-level measurements on one thread (Intel i9-13900H, Ubuntu under WSL2, Python 3.10.6). Run-level p95 ranges were 0.930–1.156 ms for IVF, 0.952–1.611 ms for USearch and 2.749–3.353 ms for exact search.

Each index receives 64 new IDs. Seed 83 selects two disjoint samples of 32 original IDs for invalidation and deletion. Both operations remove the ID from the active-vector index. In Memline an invalidated memory retains its history in the backing store. The measurements exclude database updates, disk persistence and reclaiming storage. USearch uses its default non-compacting removal. The script verifies each new ID was inserted and each retired ID is gone.

**Operational weight.** Faiss CPU 1.8.0.post1 uses native binaries, NumPy <2 and packaging, under MIT. This release ships Linux and macOS wheels for x86-64/Arm64 and Windows x64 wheels. USearch 2.16.9 uses native binaries, NumPy, tqdm and SimSIMD, under Apache-2.0. Its wheels cover Linux (glibc and musl), macOS and Windows, including Windows Arm64. Only Linux x86-64 was exercised here. [Faiss release files](https://pypi.org/project/faiss-cpu/1.8.0.post1/#files) · [USearch release files](https://pypi.org/project/usearch/2.16.9/#files)

**Reproduce.** From the repository root on Linux x86-64, use Python 3.10 in a fresh virtual environment. The environment variables below make the pinned USearch wheel's bundled libraries and SimSIMD symbols discoverable on the measured host.

~~~sh
python -m pip install numpy==1.26.4 packaging==24.2 faiss-cpu==1.8.0.post1 usearch==2.16.9 simsimd==6.2.1 tqdm==4.67.1
site=$(python -c 'import sysconfig; print(sysconfig.get_paths()["platlib"])')
LD_LIBRARY_PATH="$site/usearch:$site/simsimd${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
LD_PRELOAD="$(ls "$site"/simsimd*.so)" python eval/ann_spike.py
~~~

**Recommendation.** Keep the exact scan as a quality reference. Trial Faiss IVF first for a latency-sensitive candidate stage with frequent inserts. USearch recovered more reference neighbors at these settings and warrants a trial where recall takes priority. Before choosing a backend, measure end-to-end retrieval quality with representative queries, overfetch, reranking and temporal filters. This spike covers one templated workload and one configuration per library.
