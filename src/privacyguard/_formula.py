"""Closed grammar of stored Excel formulas (OOXML text, no leading '='). Nothing is ever evaluated.

A formula is accepted only if every character belongs to a token of this grammar and it
references nothing outside the workbook. The writer may change string-literal contents
only: every other token must stay byte-identical (`same_structure`).
"""

import re


MAX_LENGTH = 8192
_TOKEN = re.compile(r"""
    (?P<space>[ \t\r\n]+)
  | (?P<string>"(?:[^"]|"")*")
  | (?P<sheet>(?:'(?:[^'\[\]]|'')+'|[^\W\d][\w.]*(?::[^\W\d][\w.]*)?)!)
  | (?P<error>\#(?:NULL!|DIV/0!|VALUE!|REF!|NAME\?|NUM!|N/A|GETTING_DATA|SPILL!|CALC!|FIELD!|BLOCKED!
                 |UNKNOWN!|CONNECT!|BUSY!))
  | (?P<reference>\$?[A-Za-z]{1,3}\$?[0-9]{1,7}(?![\w.(\[]))
  | (?P<number>(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?(?![\w.]))
  | (?P<function>(?:_xlfn\._xlws\.|_xlfn\.|_xlws\.)?[A-Za-z][A-Za-z0-9._]*(?=\())
  | (?P<name>[^\W\d][\w.\\?]*|\\[\w.\\?]*)
  | (?P<structured>\[(?:[^\[\]']|'.|\[(?:[^\[\]']|'.)*\])*\])
  | (?P<operator><>|<=|>=|[-+*/^&=<>%:,;@\#(){}])
""", re.X)
# Escaped characters (_xHHHH_) are not decoded in formulas, so a formula holding one is not read.
_ESCAPED = re.compile(r"_x[0-9A-Fa-f]{4}_")
_PREFIXES = ("_xlfn._xlws.", "_xlfn.", "_xlws.")
# Functions that reach outside the workbook: network, add-ins, code execution, links.
_EXTERNAL = frozenset({
    "CALL", "REGISTER", "REGISTER.ID", "EXEC", "WEBSERVICE", "RTD", "HYPERLINK", "IMAGE", "PY",
    "STOCKHISTORY", "SQL.REQUEST", "DDE", "FILTERXML",
})
_PAIRS = {")": "(", "}": "{"}


def tokens(text: str) -> list[tuple[str, int, int]] | None:
    """Return (kind, start, end) for every token, or None when the formula is outside the grammar."""
    if len(text) > MAX_LENGTH or _ESCAPED.search(text):
        return None
    result, position = [], 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            return None
        result.append((match.lastgroup, match.start(), match.end()))
        position = match.end()
    stack = []
    for index, (kind, start, end) in enumerate(result):
        value = text[start:end]
        if kind in ("function", "name") and value.lower().startswith("_xll."):
            return None  # An add-in function.
        if kind == "function":
            plain = value
            for prefix in _PREFIXES:
                plain = plain.removeprefix(prefix)
            if plain.upper() in _EXTERNAL:
                return None
        if kind == "structured" and (
                re.fullmatch(r"\[[0-9]+\]", value)
                or (index + 1 < len(result) and result[index + 1][0] == "sheet")):
            return None  # A reference to another workbook: [1]Sheet!A1.
        if kind == "operator" and value in "({":
            stack.append(value)
        elif kind == "operator" and value in ")}":
            if not stack or stack.pop() != _PAIRS[value]:
                return None
    return None if stack else result


def same_structure(original: str, changed: str) -> bool:
    """True if only string-literal contents differ and both formulas are in the grammar."""
    before, after = tokens(original), tokens(changed)
    if before is None or after is None or len(before) != len(after):
        return False
    for (kind, start, end), (other, other_start, other_end) in zip(before, after):
        if kind != other or (kind != "string" and original[start:end] != changed[other_start:other_end]):
            return False
    return True
