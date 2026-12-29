"""Post-diagnostic restriction to adjacent ORG fragments. No new repeat rules."""
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import v26
import v26_files
from v25 import fp, ORG, check


def adjacent(text, left, right):
    a, b, first = left
    s, e, last = right
    return (first == last == ORG and 0 <= a < b <= s < e <= len(text) and e-a <= 160
            and s-b <= 8 and not any(ch.isalnum() or ch in ".!?;:\r\n" for ch in text[b:s]))


def fragments(text, pred):
    return any(adjacent(text, left, right) for left, right in zip(pred, pred[1:]))


def supported(text, pred, a, b):
    hits = [hit for hit in pred if hit[0] < b and a < hit[1]]
    return (len(hits) >= 2 and hits[0][0] <= a and b <= hits[-1][1]
            and all(adjacent(text, left, right) for left, right in zip(hits, hits[1:])))


propose = v26.propose


def guarded(lines, arm, model):
    selected = [(t, p if len(t) <= v26.LIMIT and fragments(t, p) else []) for t, p in lines]
    for (text, pred), options in zip(selected, propose(selected, "short", model), strict=True):
        yield [(a, b) for a, b in options if supported(text, pred, a, b)]


@contextmanager
def hook():
    with patch.object(v26, "propose", guarded), v26.hook("short"):
        yield


def files(runtime, folder):
    original = v26_files.code

    def code(arm):
        return dict(original(arm), v26_multi=fp.hashlib.sha256(Path(__file__).read_bytes()).hexdigest())

    original_hook = v26.hook
    with patch.object(v26_files, "code", code), patch.object(v26, "propose", guarded), \
            patch.object(v26, "hook", lambda arm: original_hook("short")):
        v26_files.run(runtime, folder, ["multi"])


def development(runtime, folder):
    import annotation
    import v26_dev
    path = folder / "guarded-lines.json"
    with patch.object(v26, "propose", guarded):
        v26_dev.run(runtime, path)
    data = annotation.decode(annotation.read(path))
    for cell in data["cells"].values():
        check(cell.pop("late") == cell["short"], "DETERMINISM")
        cell["multi"] = cell.pop("short")
    data["command"] = "python evaluation/v26_multi.py RUNTIME PRIVATE dev"
    annotation.publish_local(folder / "multi-dev.json", annotation.encode(data))


if __name__ == "__main__":
    from confirmation import install
    runtime = Path(sys.argv[1])
    install(runtime)
    {"files": files, "dev": development}[sys.argv[3]](runtime, Path(sys.argv[2]))
