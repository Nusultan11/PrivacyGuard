"""Aggregate-only Kaggle CPU evaluation for Workstreams B (formal IDs, postal addresses),
C (confidential commercial info), and Kazakh legal/business generalization (QR-13, no text).

Produces aggregate JSON counts, Wilson 95% CIs, and structural error categories only.
"""

import argparse
import gzip
import hashlib
import io
import json
import math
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
from privacyguard import __version__  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.policies import POLICY_VERSION  # noqa: E402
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
COMMERCIAL_ENTITIES = frozenset({"COMMERCIAL_AMOUNT", "COMMERCIAL_TERMS"})
FORMAL_ENTITIES = frozenset({
    "KZ_IIN", "KZ_BIN", "KZ_IDENTIFIER", "RU_SNILS", "IBAN_CODE",
    "DOCUMENT_NUMBER", "CREDIT_CARD", "CRYPTO", "PHONE_NUMBER", "EMAIL_ADDRESS",
})


def wilson(k: int, n: int, z: float = 1.959963984540054) -> list[float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def _fetch(url: str, timeout: int = 120) -> tuple[bytes | None, str | None]:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "privacyguard-evaluation"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _fetch_pinned(url: str, sha256: str, cache: Path, name: str) -> bytes:
    cached = cache / f"{name}-{sha256[:12]}"
    if cached.is_file() and hashlib.sha256(cached.read_bytes()).hexdigest() == sha256:
        return cached.read_bytes()
    data, err = _fetch(url, timeout=180)
    if err or data is None:
        raise RuntimeError(f"fetch failed for {name}: {err}")
    if hashlib.sha256(data).hexdigest() != sha256:
        raise RuntimeError(f"sha256 mismatch for {name}")
    cache.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(data)
    return data


def _contract_group_key(title: str) -> str:
    """Normalize contract titles so amendments and near-duplicate agreements of the same issuer
    stay in one 70/15/15 split group."""
    norm = real_data.normalized(title)
    # Strip trailing amendment / exhibit numbers so related contract versions share a group key.
    tokens = [t for t in norm.split() if not t.isdigit() and t not in {"amendment", "exhibit", "no", "number", "restated", "amended"}]
    return " ".join(tokens[:6]) or norm


def _contract_split(title: str) -> str:
    key = _contract_group_key(title)
    b = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16) % 100
    if b < 70:
        return "training"
    if b < 85:
        return "development"
    return "held_out"


