"""Run frozen synthetic controls and deduplicated third-party holdouts locally."""

import argparse
import json
import platform
import random
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from unicodedata import normalize

from privacyguard.detection import Detector
from privacyguard.policies import POLICY_VERSION, Channel, PolicyContext, PolicyEngine
from privacyguard.segments import Segment

from run_stage9 import Case, FORMAL, corpus, metrics
from run_stage9_external import SOURCES, evaluate, load_cases, mix


SEED = 1496233319
REPLICATES = 48
LANGUAGES = ("kk", "ru", "en", "mixed")
HOLDOUT = {
    "kaznerd": ("IOB2_test.txt", "IOB2_valid.txt",
                "29d584d1a0d9aca6d58b39eb8a93e154791d303ecff56ef93f12b3c889239bf1"),
    "hivetrace": ("domain-00000-of-00001.parquet", "entity-00000-of-00001.parquet",
                 "6e0c77d566c2f04e7213917b26f1038336e28fc006551fac7a7f44f7627d5f96"),
    "privacybench": ("daniel_lincoln_financial_group.jsonl", "isabella_chipotle.jsonl",
                    "6cb23493a26dcda01c480d883d8ab412e3fdee91e9b8e664f62e38231dd7e1f0"),
}
FRESH_SOURCES = {
    name: {**SOURCES[name], "url": SOURCES[name]["url"].replace(old, fresh), "sha256": digest}
    for name, (old, fresh, digest) in HOLDOUT.items()
}
CONTEXT = {
    "kk": ("Өтінімді тексеріңіз. ", "; мән салыстыру үшін берілді."),
    "ru": ("Для сверки записи указано: ", "; пометка внесена в журнал."),
    "en": ("Recorded for the review: ", "; please verify the entry."),
    "mixed": ("Тексеру / review: ", "; сверить with the form."),
}
LABELS = {
    "KZ_IIN": ("ЖСН", "ИИН", "IIN", "жеке сәйкестендіру нөмірі"),
    "KZ_BIN": ("БСН", "БИН", "BIN", "БИН контрагента"),
    "DOCUMENT_NUMBER": ("Куәлік нөмірі", "номер паспорта", "passport no.", "Төлқұжат нөмірі"),
}
NEGATIVES = {
    "kk": ("Сөре {n}; қайтарылған қораптар тізімі.", "Жеткізу бүгін, ертең есеп береміз.",
           "Таңертең Күн Шуағы көрінді."),
    "ru": ("Заказ {n} поступил в обработку.", "На складе Речной Порт размещены пустые ящики.",
           "Дата встречи 13.09.2022; отчёт появится позже."),
    "en": ("Order {n} has been filed.", "Please contact Technical Support after closing.",
           "The West Wing opens in spring."),
    "mixed": ("Бумага / paper; shelf {n}.", "For billing / есеп: list is overdue.",
              "Approved / допущено; чек не требуется."),
}
PROSE = {
    "kk": (
        ("PERSON", "Келісімді ", "Айгерім Досымова", " жіберді."),
        ("PERSON", "Кеңеске ", "Мақпал Қарлығаш", " қатысты."),
        ("ADDRESS", "Мұрағаттан ", "Құба көшесі 11", " мекеніне жіберілді."),
        ("ORGANIZATION", "Өтінім ", "ЖШС «Жарық Белес»", " арқылы берілді."),
        ("COMMERCIAL_AMOUNT", "Сатып алушы бірлікке ", "4150 ₸", " беруге келісті."),
        ("COMMERCIAL_TERMS", "Келісім бойынша ", "12 жұмыс күн ішінде жеткізу", " қарастырылған."),
    ),
    "ru": (
        ("PERSON", "Акт был подписан ", "Владимиром Ковалёвым", " утром."),
        ("PERSON", "Связались с ", "Зоей Синицыной", " до обеда."),
        ("ADDRESS", "Файл отправили в ", "г. Тверь, пер. Глухой, д. 8, кв. 1", " в четверг."),
        ("ORGANIZATION", "Сделка зарегистрирована в ", "АО «Лесной Вектор»", " к вечеру."),
        ("COMMERCIAL_AMOUNT", "Для партии себестоимость равна ", "4750 RUB", " за штуку."),
        ("COMMERCIAL_TERMS", "Заказ утвердили с условием ", "предоплата 15%", " до поставки."),
    ),
    "en": (
        ("PERSON", "Speak with ", "Emily Finch", " before sending it."),
        ("PERSON", "Please send this to ", "Zorina McEwan", " once approved."),
        ("ADDRESS", "Deliver to ", "22 Flintwick Road, Suite 8", " tomorrow."),
        ("ORGANIZATION", "The papers came from ", "Iron Finch Holdings", " this week."),
        ("COMMERCIAL_AMOUNT", "The supplier quoted ", "EUR 476.80", " per unit."),
        ("COMMERCIAL_TERMS", "The buyer negotiated a ", "12.5% tiered rebate", " on repeat shipments."),
    ),
    "mixed": (
        ("PERSON", "Для the handover call Ms. ", "Zara de Vries", " после трёх."),
        ("ADDRESS", "Мына адреске delivery: ", "57 Chalkmere Road", "."),
        ("ORGANIZATION", "Supplier / поставщик ", "«Сарытау» АҚ", " is due to reply."),
        ("COMMERCIAL_AMOUNT", "They set закупочная цена ", "870 ₽", " per unit."),
        ("COMMERCIAL_TERMS", "Партия was approved with ", "payment within 45 calendar days", "."),
    ),
}


