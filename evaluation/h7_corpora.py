"""Deterministic, rights-cleared corpus selection and EDA for the H7 multilingual ML cycle (QR-01–QR-04).

Builds bounded, leakage-safe `human_documents_v1` inventories in private persistent storage:
- CAP US Court Records (training only, 12 volumes strictly disjoint from `cap_cohort.py` R2 references).
- CUAD v1 Commercial Contracts (CC BY 4.0, split strictly by contract into training and independent R2 confirmation).
- Enron Business Correspondence (FERC Public Domain / Apache-2.0, split strictly by sender mailbox into training
  and independent R2 confirmation).
- Kazakh Legal Acts (`kk-legalrag-distant-v2`, disjoint from R2, reserve, v1, and person-v2 acts, for complete
  PERSON + ORGANIZATION GPU E1-AI annotation).

Aggregate EDA receipts hold counts and hashes only; raw text stays in private persistent storage (QR-04, SR-16).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))
import annotation  # noqa: E402
import cap_cohort  # noqa: E402

SEED = "h7-final-20261214"

# 12 CAP volumes strictly disjoint from cap_cohort.VOLUMES (br 300/500, f-supp-2d 400/700, f3d 300/700,
# cal-app-4th 100/200, tc 120/140, fed-cl 60/110).
CAP_TRAIN_VOLUMES = (
    ("br", 250, "a68274703043d85097ce0b069016b18c2d9ccd65251de8b79e7a7241022cae53", "us-bankruptcy"),
    ("br", 400, "626180f2667169df666fc5d410f1301e6ff8ba7de1cdb0f561a8c994bcfd15d0", "us-bankruptcy"),
    ("f-supp-2d", 300, "ba16ec0ecb99936f61b39366a2856a3c8a828197e65be6bb30c2a3508d24529c", "us-federal-district"),
    ("f-supp-2d", 550, "94b64ca6d2cbbaabf25df256c59378c0f8799fb6c506163509e94bca780e0423", "us-federal-district"),
    ("f3d", 200, "15b5d2944800ef9383e256f705945d9316d49e7836eef44141379c35761c1c75", "us-federal-appeals"),
    ("f3d", 500, "ff5f86a53b5f6479082becbd8065e006e97aae47feea3fa7d105e2386fef44f9", "us-federal-appeals"),
    ("cal-app-4th", 50, "dfa57c613af28de6c958cc85264911bdaabda5c2f35f661e2dc4d9cde4901046", "us-state-appeals"),
    ("cal-app-4th", 150, "e6f0ca5a610b1f67b6789ac6d9a47288f5b2b8ebd4146e5464a0446e9591ef16", "us-state-appeals"),
    ("tc", 100, "2cf892ae1a7404c62751dec98d939689eafa5c7d8ba83edb98b45af2dc7ff778", "us-tax"),
    ("tc", 130, "578b1355840df35d051ee545f6709b3fa3048a2b5da629c41a8243d8aa70afba", "us-tax"),
    ("fed-cl", 45, "f3ab6611705dcd3a8925b38ce41a476bb92dc8f9cfad80130594c664479fd8d5", "us-federal-claims"),
    ("fed-cl", 85, "41b7bee73b99f96e45188d5aabeeaa5f702b44e3ce2b2778cb26309243315777", "us-federal-claims"),
)

CUAD_ZIP_SHA256 = "f8161d18bea4e9c05e78fa6dda61c19c846fb8087ea969c172753bc2f45b999a"
ENRON_PARQUET_SHA256 = "43bd36345aa792762f74db2d4e39f9f19231e32a3d0ada547f0a138d81a6a231"

SEGMENT_LIMIT = 1400
DOCUMENT_LIMIT = 2400

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_SENSITIVE = re.compile(
    r"\b(?:minors?|juveniles?|child(?:ren)?|molest\w*|rape|sexual\s+(?:abuse|assault|harassment|offen\w+)|"
    r"ssn|social\s+security|password)\b",
    re.IGNORECASE,
)
_EMAIL_JUNK = re.compile(
    r"(?:^Subject:\s*(?:Re:\s*)*$|out of office|auto-?reply|unsubscribe|mailer-daemon|undeliverable|"
    r"-----Original Message-----|Forwarded by|BEGIN PGP|Content-Type:|yahoogroups|hotmail\.com|aol\.com|"
    r"click here|free download|shit|fuck|bitch|ass\b|homos|golden shower)",
    re.IGNORECASE | re.MULTILINE,
)
_FROM_RE = re.compile(r"^From:\s*([^\r\n]+)", re.MULTILINE)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _split_segment(text: str, limit: int = SEGMENT_LIMIT) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for sent in _SENT_SPLIT.split(text):
        sent = sent.strip()
        if not sent:
            continue
        if len(sent) > limit:
            if cur:
                parts.append(cur)
                cur = ""
            # Hard-wrap on spaces only if a single sentence exceeds limit
            words, buf = sent.split(" "), ""
            for w in words:
                if buf and len(buf) + 1 + len(w) > limit:
                    parts.append(buf)
                    buf = w
                else:
                    buf = f"{buf} {w}".strip() if buf else w
            if buf:
                parts.append(buf)
            continue
        if cur and len(cur) + 1 + len(sent) > limit:
            parts.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip() if cur else sent
    if cur:
        parts.append(cur)
    return parts


def _pack_paragraphs(raw_paragraphs: list[str], *, doc_limit: int = DOCUMENT_LIMIT) -> list[str]:
    segments, size = [], 0
    for para in raw_paragraphs:
        for seg in _split_segment(para):
            if "[[" in seg or "]]" in seg or "\r" in seg:
                continue
            if size + len(seg) + 1 > doc_limit:
                return segments
            segments.append(seg)
            size += len(seg) + 1
    return segments


def _eda_summary(rows: list[dict], inventory_bytes: bytes) -> dict:
    seg_lens = [len(s) for r in rows for s in r["segments"]]
    doc_lens = [sum(len(s) for s in r["segments"]) for r in rows]
    seg_lens.sort()
    doc_lens.sort()
    return {
        "documents": len(rows),
        "segments": len(seg_lens),
        "characters": sum(doc_lens),
        "source_groups": len({r["source_group"] for r in rows}),
        "domains": dict(sorted(Counter(r["domain"] for r in rows).items())),
        "segment_chars_median": seg_lens[len(seg_lens) // 2] if seg_lens else 0,
        "segment_chars_max": seg_lens[-1] if seg_lens else 0,
        "document_chars_median": doc_lens[len(doc_lens) // 2] if doc_lens else 0,
        "document_chars_max": doc_lens[-1] if doc_lens else 0,
        "inventory_sha256": annotation.digest(inventory_bytes),
    }


def _write_inventory(out_dir: Path, name: str, rows: list[dict], raw_files: dict[str, bytes] | None = None) -> dict:
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    if raw_files:
        raw_dir = folder / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        for fname, content in raw_files.items():
            (raw_dir / fname).write_bytes(content)
    ordered = sorted(rows, key=lambda r: r["document_id"])
    payload = annotation.encode({
        "format": annotation.FORMAT,
        "categories": ["ORGANIZATION", "PERSON"],
        "documents": ordered,
    })
    annotation.inventory(payload)
    (folder / "inventory.json").write_bytes(payload)
    return _eda_summary(ordered, payload)


def build_cap_train(volumes_dir: Path, out_dir: Path, per_volume: int = 15) -> dict:
    rows = []
    seen_ids = set()
    for reporter, volume, expected_sha, domain in CAP_TRAIN_VOLUMES:
        path = volumes_dir / f"{reporter}_{volume}.zip"
        if _sha256_file(path) != expected_sha:
            raise SystemExit(f"CAP checksum mismatch: {path}")
        with zipfile.ZipFile(path) as zf:
            names = sorted(n for n in zf.namelist() if re.fullmatch(r"json/[0-9]{4}-[0-9]{2}\.json", n))
            ranked = sorted(
                ((zf.read(n), n) for n in names),
                key=lambda item: hashlib.sha256(f"{SEED}:cap:{json.loads(item[0])['id']}".encode()).hexdigest(),
            )
            taken = 0
            for raw, _ in ranked:
                row = cap_cohort.document(json.loads(raw), reporter, volume, domain)
                if row is None or row["document_id"] in seen_ids:
                    continue
                seen_ids.add(row["document_id"])
                row["source_sha256"] = _sha256_bytes(raw)
                rows.append(row)
                taken += 1
                if taken == per_volume:
                    break
    return _write_inventory(out_dir, "cap-us-court-train", rows)


def build_cuad(cuad_zip: Path, out_dir: Path, *, train_limit: int = 140, confirm_limit: int = 20) -> dict:
    if _sha256_file(cuad_zip) != CUAD_ZIP_SHA256:
        raise SystemExit("CUAD data.zip checksum mismatch")
    with zipfile.ZipFile(cuad_zip) as zf:
        data = json.loads(zf.read("CUADv1.json"))["data"]
    ranked = sorted(
        data,
        key=lambda item: hashlib.sha256(f"{SEED}:cuad:{item['title']}".encode()).hexdigest(),
    )
    eligible = []
    for item in ranked:
        title = item["title"]
        context = item["paragraphs"][0]["context"]
        if len(context) < 800 or _SENSITIVE.search(context[:4000]):
            continue
        # Take the opening (title, preamble, parties, definitions) + signature block tail if present
        raw_paras = [p.strip() for p in re.split(r"\r?\n\s*\r?\n|\r?\n", context[:6000]) if p.strip()]
        segments = _pack_paragraphs(raw_paras, doc_limit=DOCUMENT_LIMIT)
        if len(segments) < 3 or sum(len(s) for s in segments) < 500:
            continue
        # Extract contract type from title suffix if available
        m = re.search(r"-([A-Z][A-Z\s]{3,40})$", title)
        domain = "us-commercial-contract"
        if m:
            slug = re.sub(r"[^a-z0-9]+", "-", m.group(1).strip().lower()).strip("-")
            if slug:
                domain = f"contract-{slug[:28]}"
        raw_bytes = context.encode("utf-8")
        doc_hash = _sha256_bytes(raw_bytes)
        safe_prefix = re.sub(r"[^a-z0-9_-]+", "_", title.lower()).strip("_-")[:48] or "contract"
        safe_id = f"{safe_prefix}_{doc_hash[:8]}"
        filer = re.sub(r"[^a-z0-9]+", "", title.split("_")[0].lower())[:32] or doc_hash[:8]
        row = {
            "document_id": f"cuad-{safe_id}",
            "source_group": f"cuad-filer-{filer}",
            "source_record": f"{safe_id}.txt",
            "source_sha256": doc_hash,
            "domain": domain,
            "language": "en",
            "segments": segments,
        }
        eligible.append((filer, row, raw_bytes))
    # Ensure confirm and train share ZERO filing companies
    confirm_rows, confirm_raws, confirm_filers = [], {}, set()
    train_rows = []
    for filer, row, raw_bytes in eligible:
        if len(confirm_rows) < confirm_limit and filer not in confirm_filers:
            confirm_filers.add(filer)
            confirm_rows.append(row)
            confirm_raws[row["source_record"]] = raw_bytes
        elif filer not in confirm_filers and len(train_rows) < train_limit:
            train_rows.append(row)
    return {
        "eligible_contracts": len(eligible),
        "confirm": _write_inventory(out_dir, "cuad-contracts-confirm", confirm_rows, confirm_raws),
        "train": _write_inventory(out_dir, "cuad-contracts-train", train_rows),
    }


def build_enron(parquet_path: Path, out_dir: Path, *, train_limit: int = 160, confirm_limit: int = 24) -> dict:
    import pyarrow.parquet as pq

    if _sha256_file(parquet_path) != ENRON_PARQUET_SHA256:
        raise SystemExit("Enron parquet checksum mismatch")
    pf = pq.ParquetFile(parquet_path)
    by_sender: dict[str, list[tuple[str, dict, bytes]]] = defaultdict(list)
    seen_body_hash = set()
    scanned = 0
    for batch in pf.iter_batches(batch_size=2000, columns=["text"]):
        for text in batch.column("text").to_pylist():
            scanned += 1
            if not text or not (450 <= len(text) <= 4500):
                continue
            if _SENSITIVE.search(text) or _EMAIL_JUNK.search(text):
                continue
            m = _FROM_RE.search(text)
            if not m:
                continue
            sender = m.group(1).strip().lower()
            if not any(tag in sender for tag in ("@enron.com", "@enron", "@ect")) or len(sender) > 100:
                continue
            # Keep compact headers (From, To, Subject, Cc) + body lines
            lines = [ln.strip() for ln in text.replace("\r\n", "\n").split("\n")]
            kept = []
            in_body = False
            for ln in lines:
                if not in_body:
                    if not ln:
                        in_body = True
                        continue
                    if ln.startswith(("From:", "To:", "Cc:", "Subject:")):
                        kept.append(ln)
                else:
                    if ln:
                        kept.append(ln)
            segments = _pack_paragraphs(kept, doc_limit=DOCUMENT_LIMIT)
            if len(segments) < 4 or sum(len(s) for s in segments) < 350:
                continue
            # Require at least some capitalized multi-word names/orgs signal? No — keep natural distribution
            # including emails with few or zero orgs for trustworthy negative supervision!
            body_key = hashlib.sha256("\n".join(segments[2:]).lower().encode("utf-8")).hexdigest()[:16]
            if body_key in seen_body_hash:
                continue
            seen_body_hash.add(body_key)
            raw_bytes = text.encode("utf-8")
            doc_hash = _sha256_bytes(raw_bytes)
            sender_hash = hashlib.sha256(sender.encode("utf-8")).hexdigest()[:10]
            rank = hashlib.sha256(f"{SEED}:enron:{doc_hash}".encode()).hexdigest()
            row = {
                "document_id": f"enron-{doc_hash[:12]}",
                "source_group": f"enron-sender-{sender_hash}",
                "source_record": f"enron-{doc_hash[:12]}.txt",
                "source_sha256": doc_hash,
                "domain": "us-business-email",
                "language": "en",
                "segments": segments,
            }
            by_sender[sender_hash].append((rank, row, raw_bytes))
            if len(by_sender) >= 400 and sum(len(v) for v in by_sender.values()) >= 1200:
                break
        if len(by_sender) >= 400 and sum(len(v) for v in by_sender.values()) >= 1200:
            break

    # Sort sender mailboxes deterministically so confirm and train share ZERO senders
    senders = sorted(by_sender.keys(), key=lambda s: hashlib.sha256(f"{SEED}:sender:{s}".encode()).hexdigest())
    confirm_rows, confirm_raws = [], {}
    train_rows = []
    for s in senders:
        items = sorted(by_sender[s], key=lambda x: x[0])
        if len(confirm_rows) < confirm_limit:
            _, row, raw_bytes = items[0]
            confirm_rows.append(row)
            confirm_raws[row["source_record"]] = raw_bytes
        elif len(train_rows) < train_limit:
            for _, row, _ in items[:2]:
                train_rows.append(row)
                if len(train_rows) == train_limit:
                    break
        if len(confirm_rows) >= confirm_limit and len(train_rows) >= train_limit:
            break
    return {
        "scanned_emails": scanned,
        "distinct_senders": len(by_sender),
        "confirm": _write_inventory(out_dir, "enron-correspondence-confirm", confirm_rows, confirm_raws),
        "train": _write_inventory(out_dir, "enron-business-train", train_rows),
    }


def build_kk_complete_train(data_cache: Path, out_dir: Path, *, limit: int = 200) -> dict:
    """Select stratified Kazakh legal acts from kk-legalrag-distant-v2, strictly disjoint from
    kk-adilet-r2-20261204, kk-adilet-reserve-ai-20261212, kk-legal-ai-v1 (40), and kk-legal-person-ai-v2 (120)."""
    import annotate_run
    import real_data
    from kk_legal_eda import SOURCE

    taken = {row["source_record"] for row in annotate_run.kk_legal_inventory(data_cache, 40)}
    taken |= {row["source_record"] for row in annotate_run.kk_legal_person_inventory(data_cache, 50)}
    taken |= {row["source_record"] for row in annotate_run.kk_legal_person_inventory_v2(data_cache, 120)}
    item = next(item for item in real_data.load_registry()["datasets"] if item["id"] == SOURCE)
    data = real_data.fetch(item, data_cache)
    excluded, regions, sentences = real_data.kk_legal_exclusions()
    if regions:
        raise SystemExit("The pinned cohort-disjoint selection is required.")
    acts = defaultdict(list)
    for record, text, _ in real_data.kk_legal_sentences(
        data, excluded, labels=False, exclude_regions=False, excluded_sentences=sentences, source_order=True
    ):
        acts[record].append(text)
    if sum(map(len, acts.values())) != item["parsed_samples"]:
        raise SystemExit("The pinned legal sentence count did not reproduce.")

    upper = "А-ЯӘҒҚҢӨҰҮҺІЁ"
    per_sig = re.compile(
        rf"(?-i:[{upper}]\.\s*(?:[{upper}]\.\s*)?[{upper}](?:[а-яәғқңөұүһіё]{{2,}}|[{upper}]{{2,}}))"
        rf"|[{upper}][а-яәғқңөұүһіё]+(?:ұлы|улы|қызы|кызы|ович|евич|овна|евна)\b"
    )
    kk_letters = frozenset("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
    strata = {"per_rich": defaultdict(list), "org_rich": defaultdict(list), "balanced": defaultdict(list)}
    for record, segs in acts.items():
        if f"adilet-{record.lower()}" in taken or not (4 <= len(segs) <= 35):
            continue
        if any(len(s) > SEGMENT_LIMIT for s in segs):
            continue
        joined = "\n".join(segs)
        if kk_letters.isdisjoint(joined):
            continue
        pcount = len(per_sig.findall(joined))
        stratum = "per_rich" if pcount >= 2 else "org_rich" if pcount == 1 else "balanced"
        strata[stratum][record[0]].append(record)
    for families in strata.values():
        for family in families.values():
            family.sort(key=lambda r: hashlib.sha256(f"{SEED}:kk:{r}".encode()).hexdigest(), reverse=True)

    quotas = {"per_rich": round(limit * 0.45), "org_rich": round(limit * 0.25)}
    quotas["balanced"] = limit - quotas["per_rich"] - quotas["org_rich"]
    selected, seen_norms, stratum_of = [], set(), {}
    for stratum, quota in quotas.items():
        families, chosen = strata[stratum], 0
        while chosen < quota and any(families.values()):
            for _, family in sorted(families.items()):
                while family:
                    record = family.pop()
                    norms = [real_data.normalized(s) for s in acts[record]]
                    if norms and sum(n in seen_norms for n in norms) / len(norms) > 0.4:
                        continue
                    seen_norms.update(norms)
                    selected.append(record)
                    stratum_of[record] = stratum
                    chosen += 1
                    break
                if chosen == quota:
                    break
    rows = [
        {
            "document_id": f"kk-legal-cmp2-{record.lower()}",
            "source_group": f"adilet-{record.lower()}",
            "source_record": f"adilet-{record.lower()}",
            "source_sha256": annotate_run.document_sha256(acts[record]),
            "domain": f"adilet-{record[0].lower()}-{stratum_of[record]}",
            "language": "kk",
            "segments": acts[record],
        }
        for record in selected
    ]
    return _write_inventory(out_dir, "kk-legal-complete-v2", rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--raw-root", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard\datasets\raw"))
    parser.add_argument("--out", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard\datasets\processed\h7-20261214"))
    parser.add_argument("--receipt", type=Path, default=ROOT / "docs/quality/ml/h7-final-20261214/eda-inventories.json")
    parser.add_argument("--data-cache", type=Path, default=Path(r"G:\Мой диск\PrivacyGuard\datasets\raw"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {
        "seed": SEED,
        "cap_train": build_cap_train(args.raw_root / "cap-us-court-train-20261214", args.out, per_volume=15),
        "cuad": build_cuad(args.raw_root / "cuad-v1-20261214/data.zip", args.out, train_limit=140, confirm_limit=20),
        "enron": build_enron(args.raw_root / "enron-email-20261214/train-00000.parquet", args.out, train_limit=160, confirm_limit=24),
        "kk_complete_train": build_kk_complete_train(args.data_cache, args.out, limit=200),
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