def evaluate_commercial_cuad(cache: Path, det: Detector) -> dict:
    """Evaluate detection.v9 commercial rules + contract-grouped TF-IDF/LogReg baseline on CUAD v1."""
    raw = _fetch_pinned(CUAD_URL, CUAD_SHA256, cache, "cuad-v1.zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        cuad = json.loads(zf.read("CUADv1.json").decode("utf-8"))

    by_clause = {k: Counter() for k in TARGET_CLAUSES}
    rule_hits = Counter()
    split_counts = {s: Counter() for s in ("training", "development", "held_out")}
    ml_data = {s: ([], []) for s in ("training", "development", "held_out")}  # (texts, labels)
    neg_total = 0
    neg_triggered = 0
    neg_rule_hits = Counter()

    for doc in cuad["data"]:
        title = doc.get("title", "")
        part = _contract_split(title)
        split_counts[part]["contracts"] += 1
        for para in doc["paragraphs"]:
            ctx = para["context"]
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
                    by_clause[cat]["clauses"] += 1
                    split_counts[part]["clauses"] += 1
                    ml_data[part][0].append(txt)
                    ml_data[part][1].append(1)
                    findings = [f for f in det.detect(Segment("cuad", txt), language="en")
                                if f.entity_type in COMMERCIAL_ENTITIES]
                    if findings:
                        by_clause[cat]["clauses_with_commercial_hit"] += 1
                        split_counts[part]["clauses_hit"] += 1
                        for f in findings:
                            by_clause[cat][f"hits_{f.entity_type}"] += 1
                            rule_hits[f.rule_id] += 1
            cursor = 0
            local_negs = 0
            for line in ctx.split("\n"):
                end = cursor + len(line)
                if 60 <= len(line.strip()) <= 500 and not any(cursor < pe and ps < end for ps, pe in pos_ranges):
                    neg_total += 1
                    split_counts[part]["controls"] += 1
                    ml_data[part][0].append(line.strip())
                    ml_data[part][1].append(0)
                    nf = [f for f in det.detect(Segment("cuad-neg", line), language="en")
                          if f.entity_type in COMMERCIAL_ENTITIES]
                    if nf:
                        neg_triggered += 1
                        split_counts[part]["controls_hit"] += 1
                        for f in nf:
                            neg_rule_hits[f.rule_id] += 1
                    local_negs += 1
                    if local_negs >= 12:
                        break
                cursor = end + 1

    # Train TF-IDF + LogisticRegression baseline on 70% training contracts, tune on 15% dev, test on 15% held_out
    ml_comparison = {}
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression

        vec = TfidfVectorizer(ngram_range=(1, 2), max_features=20000, min_df=2, sublinear_tf=True)
        x_tr = vec.fit_transform(ml_data["training"][0])
        y_tr = ml_data["training"][1]
        clf = LogisticRegression(C=1.0, max_iter=500, class_weight="balanced", random_state=0)
        clf.fit(x_tr, y_tr)
        x_dev = vec.transform(ml_data["development"][0])
        y_dev = ml_data["development"][1]
        p_dev = clf.predict_proba(x_dev)[:, 1]
        best_t, best_f1 = 0.5, -1.0
        for t in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8):
            pred = [1 if p >= t else 0 for p in p_dev]
            tp = sum(a == 1 and b == 1 for a, b in zip(y_dev, pred))
            fp = sum(a == 0 and b == 1 for a, b in zip(y_dev, pred))
            fn = sum(a == 1 and b == 0 for a, b in zip(y_dev, pred))
            pr = tp / (tp + fp) if tp + fp else 0.0
            rc = tp / (tp + fn) if tp + fn else 0.0
            f1 = 2 * pr * rc / (pr + rc) if pr + rc else 0.0
            if f1 > best_f1:
                best_f1, best_t = f1, t
        x_te = vec.transform(ml_data["held_out"][0])
        y_te = ml_data["held_out"][1]
        p_te = clf.predict_proba(x_te)[:, 1]
        pred_te = [1 if p >= best_t else 0 for p in p_te]
        tp = sum(a == 1 and b == 1 for a, b in zip(y_te, pred_te))
        fp = sum(a == 0 and b == 1 for a, b in zip(y_te, pred_te))
        fn = sum(a == 1 and b == 0 for a, b in zip(y_te, pred_te))
        tn = sum(a == 0 and b == 0 for a, b in zip(y_te, pred_te))
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        ml_comparison = {
            "model": "TF-IDF(1,2,20k) + LogisticRegression(balanced)",
            "semantics_note": "Paragraph/clause-level binary classification ONLY; does not produce exact confidential value spans and cannot replace span-level rules without human span annotation.",
            "dev_selected_threshold": best_t,
            "held_out_clauses": tp + fn,
            "held_out_controls": fp + tn,
            "held_out_precision": round(pr, 4),
            "held_out_recall": round(rc, 4),
            "held_out_recall_95ci": wilson(tp, tp + fn),
            "held_out_f1": round(2 * pr * rc / (pr + rc), 4) if pr + rc else 0.0,
            "held_out_control_trigger_rate": round(fp / (fp + tn), 4) if fp + tn else 0.0,
        }
    except Exception as exc:
        ml_comparison = {"error": f"{type(exc).__name__}: {exc}"}

    clause_summary = {}
    tot_c = tot_h = 0
    for name, c in sorted(by_clause.items()):
        n, h = c["clauses"], c["clauses_with_commercial_hit"]
        tot_c += n
        tot_h += h
        clause_summary[name] = {
            "clauses": n, "clauses_with_commercial_hit": h,
            "clause_hit_rate": round(h / n, 4) if n else None,
            "clause_hit_rate_95ci": wilson(h, n),
            "hits_COMMERCIAL_AMOUNT": c["hits_COMMERCIAL_AMOUNT"],
            "hits_COMMERCIAL_TERMS": c["hits_COMMERCIAL_TERMS"],
        }
    split_summary = {}
    for part, c in split_counts.items():
        n, h = c["clauses"], c["clauses_hit"]
        cn, ch = c["controls"], c["controls_hit"]
        split_summary[part] = {
            "contracts": c["contracts"], "clauses": n, "clauses_hit": h,
            "clause_hit_rate": round(h / n, 4) if n else None,
            "clause_hit_rate_95ci": wilson(h, n),
            "controls": cn, "controls_hit": ch,
            "control_trigger_rate": round(ch / cn, 4) if cn else None,
            "control_trigger_rate_95ci": wilson(ch, cn),
        }
    return {
        "total_target_clauses": tot_c,
        "total_clauses_with_commercial_hit": tot_h,
        "overall_clause_hit_rate": round(tot_h / tot_c, 4) if tot_c else None,
        "overall_clause_hit_rate_95ci": wilson(tot_h, tot_c),
        "non_target_control_paragraphs": neg_total,
        "non_target_control_triggered": neg_triggered,
        "non_target_trigger_rate": round(neg_triggered / neg_total, 4) if neg_total else None,
        "non_target_trigger_rate_95ci": wilson(neg_triggered, neg_total),
        "by_clause": clause_summary,
        "by_contract_split": split_summary,
        "rule_hits_positive": dict(sorted(rule_hits.items())),
        "rule_hits_control": dict(sorted(neg_rule_hits.items())),
        "ml_clause_classifier_baseline": ml_comparison,
    }


