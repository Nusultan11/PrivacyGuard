# Product stabilization for 1.21.0

Scope: the 22 findings (BUG-001 to BUG-022) of the maintainer's manual testing of 1.19.0/1.20.0,
reproduced against `ac3540d` (1.20.0) on synthetic fixtures. The checks are functional (E2, and E3
where an installed program was used). They are not recognition-quality evidence. Production model
files, thresholds and routing are unchanged.

## Reproduction

Fresh Word, Excel and PowerPoint 2021 files were written through COM with headings, a custom
style using an unknown font, theme script fonts (Vrinda, Shruti, Carlito), comments, a footnote,
headers and footers, a table with «Итого», hidden text, a hidden sheet, a cell note, a formula,
notes, a hidden slide and a slide comment. On 1.20.0 none of the Office font, script or
style values appeared as findings, so BUG-001 and BUG-002 were already fixed by PG-QA-01 and 02.
The following defects did reproduce:

| BUG | Reproduced on 1.20.0 | Cause | Change |
| --- | --- | --- | --- |
| 003, 010, 012 | A two-slide deck showed 101 master and layout placeholder lines in the review. Excel shared-string entries were shown again under the cells that display them | The preview listed every element with text | Masters and layouts are still inspected and protected but shown only when they hold a finding. A shared-string entry is shown and counted through its cells |
| 013–016 | Excluding a finding blocked no output in these fixtures. A range typed for one cell left the original value in the shared-string table | A manual range addressed one cell only | A range in a cell also covers its shared-string entry and every cell showing the same text. Protected, restored and irreversible copies of all three files opened in Office, and Excel recalculated `SUM` |
| 004 | `47/2026`, `NS-2026-048` and `MIX-2026-015` stayed readable | No contract-number rule | `CONTRACT_NUMBER` after a contract noun, with a number sign or a letter code and dash (`detection.v23`) |
| 005 | "Advance payment of 40%" was missed, and Russian advance clauses hid the whole phrase | A trailing `\b` after `%` never matched, and the span covered the cue | The percentage or term alone is the value |
| 009 | «2 450 000 теңгені», «850 000 теңгені» were missed | No Kazakh case forms of the tenge, and no cue after the sum | Case forms belong to the sum; a grouped sum before a commercial word of its sentence is found |
| 011 | «Жобаға Әлихан Нұрланұлы Сәрсенов» and «Құрметті Айгерім Ерланқызы Қасымова» | The patronymic rule took any capitalised word before the name | A salutation, title or Kazakh word in an oblique case never starts the name |
| 017 | «ҚЫЗМЕТТІК ХАТ» was an organization | Model output on a capitalised heading | A capitalised span made only of generic document words is dropped. «АО «КАЗМУНАЙГАЗ»» stays |
| 018 | «Альтаир Демо.» kept the sentence's full stop | Model spans ended after the dot | The dot is left out unless the last word is an abbreviation (`Ltd.`, an initial) |
| 006, 007, 022 | Spellings of one person or organization got unrelated numbers | Labels were keyed by exact value | Entity numbering with a variant per spelling (D-48) |
| 008 | An irreversible copy of a text protected reversibly before was restored through the old record after manual choice and confirmation | Irreversible labels carried no marker, so the legacy path accepted them | Every copy carries a fresh marker; markers of copies without a record are listed and refused (D-50) |
| 019 | Selecting «Әлихан Нұрланұлы Сәрсенов» inside the wrong span failed with an overlap error | Manual marks could not overlap findings | Range edits replace the findings they touch, with undo and redo (D-49) |
| 020 | A batch could only be closed as a whole, and a repeated file was processed twice | No item removal or content check | Selected files can be removed in any state. Repeated content is listed as «Повтор» and skipped |
| 021 | «Пакет больше не доступен» on a new pasted text after a batch expired | The window kept the last batch target and sent it with every protection | The server binds a review to its batch item. Other reviews never use a batch. A reviewed result is delivered even if its batch expired |

The following negative controls stay readable: dates, «номер 12/2026 страницы», «рост 25% за
год», «температура 40%», «Договор от 15.01.2026», "contractor No. 7", and a shop price without
grouping. Short names such as «Ян» and «Ли» are still found, and an organization in capitals with
a name of its own is kept. A corporate code found by an organization pattern («ДОГ-2024/17») keeps
its corporate category. It is not turned into an unrestorable mask by the new contract rule.

## Detector comparison

`evaluation/detection_snapshot.py --rules-only` on the same corpus changed 64 of 32,936
checks (16 texts in four language modes) between `ac3540d` and this change. Every change is
listed in the table above. No other finding changed.

## Remaining limits

- Irreversible copies made before 1.21 carry no marker. Their labels look like legacy reversible
  labels, so a person who chooses an old record and confirms can still restore them. Irreversible
  protection never withdraws the original document or copies released earlier.
- Entity linking is conservative and stays inside one document. A shorter name that fits two
  people keeps its own number. Single-word names and initials without a full word do not join.
- The contract rule needs a contract noun. A bare identifier stays readable unless it is marked by hand.
