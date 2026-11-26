---
name: document-engineering
description: Extract, map, write, and re-verify PDF, DOCX, XLSX, CSV, and TXT documents safely in PrivacyGuard. Use when changing ingestion, the document worker, DocumentIR, segments, encodings, coverage inventory, format support, protected-file writing, metadata clearing, or output verification, or when a file type or document feature is rejected or reported as partial.
---

# Document Engineering

## Purpose
Every part of a document is extracted with exact coordinates, reported as uncovered, or rejected; every written file is re-verified.

## Activate when
- A change touches `ingestion.py`, `document_ir.py`, `segments.py`, `_document_extract.py`, `_extract_*.py`, `_ooxml.py`, `_write_document.py`, or the [format table](../../../docs/ARCHITECTURE.md#5-document-processing).

## Decision rules
1. Identify format by extension and signature, then apply [limits](../../../docs/ARCHITECTURE.md#12-resource-limits).
2. Inventory every part, object, and feature. Anything not extracted and writable marks coverage partial with a specific issue. Unknown is partial, never ignored.
3. Every element keeps a locator and exact text; spans address that text. `DetectionText` alone normalizes.
4. Decode strictly (registered encodings only). An ambiguous CSV dialect is rejected or reported.
5. Write by minimal patching (D-05): OOXML `w:t` and cell bytes, CSV/TXT span replacement in the original encoding; clear author and PDF metadata.
6. PDF: irreversible redaction only; no OCR route (D-09).
7. A new format or feature needs a real user need, then extractor, inventory, writer, verifier, limits, and rejection tests together.

## Requirements
- The trusted side decodes worker responses only through `decode_ir` bounds (`SR-03`).
- Verification re-extracts in a new worker and compares every element (`SR-04`); incomplete coverage yields verified TXT only (`SR-05`).

## Prohibited
- DTD or external entity resolution; `errors="replace"` decoding.
- Text in a skipped part released in an original-format copy.
- Offsets computed on normalized text.

## Verification
- Real-worker tests (Docker and AppContainer) for every changed format, including hostile files (bombs, broken XML, encrypted PDF) with their codes.