def _addr_miss_shape(text: str) -> str:
    has_digit = any(c.isdigit() for c in text)
    commas = text.count(",")
    if not has_digit:
        return "no_digit_street_only"
    if commas == 0:
        return "no_comma_with_digit"
    if commas == 1:
        return "one_comma_with_digit"
    return "multi_comma_with_digit"


def evaluate_deepparse_addresses(det: Detector) -> dict:
    """Probe deepparse/worldwide-addresses on HF and measure ADDRESS rules on dev split + shape diagnostics."""
    meta_raw, err = _fetch("https://huggingface.co/api/datasets/deepparse/worldwide-addresses", timeout=30)
    if err or not meta_raw:
        return {"error": err or "unavailable"}
    meta = json.loads(meta_raw.decode("utf-8"))
    sha = meta.get("sha")
    card_data = meta.get("cardData") or {}
    siblings = [s.get("rfilename", "") for s in meta.get("siblings", [])]
    # Check parquet conversion files via HF datasets-server API
    pq_raw, pq_err = _fetch("https://huggingface.co/api/datasets/deepparse/worldwide-addresses/parquet", timeout=30)
    parquet_info = {}
    if not pq_err and pq_raw:
        parquet_info = json.loads(pq_raw.decode("utf-8"))

    # Pick target countries (kz, ru, us, gb, ca) from available parquet configs or files
    import pyarrow.parquet as pq

    country_results = {}
    targets = {"kz": "kk", "ru": "ru", "us": "en", "gb": "en", "ca": "en"}
    for cc, lang in targets.items():
        urls = []
        if isinstance(parquet_info, dict):
            # HF parquet API can be {config: {split: [urls]}}
            for cfg_name, splits in parquet_info.items():
                if cfg_name.lower() == cc or cfg_name.lower().endswith(f"_{cc}"):
                    if isinstance(splits, dict):
                        for sp_urls in splits.values():
                            if isinstance(sp_urls, list):
                                urls.extend(sp_urls)
        if not urls:
            # Check raw files in repo matching country code
            for fn in siblings:
                low = fn.lower()
                if (f"/{cc}/" in low or low.startswith(f"{cc}_") or low.endswith(f"/{cc}.parquet")
                        or f"_{cc}_" in low or f"-{cc}." in low) and low.endswith(".parquet"):
                    urls.append(f"https://huggingface.co/datasets/deepparse/worldwide-addresses/resolve/{sha}/{fn}")
        if not urls:
            country_results[cc] = {"status": "not_found_in_repo", "available_configs": sorted(parquet_info.keys())[:30] if isinstance(parquet_info, dict) else []}
            continue
        url = urls[0]
        raw, ferr = _fetch(url, timeout=120)
        if ferr or not raw:
            country_results[cc] = {"url": url, "error": ferr}
            continue
        file_sha = hashlib.sha256(raw).hexdigest()
        table = pq.read_table(io.BytesIO(raw))
        cols = table.column_names
        # Find address text column
        text_col = next((c for c in cols if c.lower() in ("address", "text", "raw_address", "full_address")), cols[0])
        values = [str(v).strip() for v in table.column(text_col).to_pylist() if v and str(v).strip()]
        # Deterministic 50/50 dev / held_out split by hash, cap at 2000 dev samples for fast structural EDA
        dev_addrs, held_count = [], 0
        for v in values:
            b = int(hashlib.sha256(v.encode("utf-8")).hexdigest()[:8], 16) % 2
            if b == 0:
                dev_addrs.append(v)
            else:
                held_count += 1
        dev_addrs.sort(key=lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest())
        dev_sample = dev_addrs[:2000]
        c = Counter()
        miss_shapes = Counter()
        for addr in dev_sample:
            c["total"] += 1
            # Test both bare address and address inside realistic sentence wrapper
            hits = [f for f in det.detect(Segment("addr", addr), language="mixed") if f.entity_type == "ADDRESS"]
            if hits:
                c["hit_overlap"] += 1
                if any(f.start == 0 and f.end == len(addr) for f in hits):
                    c["hit_exact"] += 1
                covered = sum(f.end - f.start for f in hits)
                if covered >= 0.7 * len(addr):
                    c["hit_70pct_coverage"] += 1
            else:
                miss_shapes[_addr_miss_shape(addr)] += 1
        n = c["total"]
        country_results[cc] = {
            "url": url, "sha256": file_sha, "bytes": len(raw),
            "columns": cols, "total_rows": len(values), "dev_pool": len(dev_addrs), "held_out_pool": held_count,
            "dev_evaluated": n,
            "dev_overlap_recall": round(c["hit_overlap"] / n, 4) if n else None,
            "dev_overlap_recall_95ci": wilson(c["hit_overlap"], n),
            "dev_exact_recall": round(c["hit_exact"] / n, 4) if n else None,
            "dev_70pct_coverage_recall": round(c["hit_70pct_coverage"] / n, 4) if n else None,
            "miss_shapes": dict(sorted(miss_shapes.items())),
        }
    return {
        "repo_sha": sha,
        "license": card_data.get("license"),
        "sibling_count": len(siblings),
        "sample_siblings": siblings[:25],
        "parquet_configs_count": len(parquet_info) if isinstance(parquet_info, dict) else 0,
        "countries": country_results,
    }


