"""E4 only: synthetic workloads for the research scorers and shard reader.

Run the same script with each tree's root as argument, in a fresh Python process.
Requires the research environment with pyarrow and psutil. No dataset or model is loaded.
"""

import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path

import psutil
import pyarrow as pa
import pyarrow.parquet as pq


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def main(root):
    sys.path.insert(0, str(root / "evaluation"))
    import ai_annotation
    import heldout_cohort
    import paired_bootstrap
    import real_data

    spans = [(120 * i, 120 * i + 110) for i in range(1500)]
    queries = [(s + 1, e + 1) for s, e in spans]
    mentions = [(i, 1, 4, "PERSON") for i in range(3500)]
    counts = [[1] * 8, [0, 1, 0, 0, 0, 0, 0, 0], [1, 0, 0, 0, 0, 0, 1, 0], [0] * 8] * 500
    result = {"seconds": {}, "outputs": {}, "input_sha256": digest([spans, queries, mentions, counts])}

    def timed(key, work):
        start = time.perf_counter()
        value = work()
        result["seconds"][key] = round(time.perf_counter() - start, 6)
        result["outputs"][key] = digest(value)

    def metrics():
        if hasattr(real_data, "_SpanIndex"):
            index = real_data._SpanIndex(spans)
            return index.characters, [(index.covers(s, e), index.overlaps(s, e)) for s, e in queries]
        # Reference primitives from the pre-index scorer. No text or annotated cohort.
        characters = len({i for a, b in spans for i in range(a, b)})
        return characters, [(any(a <= s and e <= b for a, b in spans),
                             any(a < e and s < b for a, b in spans)) for s, e in queries]

    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "fixture.parquet"
        pq.write_table(pa.table({c: ["x" * 500] * 8192 for c in heldout_cohort.COLUMNS}), path,
                       compression=None, use_dictionary=False)
        with path.open("rb") as stream:
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        result.update(shard_sha256=sha, shard_bytes=path.stat().st_size)
        timed("parquet", lambda: sum(1 for _ in heldout_cohort.shard_rows(path, sha)))
        timed("annotation", lambda: ai_annotation.score(mentions, mentions))
        timed("bootstrap", lambda: paired_bootstrap.compare(counts, counts, 500, 0)["base"])
        timed("interval_queries", metrics)
    info = psutil.Process().memory_info()
    if hasattr(info, "peak_wset"):
        result["peak_rss_mib"] = round(info.peak_wset / 2**20)
    print(json.dumps(result))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
