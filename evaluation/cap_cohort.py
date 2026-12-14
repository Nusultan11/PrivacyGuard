"""Select and convert the source-independent US court reference cohorts (CAP, R2, QR-15).

    python evaluation/cap_cohort.py select VOLUMES_DIR OUT_DIR
    python evaluation/cap_cohort.py review INVENTORY ANNOTATIONS.tsv REVIEWER OUTPUT.json

`select` reads the twelve pinned Caselaw Access Project volume archives (static.case.law), checks
their SHA-256, and writes `development/` and `confirmation/` folders, each with an annotation
inventory (`human_documents_v1` rows) and the raw case JSON files that `annotation.py
assemble-agent --raw` verifies. A volume belongs to one part only, so the parts share no case.
Each document is a case caption (parties, attorneys, judges) followed by whole opinion
paragraphs: the header of a court record and its opening. Cases are ranked by a seeded SHA-256
of their identifier, never by content or by any detector.

`review` turns an agent annotation list (`document<TAB>segment<TAB>CATEGORY<TAB>exact surface
[<TAB>occurrence][<TAB>entity]`, segments counted from 1, `*` marks every occurrence of the
surface in the segment) into the review JSON that `annotation.py assemble-agent` reads.
Aggregate receipts only; text stays in private storage (QR-04, SR-16).
"""

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
import annotation  # noqa: E402

SEED = "cap-us-court-20261214"
# (reporter slug, volume, archive SHA-256, part, domain). A reporter contributes one volume to
# each part; the two volumes are years apart.
VOLUMES = (
    ("br", 300, "22ad9ed28585a80a3fb3a3fed2a6347167ebc5712896ac3ebce3023ca55c98ee", "development", "us-bankruptcy"),
    ("br", 500, "d8e063496a7cf0c1fc202d331f36cb6e48a19c9699eee55bdf215b184ba7b338", "confirmation", "us-bankruptcy"),
    ("f-supp-2d", 400, "a1da8b76c8bfd32b5a31f325404f7c4482d05111995a6ae934759d25f67d396b", "development",
     "us-federal-district"),
    ("f-supp-2d", 700, "3f9c1b826dd08083daf71602a63f75dfa28ae0c75499170bf746a8c12b83c1e5", "confirmation",
     "us-federal-district"),
    ("f3d", 300, "183e7fc1baae9c8aab634070d7f283e1b3712e9718425e3c37e2a2f70a771e66", "development",
     "us-federal-appeals"),
    ("f3d", 700, "8a9c490d554baf02c18d6c9eef6a8b2be3aedb6981a8963a119c8b8f0d526673", "confirmation",
     "us-federal-appeals"),
    ("cal-app-4th", 100, "1c407391b40193dbd767a6db727446b7e1792a2fc0966d5c8638a1b1a540d0b8", "development",
     "us-state-appeals"),
    ("cal-app-4th", 200, "cb66fa2d6b1c3582ab4977387088360e61c95f46edca46085bda8a5b71abb0e3", "confirmation",
     "us-state-appeals"),
    ("tc", 120, "8b0f6fcb71804e97334695580324680fb6e46a215a56ae84844f7755125c18ef", "development", "us-tax"),
    ("tc", 140, "8018ec7ce38dc4b89cfdefccd68fd5d67c8945a91b1f8b09be2e8c203deaf263", "confirmation", "us-tax"),
    ("fed-cl", 60, "d33608219c2d7c3d3afd0f4f786c56da5da1867e97f5da45aec61e449e479313", "development",
     "us-federal-claims"),
    ("fed-cl", 110, "a2cc3e9efa5d100edd85e1e793012d0267c8c0bcbbe233d1cae3d5990d27ce5c", "confirmation",
     "us-federal-claims"),
)
PER_VOLUME = 3
HEADER_CHARS = 1400
DOCUMENT_CHARS = 2400
SEGMENT_CHARS = 1600
MIN_OPINION_CHARS = 1200
# Family, juvenile, medical and pseudonymous matters are left out of a research cohort (case
# name), and so are openings about minors or sexual offences (selected text).
SENSITIVE = re.compile(r"\b(?:Doe|minors?|juveniles?|child(?:ren)?|adoption|guardianship|custody|marriage of|"
                       r"parents? of|vaccine)\b", re.IGNORECASE)
SENSITIVE_TEXT = re.compile(r"\b(?:minors?|juveniles?|child(?:ren)?|molest\w*|rape|sexual (?:abuse|assault|activity|"
                            r"offen\w+|conduct))\b", re.IGNORECASE)


def document(case, reporter, volume, domain):
    """Caption and opening of one case, or None when it is too long, too short or sensitive."""
    if SENSITIVE.search(case.get("name") or ""):
        return None
    body = case["casebody"]
    opinions = [o for o in body.get("opinions") or [] if o.get("text")]
    if not opinions or len(opinions[0]["text"]) < MIN_OPINION_CHARS:
        return None
    header = [line.strip() for key in ("parties", "attorneys", "judges") for line in body.get(key) or []]
    header = [line for line in header if line]
    if not header or sum(len(s) + 1 for s in header) > HEADER_CHARS:
        return None
    segments, size = list(header), sum(len(s) + 1 for s in header)
    for paragraph in (p.strip() for p in opinions[0]["text"].split("\n")):
        if not paragraph:
            continue
        if size + len(paragraph) + 1 > DOCUMENT_CHARS:
            break
        segments.append(paragraph)
        size += len(paragraph) + 1
    if len(segments) == len(header) or any(len(s) > SEGMENT_CHARS for s in segments):
        return None
    if any("[[" in s or "]]" in s or "\r" in s for s in segments) or any(SENSITIVE_TEXT.search(s) for s in segments):
        return None
    return {"document_id": f"cap-{reporter}-{volume}-{case['file_name']}", "source_group": f"cap-{reporter}",
            "source_record": f"{reporter}-{volume}-{case['file_name']}.json", "domain": domain, "language": "en",
            "segments": segments}


