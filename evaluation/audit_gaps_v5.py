"""Aggregate-only diagnostic on Kaggle CPU for PrivacyGuard 1.6 gaps (QR-13, no text emitted).

Measures strictly on development corpora and public candidate metadata:
1. Per-rule_id precision & FP breakdown of deterministic prose rules on v4 development.jsonl.
2. Fine-grained threshold sweep of e5-small-l6-v4 ORGANIZATION logits on development.jsonl.
3. KazNERD 25-class & TAB non-PER/ORG entity inventories (CONTACT, CODE, MONEY, etc.).
4. CUAD v1 commercial clause linguistic structure breakdown (2,651 target vs 5,402 control).
5. Candidate public dataset pinning probes (CrossNER, deepparse-address-data, KZ legal corpora).
"""

import argparse
import hashlib
import io
import json
import re
import sys
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import real_data  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.detection_ner import OnnxNerModel, model_digest  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402

CUAD_URL = "https://raw.githubusercontent.com/The-Atticus-Project/cuad/67faa0e6023b04fcaae6cc09497ab00e5d63a2a2/data.zip"
CUAD_SHA256 = "f8161d18bea4e9c05e78fa6dda61c19c846fb8087ea969c172753bc2f45b999a"
TARGET_CLAUSES = (
    "Cap On Liability",
    "Exclusivity",
    "Liquidated Damages",
    "Minimum Commitment",
    "Non-Compete",
    "No-Solicit Of Customers",
    "No-Solicit Of Employees",
    "Price Restrictions",
    "Revenue/Profit Sharing",
    "Volume Restriction",
)


