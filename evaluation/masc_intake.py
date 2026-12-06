
"""Audit original MASC 3.0.0 named entities in selected public document genres.

Run in an approved QR-13 runtime. The report includes offsets integrity and aggregate
counts. This command does not assign evaluation roles or turn published tags into gold.
"""

import argparse
import hashlib
import io
import json
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

URL = ("https://github.com/nancyide/anc-website/releases/download/"
       "datasets-2026-09-25/MASC-3.0.0.zip")
SHA256 = "0b300d96016233c7c79b43559b477a6bb0ed16bb416d5c517eccb108a6228493"
SIZE = 36_358_521
GENRES = {"court-transcript", "govt-docs"}
LABELS = {"org": "ORGANIZATION", "person": "PERSON", "location": "LOCATION", "date": "DATE"}
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def elements(data: bytes, tag: str):
    return ET.fromstring(data).findall(f".//{{*}}{tag}")


def regions(data: bytes) -> dict[str, tuple[int, int]]:
    positions = {}
    for node in elements(data, "region"):
        key = node.attrib[XML_ID]
        start, end = map(int, node.attrib["anchors"].split())
        if key in positions or not 0 <= start <= end:
            raise ValueError("ambiguous or backwards GrAF region")
        positions[key] = start, end
    return positions


def token_nodes(data: bytes, positions: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
    tokens = {}
    for node in elements(data, "node"):
        targets = [positions[target] for link in node.findall("{*}link")
                   for target in link.attrib["targets"].split()]
        key = node.attrib[XML_ID]
        if not targets or key in tokens:
            raise ValueError("missing or ambiguous GrAF token region")
        tokens[key] = min(start for start, _ in targets), max(end for _, end in targets)
    return tokens


def audit_document(archive: zipfile.ZipFile, prefix: str) -> Counter:
    text = archive.read(prefix + ".txt").decode("utf-8-sig")
    positions = regions(archive.read(prefix + "-seg.xml"))
    tokens = token_nodes(archive.read(prefix + "-penn.xml"), positions)
    ne = archive.read(prefix + "-ne.xml")
    edges = defaultdict(list)
    for edge in elements(ne, "edge"):
        edges[edge.attrib["from"]].append(tokens[edge.attrib["to"]])
    sentences = sorted(regions(archive.read(prefix + "-s.xml")).values())
    if any(end > len(text) for _, end in (*positions.values(), *sentences)):
        raise ValueError("GrAF anchors exceed source character length")
    stats = Counter(documents=1, characters=len(text), sentences=len(sentences))
    emitted = set()
    annotations = set()
    for entity in elements(ne, "a"):
        entity_id = entity.attrib["ref"]
        if entity_id in annotations:
            raise ValueError("ambiguous GrAF entity annotation")
        annotations.add(entity_id)
        label = LABELS.get(entity.attrib["label"], "unknown")
        stats[f"{label}.published"] += 1
        token_spans = sorted(set(edges[entity_id]))
        if not token_spans:
            stats[f"{label}.missing_links"] += 1
            continue
        start, end = token_spans[0][0], max(last for _, last in token_spans)
        if start >= end or not text[start:end].strip():
            stats[f"{label}.empty"] += 1
        elif any(text[prev_end:next_start].strip() for (_, prev_end), (next_start, _) in
                 zip(token_spans, token_spans[1:])):
            stats[f"{label}.discontinuous"] += 1
        elif (start, end, label) in emitted:
            stats[f"{label}.duplicate"] += 1
        else:
            emitted.add((start, end, label))
            stats[f"{label}.anchored"] += 1
            if text[start].isspace() or text[end - 1].isspace():
                stats[f"{label}.padded"] += 1
            if not any(left <= start < end <= right for left, right in sentences):
                stats[f"{label}.outside_sentence"] += 1
            if "\n" in text[start:end]:
                stats[f"{label}.line_crossing"] += 1
    if edges.keys() != annotations:
        raise ValueError("GrAF entity edge without an annotation")
    return stats


def audit(data: bytes) -> dict:
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("MASC archive size or SHA-256 mismatch")
    by_genre = defaultdict(Counter)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in sorted(archive.namelist()):
            genre = PurePosixPath(name).parent.name
            if genre in GENRES and name.endswith("-ne.xml"):
                by_genre[genre].update(audit_document(archive, name.removesuffix("-ne.xml")))
    if set(by_genre) != GENRES or sum(value["documents"] for value in by_genre.values()) != 7:
        raise ValueError("unexpected MASC government and court inventory")
    return {"url": URL, "sha256": SHA256, "by_genre": dict(by_genre)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    with urllib.request.urlopen(URL, timeout=120) as response:
        report = audit(response.read(SIZE + 1))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
