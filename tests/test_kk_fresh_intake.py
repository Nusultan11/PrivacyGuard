"""Fresh Kazakh intake gates (evaluation/kk_fresh_intake.py). Fixtures are short invented
sentences (E2): they test language, authoring, grouping and partition rules, never quality."""

import sys
from pathlib import Path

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