def _fetch_url(url: str, timeout: int = 60) -> tuple[bytes | None, str | None]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "privacyguard-evaluation"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def audit_prose_rules_dev(corpus_dir: Path) -> dict:
    """Per-rule_id TP/FP counts of rules-only Detector on development.jsonl (no test data)."""
    det = Detector(ner_model=None)
    by_rule = defaultdict(lambda: Counter())
    by_ds_rule = defaultdict(lambda: defaultdict(Counter))
    with open(corpus_dir / "development.jsonl", encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    for row in rows:
        ds = row["dataset"]
        text = row["text"]
        spans = [tuple(s) for s in row["spans"]]
        findings = det.detect(Segment("dev", text), language="mixed")
        for f in findings:
            if f.entity_type not in ("PERSON", "ORGANIZATION"):
                continue
            rid = f.rule_id
            same = any(f.start < e and s < f.end and lbl == f.entity_type for s, e, lbl in spans)
            other = sorted({lbl for s, e, lbl in spans if f.start < e and s < f.end and lbl != f.entity_type})
            for bucket in (by_rule[rid], by_ds_rule[ds][rid]):
                bucket["total"] += 1
                if same:
                    bucket["tp"] += 1
                else:
                    bucket["fp"] += 1
                    bucket[f"fp_on_{'+'.join(other) or 'nothing'}"] += 1
    out = {}
    for rid, c in sorted(by_rule.items()):
        out[rid] = {
            **dict(sorted(c.items())),
            "precision": round(c["tp"] / c["total"], 4) if c["total"] else None,
        }
    ds_out = {
        ds: {
            rid: {**dict(sorted(c.items())), "precision": round(c["tp"] / c["total"], 4) if c["total"] else None}
            for rid, c in sorted(rmap.items())
            if c["fp"] > 0
        }
        for ds, rmap in sorted(by_ds_rule.items())
    }
    return {"by_rule": out, "fp_by_dataset_rule": ds_out}


def audit_v4_org_sweep(corpus_dir: Path, model_dir: Path) -> dict:
    """Threshold sweep of e5-small-l6-v4 ORGANIZATION predictions on development.jsonl."""
    digest = model_digest(model_dir)
    model = OnnxNerModel(
        model_dir, digest, labels={"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"},
        scope="all", threshold=0.0, threads=4, workers=1,
    )
    with open(corpus_dir / "development.jsonl", encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    texts = [r["text"] for r in rows]
    preds = model.predict(texts)
    thresholds = (0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.88, 0.90, 0.92, 0.94, 0.95)
    sweep = {}
    for t in thresholds:
        by_ds = defaultdict(Counter)
        for row, mentions in zip(rows, preds):
            ds = row["dataset"]
            gold = [(s, e) for s, e, lbl in row["spans"] if lbl == "ORGANIZATION"]
            pred = [(s, e) for s, e, lbl, sc in mentions if lbl == "ORGANIZATION" and sc >= t]
            c = by_ds[ds]
            c["gold"] += len(gold)
            c["pred"] += len(pred)
            c["tp_gold"] += sum(any(ps < e and s < pe for ps, pe in pred) for s, e in gold)
            c["tp_pred"] += sum(any(ps < e and s < pe for s, e in gold) for ps, pe in pred)
            c["exact"] += len(set(gold) & set(pred))
        sweep[str(t)] = {}
        for ds, c in sorted(by_ds.items()):
            p = c["tp_pred"] / c["pred"] if c["pred"] else None
            r = c["tp_gold"] / c["gold"] if c["gold"] else None
            f1 = 2 * p * r / (p + r) if p and r else 0.0
            sweep[str(t)][ds] = {
                "gold": c["gold"], "pred": c["pred"],
                "P": round(p, 4) if p is not None else None,
                "R": round(r, 4) if r is not None else None,
                "F1": round(f1, 4),
                "exact_P": round(c["exact"] / c["pred"], 4) if c["pred"] else None,
            }
    # Also check isolated Russian/English common accounting/table headers that triggered false positives
    probe_words = [
        "Итого", "Всего", "Сумма", "Договор", "Закон", "Дата", "Номер", "ФИО", "Телефон",
        "Адрес", "Компания", "Примечание", "Отчёт", "Total", "Summary", "Invoice", "Amount",
        "Жалпы", "Барлығы", "Сомасы", "Қорытынды",
    ]
    probe_preds = model.predict(probe_words)
    header_fps = {}
    for w, ms in zip(probe_words, probe_preds):
        if ms:
            header_fps[w] = [(lbl, round(sc, 4)) for _, _, lbl, sc in ms]
    return {"org_threshold_sweep_ner_only": sweep, "isolated_header_word_scores": header_fps}


def audit_existing_extra_labels(cache: Path) -> dict:
    """Count all raw entity types in KazNERD and TAB (dev/train only for inspection, counts only)."""
    reg = real_data.load_registry()
    by_id = {d["id"]: d for d in reg["datasets"]}
    out = {}
    for ds_id in ("kaznerd-valid", "kaznerd-train", "tab-echr-dev", "tab-echr-train"):
        item = by_id[ds_id]
        raw = real_data.fetch(item, cache)
        counts = Counter()
        contact_sub = Counter()
        code_sub = Counter()
        det = Detector(ner_model=None)
        if item["format"] == "kaznerd":
            for text, spans in real_data.parse_kaznerd(raw):
                if not spans:
                    continue
                for s, e, lbl in spans:
                    counts[lbl] += 1
                    if lbl == "CONTACT":
                        val = text[s:e]
                        if "@" in val:
                            contact_sub["has_at_email"] += 1
                        elif "http" in val.lower() or "www." in val.lower() or ".kz" in val.lower() or ".com" in val.lower():
                            contact_sub["looks_url_domain"] += 1
                        elif sum(ch.isdigit() for ch in val) >= 6:
                            contact_sub["has_6plus_digits"] += 1
                        else:
                            contact_sub["other_contact"] += 1
                        # Check if deterministic rules hit this CONTACT span
                        hits = [f.entity_type for f in det.detect(Segment("k", text), language="mixed") if f.start < e and s < f.end]
                        if hits:
                            contact_sub[f"det_hit_{hits[0]}"] += 1
                        else:
                            contact_sub["det_miss"] += 1
        elif item["format"] == "tab":
            for text, spans in real_data.parse_tab(raw):
                if not spans:
                    continue
                for s, e, lbl in spans:
                    counts[lbl] += 1
                    if lbl == "CODE":
                        val = text[s:e]
                        if "/" in val:
                            code_sub["has_slash_case_no"] += 1
                        elif re.fullmatch(r"[0-9\s-]{6,}", val):
                            code_sub["digits_only"] += 1
                        else:
                            code_sub["alphanumeric"] += 1
        out[ds_id] = {"labels": dict(sorted(counts.items()))}
        if contact_sub:
            out[ds_id]["contact_breakdown"] = dict(sorted(contact_sub.items()))
        if code_sub:
            out[ds_id]["code_breakdown"] = dict(sorted(code_sub.items()))
    return out


def audit_cuad_structure(cache: Path) -> dict:
    """Aggregate linguistic feature breakdown of CUAD v1 commercial clauses vs non-target controls."""
    cached = cache / f"cuad-v1-{CUAD_SHA256[:12]}.zip"
    if cached.is_file() and hashlib.sha256(cached.read_bytes()).hexdigest() == CUAD_SHA256:
        raw = cached.read_bytes()
    else:
        raw, err = _fetch_url(CUAD_URL, timeout=120)
        if err or raw is None or hashlib.sha256(raw).hexdigest() != CUAD_SHA256:
            return {"error": err or "sha_mismatch"}
        cache.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        cuad = json.loads(zf.read("CUADv1.json").decode("utf-8"))

    # Feature probes (aggregate counts only)
    feats = {
        "has_currency_or_dollar": re.compile(r"(?:\$|USD|EUR|GBP|dollars?\b|cents?\b|euros?\b)", re.I),
        "has_percent": re.compile(r"(?:[0-9]+(?:\.[0-9]+)?\s*%|percent\b|percentage\b)", re.I),
        "has_duration": re.compile(r"\b(?:[0-9]+|one|two|three|four|five|six|seven|eight|nine|ten|twelve|eighteen|twenty-?four|thirty|sixty|ninety)\s*(?:\([0-9]+\)\s*)?(?:days?|weeks?|months?|years?)\b", re.I),
        "has_number": re.compile(r"\b[0-9][0-9,.\s]*\b"),
        "kw_liability_cap": re.compile(r"\b(?:aggregate liability|total liability|maximum liability|liability .{0,40}exceed|exceed .{0,40}(?:fees|amount|sum|paid)|cap(?:ped)? (?:at|on liability)|limit(?:ed)? to .{0,40}(?:fees|amount|dollars|\$))\b", re.I),
        "kw_exclusive": re.compile(r"\b(?:exclusiv(?:e|ely|ity)|sole (?:and exclusive )?(?:right|distributor|supplier|provider|licensee|agent))\b", re.I),
        "kw_non_compete": re.compile(r"\b(?:non-?compet|not .{0,40}compet(?:e|ing)|competing (?:business|product|service)|directly or indirectly .{0,40}(?:engage|compete|participate))\b", re.I),
        "kw_no_solicit": re.compile(r"\b(?:non-?solicit|not .{0,40}solicit|hire|recruit|induce .{0,40}(?:employee|personnel|customer|client))\b", re.I),
        "kw_min_commit_vol": re.compile(r"\b(?:minimum (?:annual |quarterly |monthly )?(?:purchase|order|commitment|volume|quantity|guarantee|royalty|fee|spend)|at least [0-9$]|not less than [0-9$]|purchase .{0,30}minimum)\b", re.I),
        "kw_price_restrict": re.compile(r"\b(?:most favored|MFN|price .{0,30}(?:increase|adjust|cap|exceed|lower|favorable|discount)|lowest price|best price|pricing .{0,30}restrict)\b", re.I),
        "kw_rev_profit_share": re.compile(r"\b(?:royalt(?:y|ies)|revenue[- ]shar|profit[- ]shar|net (?:sales|revenues?|profits?|receipts?)|gross (?:sales|revenues?|profits?|receipts?)|commission|share of .{0,30}(?:revenue|profit|sales|proceeds))\b", re.I),
        "kw_liquidated_damages": re.compile(r"\b(?:liquidated damages|agreed damages|penalty|late fee|default interest|per diem|for each day of delay)\b", re.I),
        "has_us_address_cue": re.compile(r"\b[0-9]{1,5}\s+[A-Z][A-Za-z0-9.\s]{2,35}\s+(?:Street|St\.|Avenue|Ave\.|Road|Rd\.|Boulevard|Blvd\.|Drive|Dr\.|Suite|Ste\.|Floor|Parkway|Way|Plaza|Lane)\b"),
        "has_email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "has_phone": re.compile(r"(?:\+?1[-.\s]?)?\(?[0-9]{3}\)?[-.\s][0-9]{3}[-.\s][0-9]{4}\b"),
    }

    by_clause = {k: Counter() for k in TARGET_CLAUSES}
    ctrl = Counter()
    doc_contacts = Counter()
    det = Detector(ner_model=None)

    for doc in cuad["data"]:
        for para in doc["paragraphs"]:
            ctx = para["context"]
            # Count real addresses/emails/phones across CUAD contracts
            if feats["has_us_address_cue"].search(ctx):
                doc_contacts["contracts_with_address_cue"] += 1
            if feats["has_email"].search(ctx):
                doc_contacts["contracts_with_email"] += 1
            if feats["has_phone"].search(ctx):
                doc_contacts["contracts_with_phone"] += 1
            pos_ranges = []
            for qa in para["qas"]:
                q = qa["question"]
                if '"' not in q:
                    continue
                cat = q.split('"')[1]
                if cat not in by_clause:
                    continue
                for ans in qa.get("answers", ()):
                    txt = (ans.get("text") or "").strip()
                    if not txt:
                        continue
                    s = ans.get("answer_start", 0)
                    pos_ranges.append((s, s + len(txt)))
                    c = by_clause[cat]
                    c["clauses"] += 1
                    c["len_sum"] += len(txt)
                    matched_any_kw = False
                    for fname, pat in feats.items():
                        if pat.search(txt):
                            c[fname] += 1
                            if fname.startswith("kw_"):
                                matched_any_kw = True
                    if matched_any_kw:
                        c["any_commercial_kw"] += 1
                    if matched_any_kw and (feats["has_currency_or_dollar"].search(txt) or feats["has_percent"].search(txt) or feats["has_duration"].search(txt)):
                        c["kw_plus_quantitative"] += 1
            cursor = 0
            for line in ctx.split("\n"):
                end = cursor + len(line)
                if 60 <= len(line.strip()) <= 500 and not any(cursor < pe and ps < end for ps, pe in pos_ranges):
                    ctrl["paragraphs"] += 1
                    matched_any_kw = False
                    for fname, pat in feats.items():
                        if pat.search(line):
                            ctrl[fname] += 1
                            if fname.startswith("kw_"):
                                matched_any_kw = True
                    if matched_any_kw:
                        ctrl["any_commercial_kw"] += 1
                    if matched_any_kw and (feats["has_currency_or_dollar"].search(line) or feats["has_percent"].search(line) or feats["has_duration"].search(line)):
                        ctrl["kw_plus_quantitative"] += 1
                    if ctrl["paragraphs"] >= 5000:
                        break
                cursor = end + 1

    # Quick detector hit count on CUAD contracts for ADDRESS/PHONE/EMAIL
    det_hits = Counter()
    for doc in cuad["data"][:50]:
        for para in doc["paragraphs"]:
            for f in det.detect(Segment("c", para["context"][:20000]), language="en"):
                if f.entity_type in ("ADDRESS", "PHONE_NUMBER", "EMAIL_ADDRESS", "IBAN_CODE", "CREDIT_CARD"):
                    det_hits[f.entity_type] += 1

    return {
        "by_clause": {k: dict(sorted(v.items())) for k, v in sorted(by_clause.items())},
        "control": dict(sorted(ctrl.items())),
        "doc_contacts": dict(sorted(doc_contacts.items())),
        "det_hits_first_50_contracts": dict(sorted(det_hits.items())),
    }


def probe_candidate_datasets() -> dict:
    """Fetch public metadata, SHA-256s, and aggregate counts for candidate datasets (no text saved)."""
    out = {}

    # 1. CrossNER remaining domains (MIT, zliucr/CrossNER commit 2e7ba2a7798c961e3f29fbc51252c5a8d40224bf)
    commit = "2e7ba2a7798c961e3f29fbc51252c5a8d40224bf"
    crossner = {}
    for domain in ("ai", "literature", "music", "politics", "science"):
        crossner[domain] = {}
        for split in ("train", "dev", "test"):
            url = f"https://raw.githubusercontent.com/zliucr/CrossNER/{commit}/ner_data/{domain}/{split}.txt"
            data, err = _fetch_url(url, timeout=30)
            if err or data is None:
                crossner[domain][split] = {"error": err}
                continue
            sha = hashlib.sha256(data).hexdigest()
            sents = 0
            lbls = Counter()
            in_sent = False
            for line in data.decode("utf-8", "replace").splitlines() + [""]:
                s = line.strip()
                if not s:
                    if in_sent:
                        sents += 1
                        in_sent = False
                else:
                    in_sent = True
                    parts = s.split()
                    if len(parts) >= 2 and parts[-1].startswith("B-"):
                        lbls[parts[-1][2:]] += 1
            crossner[domain][split] = {"url": url, "sha256": sha, "bytes": len(data), "sentences": sents, "b_tags": dict(sorted(lbls.items()))}
    out["crossner"] = crossner

    # 2. GRAAL-Research/deepparse-address-data (MIT) — inspect repo tree via GitHub API
    gh_data, err = _fetch_url("https://api.github.com/repos/GRAAL-Research/deepparse-address-data/commits/main", timeout=30)
    if gh_data:
        try:
            cinfo = json.loads(gh_data.decode("utf-8"))
            sha_commit = cinfo.get("sha")
            tree_data, err2 = _fetch_url(f"https://api.github.com/repos/GRAAL-Research/deepparse-address-data/git/trees/{sha_commit}?recursive=1", timeout=30)
            if tree_data:
                tree = json.loads(tree_data.decode("utf-8")).get("tree", [])
                interesting = [t["path"] for t in tree if any(k in t["path"].lower() for k in ("ru", "kz", "us", "gb", "uk", "ca", "license", "readme"))]
                out["deepparse_address_data"] = {"commit": sha_commit, "total_entries": len(tree), "sample_paths": interesting[:40]}
            else:
                out["deepparse_address_data"] = {"commit": sha_commit, "tree_error": err2}
        except Exception as exc:
            out["deepparse_address_data"] = {"error": repr(exc)}
    else:
        out["deepparse_address_data"] = {"error": err}

    # 3. HuggingFace public dataset metadata probes
    hf_candidates = [
        "kurumikz/kazakhstan_legal_corpus",
        "kz-transformers/multidomain-kazakh-dataset",
        "Arailym-tleubayeva/LegalRAG",
        "GRAAL-Research/worldwide-addresses",
        "universalner/universal_ner",
        "Legal-NLP-EkStep/legal_NER",
    ]
    hf_out = {}
    for repo in hf_candidates:
        data, err = _fetch_url(f"https://huggingface.co/api/datasets/{repo}", timeout=30)
        if err or not data:
            hf_out[repo] = {"error": err}
            continue
        info = json.loads(data.decode("utf-8"))
        siblings = [s.get("rfilename") for s in info.get("siblings", [])]
        hf_out[repo] = {
            "sha": info.get("sha"),
            "gated": info.get("gated"),
            "card_license": (info.get("cardData") or {}).get("license"),
            "tags": [t for t in info.get("tags", []) if t.startswith(("license:", "language:", "task_categories:"))][:15],
            "file_count": len(siblings),
            "sample_files": siblings[:15],
        }
    out["huggingface_candidates"] = hf_out
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("/kaggle/temp/cache"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    started = time.perf_counter()
    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "purpose": "Aggregate diagnostic of ORG rules, v4 ORG thresholds, KazNERD/TAB extra labels, CUAD structure, and candidate datasets (QR-13; no text).",
    }
    print("1/5 Auditing prose rules on dev...", flush=True)
    report["prose_rules_dev"] = audit_prose_rules_dev(args.corpus)
    print("2/5 Sweeping v4 ORGANIZATION thresholds on dev...", flush=True)
    report["v4_org_sweep"] = audit_v4_org_sweep(args.corpus, args.model)
    print("3/5 Auditing KazNERD & TAB extra entity classes...", flush=True)
    report["extra_labels"] = audit_existing_extra_labels(args.cache)
    print("4/5 Auditing CUAD v1 commercial clause structure...", flush=True)
    report["cuad_structure"] = audit_cuad_structure(args.cache)
    print("5/5 Probing candidate public datasets...", flush=True)
    report["candidate_datasets"] = probe_candidate_datasets()
    report["seconds"] = round(time.perf_counter() - started, 2)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Done in {report['seconds']} s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