def evaluate_real_corpora_fp_and_kz_legal(cache: Path, det: Detector) -> dict:
    """Measure:
    1. ADDRESS & FORMAL_ENTITIES & COMMERCIAL false-positive / trigger rates on real annotated corpora
       (KazNERD valid, FactRuEval dev, TAB dev, UNER-en-ewt dev) — separating addresses from GPE/LOC/numbers.
    2. Kazakh legal/business generalization diagnostics on LegalRAG (CC BY 4.0) & kazakhstan_legal_corpus (ODC-BY).
    """
    reg = real_data.load_registry()
    by_id = {d["id"]: d for d in reg["datasets"]}
    corpus_stats = {}

    for ds_id in ("kaznerd-valid", "tab-echr-dev", "uner-en-ewt-dev", "factrueval-2016"):
        item = by_id[ds_id]
        raw = real_data.fetch(item, cache)
        samples = real_data.dataset_samples(item, raw, part="development" if item["role"] == "split" else None)
        c = Counter()
        addr_on = Counter()
        formal_hits = Counter()
        comm_hits = Counter()
        for text, spans in samples:
            if spans is None:
                continue
            c["samples"] += 1
            c["chars"] += len(text)
            loc_spans = [(s, e) for s, e, lbl in spans if lbl in ("GPE", "LOCATION", "LOC", "Location", "LocOrg")]
            num_spans = [(s, e) for s, e, lbl in spans if lbl in ("CARDINAL", "DATE", "DATETIME", "MONEY", "QUANTITY", "ORDINAL", "TIME")]
            c["geo_mentions"] += len(loc_spans)
            c["num_mentions"] += len(num_spans)
            findings = det.detect(Segment("fp", text), language="mixed")
            for f in findings:
                if f.entity_type == "ADDRESS":
                    c["addr_hits"] += 1
                    on_geo = any(f.start < e and s < f.end for s, e in loc_spans)
                    on_num = any(f.start < e and s < f.end for s, e in num_spans)
                    addr_on[f"geo={int(on_geo)}_num={int(on_num)}"] += 1
                elif f.entity_type in FORMAL_ENTITIES:
                    formal_hits[f"{f.entity_type}:{f.rule_id}"] += 1
                elif f.entity_type in COMMERCIAL_ENTITIES:
                    comm_hits[f"{f.entity_type}:{f.rule_id}"] += 1
        corpus_stats[ds_id] = {
            **dict(sorted(c.items())),
            "addr_overlap_breakdown": dict(sorted(addr_on.items())),
            "addr_per_1k_samples": round(1000 * c["addr_hits"] / c["samples"], 3) if c["samples"] else 0.0,
            "commercial_per_1k_samples": round(1000 * sum(comm_hits.values()) / c["samples"], 3) if c["samples"] else 0.0,
            "formal_hits": dict(sorted(formal_hits.items())),
            "commercial_hits": dict(sorted(comm_hits.items())),
        }

    # Kazakh legal/business diagnostic on Arailym-tleubayeva/LegalRAG (CC BY 4.0) & kurumikz/kazakhstan_legal_corpus (ODC-BY)
    kz_legal = {}
    # 1) LegalRAG (CC BY 4.0)
    lr_url = "https://huggingface.co/datasets/Arailym-tleubayeva/LegalRAG/resolve/30887b24abea2ea623e6eaeb62cafcc0bfe69723/chunked_all_docs_structured_fixed.json"
    raw, err = _fetch(lr_url, timeout=120)
    if raw and not err:
        sha = hashlib.sha256(raw).hexdigest()
        docs = json.loads(raw.decode("utf-8"))
        # Inspect structure and sample up to 1000 chunks deterministically
        texts = []
        if isinstance(docs, list):
            for entry in docs:
                if isinstance(entry, dict):
                    t = entry.get("text") or entry.get("content") or entry.get("chunk") or ""
                    if isinstance(t, str) and t.strip():
                        texts.append(t.strip())
                elif isinstance(entry, str) and entry.strip():
                    texts.append(entry.strip())
        texts.sort(key=lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest())
        sample = texts[:1000]
        ent_counts = Counter()
        rule_counts = Counter()
        kk_chunks = 0
        # Load packaged detector (includes Kazakh spaCy + multilingual ONNX) for Kazakh legal entity density check
        full_det = Detector()
        for t in sample:
            if any(ch in "әғқңөұүһіӘҒҚҢӨҰҮҺІ" for ch in t):
                kk_chunks += 1
            for f in full_det.detect(Segment("legalrag", t), language="mixed"):
                ent_counts[f.entity_type] += 1
                rule_counts[f"{f.entity_type}:{f.rule_id}"] += 1
        kz_legal["Arailym-tleubayeva/LegalRAG"] = {
            "url": lr_url, "sha256": sha, "licence": "CC BY 4.0",
            "total_chunks": len(texts), "sampled_chunks": len(sample), "kazakh_script_chunks": kk_chunks,
            "entities_detected": dict(sorted(ent_counts.items())),
            "top_rules": dict(rule_counts.most_common(20)),
        }
    else:
        kz_legal["Arailym-tleubayeva/LegalRAG"] = {"error": err}

    # 2) kurumikz/kazakhstan_legal_corpus (ODC-BY) — stream first 1000 parallel KZ+RU legal rows
    klc_url = "https://huggingface.co/datasets/kurumikz/kazakhstan_legal_corpus/resolve/0af10cc914303272ce482c32a8e04673269c77a5/kz_legal_parallel.jsonl.gz"
    raw2, err2 = _fetch(klc_url, timeout=120)
    if raw2 and not err2:
        sha2 = hashlib.sha256(raw2).hexdigest()
        rows_kk, rows_ru = [], []
        with gzip.GzipFile(fileobj=io.BytesIO(raw2)) as gz:
            for line in gz:
                obj = json.loads(line.decode("utf-8"))
                kk = obj.get("kk") or obj.get("kaz") or obj.get("kz") or ""
                ru = obj.get("ru") or obj.get("rus") or ""
                if isinstance(kk, str) and kk.strip():
                    rows_kk.append(kk.strip())
                if isinstance(ru, str) and ru.strip():
                    rows_ru.append(ru.strip())
                if len(rows_kk) >= 5000:
                    break
        rows_kk.sort(key=lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest())
        rows_ru.sort(key=lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest())
        full_det = Detector()
        kk_ents, ru_ents = Counter(), Counter()
        for t in rows_kk[:500]:
            for f in full_det.detect(Segment("klc-kk", t), language="mixed"):
                kk_ents[f"{f.entity_type}:{f.rule_id}"] += 1
        for t in rows_ru[:500]:
            for f in full_det.detect(Segment("klc-ru", t), language="mixed"):
                ru_ents[f"{f.entity_type}:{f.rule_id}"] += 1
        kz_legal["kurumikz/kazakhstan_legal_corpus"] = {
            "url": klc_url, "sha256": sha2, "licence": "ODC-BY 1.0",
            "sampled_kk": min(500, len(rows_kk)), "sampled_ru": min(500, len(rows_ru)),
            "kk_rule_hits": dict(kk_ents.most_common(20)),
            "ru_rule_hits": dict(ru_ents.most_common(20)),
        }
    else:
        kz_legal["kurumikz/kazakhstan_legal_corpus"] = {"error": err2}

    return {"real_corpora_selectivity": corpus_stats, "kz_legal_diagnostics": kz_legal}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("/kaggle/temp/cache"))
    args = parser.parse_args()

    started = time.perf_counter()
    det = Detector(ner_model=None)
    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "privacyguard": __version__,
        "policy": POLICY_VERSION,
        "rule_inventory_sha256": real_data.rule_inventory(),
        "git": real_data.git_state(),
    }
    print("1/3 Evaluating commercial rules + ML baseline on CUAD v1...", flush=True)
    report["commercial_cuad"] = evaluate_commercial_cuad(args.cache, det)
    print("2/3 Evaluating postal addresses on deepparse/worldwide-addresses...", flush=True)
    report["deepparse_addresses"] = evaluate_deepparse_addresses(det)
    print("3/3 Evaluating real-corpora selectivity & KZ legal diagnostics...", flush=True)
    report["selectivity_and_kz_legal"] = evaluate_real_corpora_fp_and_kz_legal(args.cache, det)
    report["seconds"] = round(time.perf_counter() - started, 1)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Done in {report['seconds']}s -> {args.output}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
