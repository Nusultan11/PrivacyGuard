"""Bounded wire format shared by the Core and the standalone provider worker."""

import json
import unicodedata

REQUEST_LIMIT = 64 * 1024
RESPONSE_LIMIT = 16 * 1024
MAX_FIELDS = 256
MAX_NODES = 128
PURPOSE = "document_qa"
PROVIDER_READY = b"privacyguard-provider/stage7.v1\n"
SUMMARY_QUESTIONS = frozenset({"Summarize the document", "Кратко опиши документ", "Құжатты қысқаша сипатта"})


def encode(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _unique(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _reject(_: str) -> None:
    raise ValueError


def decode(raw: bytes, limit: int) -> dict:
    if type(raw) is not bytes or not 0 < len(raw) <= limit:
        raise ValueError
    result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject)
    if type(result) is not dict:
        raise ValueError
    return result


def safe_text(value: object, limit: int) -> bool:
    return (
        type(value) is str and 0 < len(value.encode("utf-8", errors="surrogatepass")) <= limit
        and all(char in "\n\t" or not unicodedata.category(char).startswith("C") for char in value)
    )


def mock_response(payload: bytes) -> bytes:
    request = decode(payload, REQUEST_LIMIT)
    if request["tool"] is not None and request["round"] == 1:
        return encode({"tool": request["tool"]})
    title = ("Approved document summary: " if request["question"] in SUMMARY_QUESTIONS
             else "Available document values: ")
    fragments = [{"text": title}]
    for field in request["document"]:
        for node in field:
            if "ref" in node or "text" in node:
                fragments.extend((node, {"text": " | "}))
            if len(fragments) >= 31:
                break
        if len(fragments) >= 31:
            break
    if len(fragments) == 1:
        fragments = [{"text": "The approved projection contains no readable values."}]
    else:
        fragments.pop()
    if request["round"] == 2:
        fragments.append({"result": True})
    return encode({"answer": fragments})