def mod11(prefix):
    digits = [int(char) for char in prefix]
    for weights in (range(1, 12), (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2)):
        remainder = sum(a * b for a, b in zip(digits, weights, strict=True)) % 11
        if remainder < 10:
            return prefix + str(remainder)
    return None


def formal_value(entity, notation, rng, case_id):
    if entity in {"KZ_IIN", "KZ_BIN"}:
        check = None
        while check is None:
            if entity == "KZ_IIN":
                day = date(2001, 1, 1) + timedelta(days=rng.randrange(8400))
                prefix = f"{day:%y%m%d}{rng.choice((5, 6))}"
            else:
                prefix = f"{rng.randrange(0, 26):02}{rng.randrange(1, 13):02}40"
            check = mod11(prefix + f"{rng.randrange(10 ** (11 - len(prefix))):0{11 - len(prefix)}d}")
        return check if notation == "standard" else check[:6] + "\u202f" + check[6:]
    if entity == "EMAIL_ADDRESS":
        alias = f"fixture+{case_id:x}"
        return alias + ("@inbox.example" if notation == "standard" else "＠cafe\u0301．example")
    if entity == "PHONE_NUMBER":
        # NANP 555-0100–0199, with synthetically selected area codes.
        area = rng.choice(("202", "212", "303", "415", "617", "650"))
        line = f"{100 + case_id % 100:04}"
        return f"+1 {area}-555-{line}" if notation == "standard" else f"＋1（{area}）555‑{line}"
    if entity == "DOCUMENT_NUMBER":
        return ("N" if notation == "standard" else "Ｎ‑") + f"{rng.randrange(10 ** 8):08d}"
    if entity == "IBAN_CODE":
        body = f"000{rng.randrange(10 ** 13):013d}"
        check = 98 - int(body + "203500") % 97
        identifier = f"KZ{check:02}{body}"
        return identifier if notation == "standard" else "\u202f".join(
            identifier[index:index + 4] for index in range(0, 20, 4)
        )
    raise ValueError(entity)


def synthetic():
    rng = random.Random(SEED)
    cases = []
    for lang_index, language in enumerate(LANGUAGES):
        before, after = CONTEXT[language]
        for entity in sorted(FORMAL):
            label = LABELS[entity][lang_index] if entity in LABELS else None
            for notation in ("standard", "unicode"):
                for _ in range(REPLICATES):
                    value = formal_value(entity, notation, rng, len(cases))
                    prefix = before + (f"{label}: " if label else "")
                    cases.append((language, notation, prefix + value + after, ((entity, len(prefix), len(prefix + value)),)))
        for entity, prefix, value, suffix in PROSE[language]:
            cases.append((language, "prose", prefix + value + suffix, ((entity, len(prefix), len(prefix + value)),)))
        for template in NEGATIVES[language]:
            count = REPLICATES if "{n}" in template else 1
            for _ in range(count):
                cases.append((language, "negative", template.format(n=rng.randrange(10 ** 14, 10 ** 15)), ()))
    return cases


def fingerprint(text):
    return sha256(" ".join(normalize("NFKC", text).casefold().split()).encode()).digest()


def common_development_fingerprints():
    stage3_path = Path(__file__).with_name("stage3-holdout.jsonl")
    stage3 = [json.loads(line)["text"] for line in stage3_path.read_text(encoding="utf-8").splitlines() if line]
    return {fingerprint(text) for text in stage3} | {
        fingerprint(case.text) for cases in corpus().values() for case in cases
    }


