"""Fresh Kazakh intake gates (evaluation/kk_fresh_intake.py). Fixtures are short invented
sentences (E2): they test language, authoring, grouping and partition rules, never quality."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

import kk_fresh_intake as intake  # noqa: E402

KK = ("Осы шешім алғашқы ресми жарияланған күнінен бастап қолданысқа енгізіледі және аудан әкімдігі "
      "бойынша барлық мекемелерге жіберіледі. ") * 12
RU = ("Настоящее решение вводится в действие по истечении десяти дней и направляется в организации "
      "района для исполнения и контроля. ") * 12
UZ = ("Ushbu qaror rasmiy e'lon qilingan kundan boshlab kuchga kiradi va tuman hokimligi tomonidan "
      "barcha tashkilotlarga yuboriladi. ") * 12


def test_language_is_read_from_the_text_not_from_a_code():
    assert intake.is_kazakh(intake.language_profile([KK]))
    assert not intake.is_kazakh(intake.language_profile([RU]))
    assert not intake.is_kazakh(intake.language_profile([UZ]))  # Latin Uzbek/Karakalpak shards
    assert not intake.is_kazakh(intake.language_profile([KK[:200]]))  # too short to judge


def test_press_release_needs_a_kazakh_authoring_tag_and_no_other():
    assert intake.authoring_tag(b'<span lang="KZ" style="x">...</span>') == "kk"
    assert intake.authoring_tag(b'<span style="mso-ansi-language: KZ;">...</span>') == "kk"
    assert intake.authoring_tag(b'<span lang="KZ">a</span><span lang="RU">b</span>') == "unverified"
    assert intake.authoring_tag(b"<p>no tag</p>") == "unverified"


def test_groups_and_roles_do_not_depend_on_pool_order():
    docs = [{"document_id": f"d{i}", "segments": [text]} for i, text in enumerate(
        [KK, KK + " қосымша", "Мүлдем басқа мәтін туралы қысқа хабар " * 20])]
    forward = intake.near_duplicate_groups(docs)
    backward = intake.near_duplicate_groups(list(reversed(docs)))
    assert forward == backward
    assert forward["d0"] == forward["d1"] != forward["d2"]
    assert intake.role_of("kkf-g-1", "adilet") == intake.role_of("kkf-g-1", "adilet")
    assert {intake.role_of(f"g{i}", "govkz") for i in range(200)} == {"development", "confirmation"}
    assert {intake.role_of(f"g{i}", "adilet") for i in range(200)} == {"training", "development", "confirmation"}


def test_prefix_keeps_whole_leading_paragraphs():
    segments = ["Тақырып", "бірінші абзац " * 10, "екінші абзац " * 10, "үшінші " * 50]
    kept, cut = intake._prefix(segments, 300)
    assert kept == segments[:3] and cut
    assert intake._prefix(segments[:2], 10) == (segments[:2], False)  # two paragraphs always stay


def test_private_subject_acts_are_recognized_by_title():
    assert intake.PRIVATE_SUBJECT.search("Мемлекеттік наградалармен наградтау туралы")
    assert intake.PRIVATE_SUBJECT.search("Азаматтығын тоқтату туралы")
    assert not intake.PRIVATE_SUBJECT.search("Жер учаскесін «Береке» ЖШС-не беру туралы")


def test_publisher_is_read_from_the_issuing_line():
    assert intake.publisher_key("Қостанай облысы әкімдігінің 2026 жылғы 5 мамырдағы № 123 қаулысы") \
        == "қостанай облысы әкімдігі"
    assert intake.publisher_key("Ақтау қалалық мәслихатының 2026 жылғы 12 маусымдағы № 7/41 шешімі") \
        == "ақтау қалалық мәслихаты"
    assert intake.publisher_key("Жер учаскесін беру туралы") is None
    assert intake.publisher_of({"source": "govkz", "entity": "edu", "segments": ["x"]}) == "govkz:edu"
    assert intake.publisher_of({"source": "wiki", "segments": ["Қостанай облысы әкімдігінің 2026 жылғы"]}) is None


def test_one_publisher_and_rare_shared_context_stay_in_one_group():
    acts = [{"document_id": f"a{i}", "source": "adilet",
             "segments": [f"Тақырып {i}", "Жамбыл облысы әкімдігінің 2026 жылғы 1 мамырдағы № 5 қаулысы",
                          f"Мүлдем бөлек мазмұн нөмірі {i} " * 30]} for i in range(3)]
    shared = "Бұл ерекше сөйлем тек екі құжатта ғана кездесетін бірегей мәтін болып табылады"
    pair = [{"document_id": f"b{i}", "source": "wiki", "segments": [f"Мақала {i}", shared, f"Басқа {i} " * 40]}
            for i in range(2)]
    lone = [{"document_id": "c0", "source": "wiki", "segments": ["Жеке мақала", "Ешкіммен ортақ емес мәтін " * 20]}]
    docs = acts + pair + lone
    groups = intake.independence_groups(docs, {d["document_id"]: d["document_id"] for d in docs})
    assert groups["a0"] == groups["a1"] == groups["a2"]
    assert groups["b0"] == groups["b1"] != groups["a0"]
    assert groups["c0"] == "c0"


def test_learned_publishers_stay_in_training_and_evaluated_ones_out_of_it():
    context = intake.RegisteredContext()
    context.add("old-train", "training", ["Ақтау қалалық мәслихатының 2026 жылғы 1 мамырдағы № 1 шешімі"])
    context.add("old-r2", "reference", ["Жамбыл облысы әкімдігінің 2026 жылғы 1 мамырдағы № 5 қаулысы"])
    context.add("both", "training", ["Атырау облысы әкімдігінің 2026 жылғы 1 мамырдағы № 9 қаулысы"])
    context.add("both", "reference", ["Атырау облысы әкімдігінің 2026 жылғы 2 мамырдағы № 10 қаулысы"])
    for i in range(60):
        group = f"g{i}"
        assert intake.constrained_role(group, "adilet", {"ақтау қалалық мәслихаты"}, context) == "training"
        assert intake.constrained_role(group, "adilet", {"жамбыл облысы әкімдігі"}, context) in {"development", "confirmation"}
        assert intake.constrained_role(group, "adilet", {"атырау облысы әкімдігі"}, context) is None
        assert intake.constrained_role(group, "adilet", set(), context) == intake.role_of(group, "adilet")


def test_short_reordered_text_source_revisions_and_mixed_groups():
    from collections import Counter, defaultdict

    docs = [{"document_id": "a", "source": "wiki", "segments": ["Жаңа ерекше қысқа мәтін"]},
            {"document_id": "b", "source": "wiki", "segments": ["мәтін ерекше қысқа Жаңа"], "source_group": "rev"},
            {"document_id": "c", "source": "govkz", "segments": ["Бөлек хабар"], "source_group": "rev"}]
    groups = intake.near_duplicate_groups(docs)
    assert groups["a"] == groups["b"] != groups["c"]
    rows = intake.assign_roles(docs, intake.RegisteredContext(), defaultdict(Counter))
    assert len({r["source_group"] for r in rows}) == 1
    assert all(r["role"] != "training" for r in rows)
    with pytest.raises(ValueError, match="duplicate document"):
        intake.independence_groups(docs + docs, groups)


def test_rare_context_shared_with_a_registered_document_is_counted():
    context = intake.RegisteredContext()
    line = "Осы бұйрықтың орындалуын бақылау Бәсекелестікті қорғау агенттігінің аппарат басшысына жүктелсін"
    context.add("old", "reference", ["Тақырып", line])
    assert context.shared_rare(["Жаңа акт", line]) > 0
    assert context.shared_rare(["Жаңа акт", "Мүлдем басқа мазмұндағы жаңа сөйлем мұнда жазылған және ол ерекше"]) == 0
    import provenance

    for i in range(provenance.LEAKAGE_POLICY["entity_context_max_df"] + 1):
        context.add(f"other{i}", "training", ["Тақырып", line])
    assert context.shared_rare(["Жаңа акт", line]) == 0  # frequent formula, not rare entity context


def test_context_shared_only_with_learning_text_keeps_a_document_for_training():
    context = intake.RegisteredContext()
    learned = "Бұл ерекше сөйлем тек оқыту құжатында ғана кездесетін бірегей мәтін болып табылады"
    evaluated = "Мына сөйлем тек бағалау құжатында ғана кездесетін басқа бірегей мәтін болып саналады"
    context.add("old-train", "training", ["Тақырып", learned])
    context.add("old-r2", "reference", ["Тақырып", evaluated])
    assert set(context.shared_rare_by_role(["Жаңа", learned])) == {"training"}
    assert set(context.shared_rare_by_role(["Жаңа", evaluated])) == {"protected"}
    for i in range(60):
        assert intake.constrained_role(f"g{i}", "adilet", set(), context, learned=True) == "training"
        assert intake.constrained_role(f"g{i}", "govkz", set(), context, learned=True) is None


def test_protected_intake_checks_short_learning_containment_before_admission():
    def release(name, role, text):
        return ({"id": name, "role": role, "labels": {}}, [(text, [])], [role])

    learning = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"
    longer = learning + " " + " ".join(f"extra{i}" for i in range(100))
    candidates = [release("train", "training", learning), release("news", "reference", longer),
                  release("clean", "held_out", "entirely separate unrelated sample")]
    result = intake.candidate_sample_exclusions(candidates, {"datasets": []}, None, {"models": []})
    assert result == {"news": {"near_duplicate_containment": 1}, "clean": {}}


def test_intake_scans_registered_sources_and_propagates_incomplete_sources(monkeypatch):
    import real_data

    item = {"id": "old", "role": "training"}

    def fail_fetch(*args, **kwargs):
        raise SystemExit("incomplete source")

    monkeypatch.setattr(real_data, "fetch", fail_fetch)
    extra = [({"id": "news", "role": "reference", "labels": {}}, [("report", [])], ["reference"])]
    with pytest.raises(SystemExit, match="incomplete source"):
        intake.candidate_sample_exclusions(extra, {"datasets": [item]}, None, {"models": []})


@pytest.mark.parametrize("admissible", [False, True])
def test_intake_cli_propagates_admission_result(monkeypatch, tmp_path, admissible):
    monkeypatch.setattr(intake, "verify_releases", lambda *args, **kwargs: {"admissible": admissible})
    code = intake.main(["verify-releases", "--store", str(tmp_path), "--candidate",
                        "news.jsonl", "agent_documents_v1", "reference"])
    assert code == (0 if admissible else 1)