def select(volumes_dir: Path, out: Path) -> dict:
    parts = {"development": [], "confirmation": []}
    raws = {"development": {}, "confirmation": {}}
    for reporter, volume, sha256, part, domain in VOLUMES:
        data = (volumes_dir / f"{reporter}_{volume}.zip").read_bytes()
        if hashlib.sha256(data).hexdigest() != sha256:
            raise SystemExit(f"volume checksum mismatch: {reporter} {volume}")
        with zipfile.ZipFile(volumes_dir / f"{reporter}_{volume}.zip") as archive:
            names = sorted(n for n in archive.namelist() if re.fullmatch(r"json/[0-9]{4}-[0-9]{2}\.json", n))
            ranked = sorted(((archive.read(n), n) for n in names),
                            key=lambda item: hashlib.sha256(
                                f"{SEED}:{json.loads(item[0])['id']}".encode()).hexdigest())
            taken = 0
            for raw, _ in ranked:
                row = document(json.loads(raw), reporter, volume, domain)
                if row is None:
                    continue
                row["source_sha256"] = hashlib.sha256(raw).hexdigest()
                parts[part].append(row)
                raws[part][row["source_record"]] = raw
                taken += 1
                if taken == PER_VOLUME:
                    break
    receipt = {"seed": SEED, "volumes": [{"reporter": r, "volume": v, "sha256": s, "part": p, "domain": d}
                                         for r, v, s, p, d in VOLUMES], "parts": {}}
    for part, rows in parts.items():
        folder = out / part
        (folder / "raw").mkdir(parents=True, exist_ok=False)
        for name, raw in raws[part].items():
            (folder / "raw" / name).write_bytes(raw)
        data = annotation.encode({"format": annotation.FORMAT, "categories": ["ORGANIZATION", "PERSON"],
                                  "documents": sorted(rows, key=lambda r: r["document_id"])})
        annotation.inventory(data)
        (folder / "inventory.json").write_bytes(data)
        receipt["parts"][part] = {"documents": len(rows), "segments": sum(len(r["segments"]) for r in rows),
                                  "characters": sum(len("\n".join(r["segments"])) for r in rows),
                                  "inventory_sha256": annotation.digest(data),
                                  "domains": sorted({r["domain"] for r in rows})}
    return receipt


def occurrences(text, surface):
    start = text.find(surface)
    while start != -1:
        yield start
        start = text.find(surface, start + 1)


def review(inventory_path: Path, tsv: Path, reviewer: str) -> dict:
    data = inventory_path.read_bytes()
    records = annotation.inventory(data)
    documents = {key: {"complete": True, "mentions": []} for key in records}
    seen, entities = set(), {}
    for number, line in enumerate(tsv.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cells = line.split("\t")
        if len(cells) < 4 or cells[0] not in records or cells[2] not in ("PERSON", "ORGANIZATION"):
            raise SystemExit(f"invalid annotation line {number}")
        doc = records[cells[0]][0]
        i = int(cells[1]) - 1
        if not 0 <= i < len(doc.segments) or not cells[3] or cells[3] != cells[3].strip():
            raise SystemExit(f"invalid annotation line {number}")
        found = list(occurrences(doc.segments[i].text, cells[3]))
        which = cells[4] if len(cells) > 4 and cells[4] else "1"
        starts = found if which == "*" else found[int(which) - 1:int(which)] if 0 < int(which) <= len(found) else []
        if not starts:
            raise SystemExit(f"surface not found on line {number}")
        entity = None
        if cells[2] == "PERSON":
            key = cells[5] if len(cells) > 5 and cells[5] else cells[3]
            entity = entities.setdefault((cells[0], key), sum(1 for d, _ in entities if d == cells[0]) + 1)
        for start in starts:
            mark = (cells[0], i, start, start + len(cells[3]))
            if any(m[:2] == mark[:2] and m[2] < mark[3] and mark[2] < m[3] for m in seen):
                raise SystemExit(f"overlapping annotation line {number}")
            seen.add(mark)
            documents[cells[0]]["mentions"].append([i, start, start + len(cells[3]), cells[2], entity, cells[3]])
    return {"inventory_sha256": annotation.digest(data), "reviewer": reviewer, "documents": documents}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="action", required=True)
    pick = sub.add_parser("select")
    pick.add_argument("volumes", type=Path)
    pick.add_argument("out", type=Path)
    convert = sub.add_parser("review")
    convert.add_argument("inventory", type=Path)
    convert.add_argument("annotations", type=Path)
    convert.add_argument("reviewer")
    convert.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "select":
        receipt = select(args.volumes, args.out)
        (args.out / "selection.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(receipt["parts"], indent=2))
    else:
        value = review(args.inventory, args.annotations, args.reviewer)
        args.output.write_bytes(annotation.encode(value))
        print(f"mentions={sum(len(d['mentions']) for d in value['documents'].values())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
