"""Snapshot of detector output for refactoring checks (functional, not quality evidence).

Scans every string literal in tests/*.py plus generated table rows in all language modes and
writes findings, evidence, rule inventory and errors as sorted ASCII JSON. Two snapshots from
the same corpus must be byte-identical when detection behaviour is unchanged:

    git worktree add --detach <scratch>\\base HEAD
    $env:PYTHONPATH = "<scratch>\\base\\src"; .\\.venv\\Scripts\\python.exe evaluation\\detection_snapshot.py <scratch>\\old.json
    $env:PYTHONPATH = "src";                  .\\.venv\\Scripts\\python.exe evaluation\\detection_snapshot.py <scratch>\\new.json
    fc.exe /b <scratch>\\old.json <scratch>\\new.json

`--rules-only` builds the detector without the statistical recognizer (`ner_model=None`), so a
commit that adds or retrains the model can still prove that the rule findings are unchanged.
"""

import ast
import json
import sys
from pathlib import Path


def corpus(root: Path) -> list[str]:
    texts = set()
    for path in sorted((root / "tests").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and 0 < len(node.value) < 5000:
                texts.add(node.value)
    for i in range(0, 28_000, 7):
        texts.add(f"Клиент{i} Тестов,+7 701 {i % 1000:03d} {i % 100:02d} 19,user{i}@example.kz,{1000 + i} KZT")
    return sorted(texts)


def main() -> int:
    args = [item for item in sys.argv[1:] if item != "--rules-only"]
    if len(args) != 1:
        print(__doc__)
        return 2
    from privacyguard.detection import Detector
    from privacyguard.segments import Segment

    detector = Detector(ner_model=None) if "--rules-only" in sys.argv[1:] else Detector()
    snapshot = {}
    for text in corpus(Path(__file__).resolve().parents[1]):
        for language in ("mixed", "kk", "ru", "en"):
            try:
                report = detector.scan(Segment("s", text), language=language)
                snapshot[f"{language}|{text}"] = [
                    [item.start, item.end, item.requires_mask,
                     [[e.entity_type, e.start, e.end, e.rule_id, e.validation.value] for e in item.evidence]]
                    for item in report.findings
                ] + [sorted(report.rules_run)]
            except Exception as error:  # the error code is part of the behaviour
                snapshot[f"{language}|{text}"] = f"{type(error).__name__}:{getattr(error, 'code', '')}"
    Path(args[0]).write_text(json.dumps(snapshot, ensure_ascii=True, sort_keys=True), encoding="ascii")
    print(len(snapshot))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