def quality_scores(detector, rows):
    engine = PolicyEngine(detector)
    context = PolicyContext(channel=Channel.LOCAL, access_granted=True)
    counts, actions, failures = Counter(), Counter(), Counter()
    covered_chars = total_chars = 0
    for index, (language, notation, text, gold) in enumerate(rows):
        decision = engine.evaluate(Segment(f"q-{index}", text), language=language,
                                   profile="financial_analysis", context=context)
        actions[("negative" if not gold else "positive", decision.action)] += 1
        total_chars += len(text)
        report = decision.report
        if report is None:
            failures.update(decision.reasons)
        findings = report.findings if report else ()
        covered_chars += sum(span.finding.end - span.finding.start for span in decision.spans)
        predicted = {(finding.entity_type, finding.start, finding.end) for finding in findings}
        expected = set(gold)
        for outcome, entries in (("tp", expected & predicted), ("fp", predicted - expected), ("fn", expected - predicted)):
            for entity, _, _ in entries:
                for key in (("all", "all"), (language, "all"), ("all", notation), (language, notation)):
                    counts[(*key, entity, outcome)] += 1
    groups = {}
    categories = sorted(set(FORMAL) | {key[2] for key in counts})
    for language, notation in sorted({key[:2] for key in counts}):
        group = Counter({(entity, outcome): n for (lang, form, entity, outcome), n in counts.items()
                         if (lang, form) == (language, notation)})
        groups[f"{language}/{notation}"] = {
            "formal": metrics(group, FORMAL),
            "categories": {entity: metrics(group, [entity]) for entity in categories
                           if any(group[entity, outcome] for outcome in ("tp", "fp", "fn"))},
        }
    return {
        "rows": len(rows), "groups": groups, "scan_failures": failures,
        "local_decisions": {f"{kind}/{action}": n for (kind, action), n in sorted(actions.items())},
        "characters_under_policy": covered_chars, "characters_total": total_chars,
    }


def external_scores(detector, development, fresh):
    version, seen = load_cases(development)
    _, inputs = load_cases(fresh, FRESH_SOURCES)
    excluded = common_development_fingerprints() | {
        fingerprint(case.text) for _, cases, _ in seen.values() for case in cases
    }
    scores, included = {}, {}
    for name, (language, cases, exclusions) in inputs.items():
        unique = []
        for case in cases:
            key = fingerprint(case.text)
            if key in excluded:
                exclusions["DEVELOPMENT_OVERLAP"] += 1
            elif key in included:
                exclusions["DUPLICATE_HOLDOUT_TEXT"] += 1
            else:
                included[key] = name
                unique.append(case)
        inputs[name] = language, unique, exclusions
        scores[name] = evaluate(detector, language, unique, set(SOURCES[name]["mapping"].values()), exclusions)
    scores["composed"] = evaluate(detector, "mixed", list(mix(inputs["kaznerd"][1], inputs["hivetrace"][1])),
                                  {"PERSON"}, {})
    return {"duckdb": version, "sources": FRESH_SOURCES, "excluded_sources": SOURCES, "scores": scores}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--development", type=Path, nargs=3, metavar=("KK", "RU", "EN"))
    parser.add_argument("--fresh", type=Path, nargs=3, metavar=("KK", "RU", "EN"))
    args = parser.parse_args()
    if (args.development is None) != (args.fresh is None):
        parser.error("--development and --fresh are required together")
    detector = Detector()
    rows = synthetic()
    excluded = common_development_fingerprints()
    fingerprints = [fingerprint(text) for _, _, text, _ in rows]
    if len(set(fingerprints)) != len(rows) or excluded.intersection(fingerprints):
        raise ValueError("Synthetic duplicate or development overlap")
    report = {
        "implementation": args.label, "policy_version": POLICY_VERSION,
        "python": platform.python_version(), "platform": platform.platform(),
        "dependencies": {name: version(name) for name in ("presidio-analyzer", "phonenumbers", "regex")},
        "synthetic_seed": SEED, "synthetic_sha256": sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest(),
        "synthetic": quality_scores(detector, rows),
    }
    if args.fresh is not None:
        report["external"] = external_scores(detector, dict(zip(SOURCES, args.development, strict=True)),
                                             dict(zip(SOURCES, args.fresh, strict=True)))
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
