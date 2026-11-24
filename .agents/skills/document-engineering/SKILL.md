---
name: document-engineering
description: Extract, map, write, and re-verify PDF, DOCX, XLSX, CSV, and TXT documents safely in PrivacyGuard. Use when changing ingestion, the document worker, DocumentIR, segments, encodings, coverage inventory, format support, protected-file writing, metadata clearing, or output verification, or when a file type or document feature is rejected or reported as partial.
---

# Document Engineering

## Activate when

- A change touches `ingestion.py`, `document_ir.py`, `segments.py`, `_document_extract.py`, `_write_document.py`, or the [format table](../../../docs/ARCHITECTURE.md#4-formats-and-coverage).

## Rules

1. Parse and write only in a single-use worker (`SR-02`); the trusted side decodes the response with `decode_ir` bounds (`SR-03`).
2. Identify format by extension and signature, then limits ([§6](../../../docs/ARCHITECTURE.md#6-resource-limits)): ZIP parts, ratio, XML depth and nodes, pages, sheets. No DTD or external entity resolution.
3. Inventory every part, object, and feature. Anything not extracted and writable (images, scans, fields, tracked changes, comments, formulas, attachments, unknown parts) marks coverage partial with a specific `Issue`. Unknown is partial, never ignored.
4. Every element keeps a `Locator` and exact text; spans address that text. Never normalize before mapping; `DetectionText` owns normalization.
5. Decode strictly (UTF-8, UTF-16 BOM, CP1251, CP1252 as registered); no `errors="replace"`. Ambiguous CSV dialect: reject or report.
6. Write by minimal patching (D-05): OOXML `w:t` and cell text bytes, CSV/TXT span replacement in the original encoding. Keep markup, styles, and structure. Clear author and PDF metadata.
7. Release only after a new worker re-extracts the written file and every element matches the expected protected text (`SR-04`). Mismatch: withhold, `OUTPUT_UNVERIFIED`, delete the new Vault scope.
8. Incomplete coverage: only verified TXT (`SR-05`). PDF: irreversible redaction only. Images: `IMAGE_UNSUPPORTED`; no OCR route (D-09).
9. New format or feature: real need first, then extractor, inventory, writer, verifier, limits, and rejection tests together.

## Critical failure modes

- Text in a skipped part released in an original-format copy.
- Offsets computed on decoded-and-normalized text instead of element text.
- Writer trusted without independent re-extraction.

## Done when

Docker worker tests (`tests/test_documents.py`) cover normal, malformed, oversized, partial, and verification-failure files with 0 skips; installed runtime passes `tests/test_product.py`.

Sources: ISO 32000-2 (PDF 2.0); ECMA-376 (Office Open XML); RFC 4180 (CSV); Unicode UAX #15; PyMuPDF redaction docs; OWASP XXE and File Upload Cheat Sheets.
