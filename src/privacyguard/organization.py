"""Organization protection policy: profiles, mandatory categories, dictionaries, patterns, retention,
restoration rights (D-36).

Three sources, in order:

1. **Managed** — a deployed policy file named by `HKLM\\SOFTWARE\\Policies\\PrivacyGuard\\PolicyFile`
   or, without that value, `%ProgramData%\\PrivacyGuard\\policy.json`. Both locations are writable by
   administrators only; the file, its folder and every folder above it are checked so that no
   account other than SYSTEM, Administrators or TrustedInstaller can replace it. A managed policy
   that is missing, untrusted or invalid stops analysis and restoration (fail closed).
2. **Local** — a policy a person applied for their own Windows account (`<data>\\organization\\policy.json`)
   when no managed policy exists and `AllowLocalPolicy` is not 0.
3. **Built-in** — the default profile, identical to PrivacyGuard without an organization policy.

A policy may only strengthen protection: a locked category (PR-09) is always mandatory, and the
built-in profile changes nothing. Dictionaries are deployed as keyed digests (`corporate.py`); the
administrator's plain source is a separate document that never needs to reach employees' computers.
"""

import hashlib
import json
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ._files import replace_file
from .categories import CATEGORIES, REVIEW_ONLY
from .corporate import (
    MAX_ENTRIES, MAX_FORM_WORDS, MAX_PATTERNS, CorporateRules, DictionaryError, build_rules, compile_pattern,
    identifier_valid, phrase_digests, start_digests, term_words,
)

__all__ = [
    "BUILT_IN", "OrgPolicy", "PolicyError", "ProtectionProfile", "compile_source", "load_active_policy",
    "parse_policy", "policy_from_source", "source_from_policy",
]

SCHEMA = "privacyguard.policy.v1"
SOURCE_SCHEMA = "privacyguard.policy-source.v1"
MODES = ("mandatory", "protect", "optional")
RESTORE_MODES = ("all", "group", "none")
MAX_POLICY_BYTES = 32 * 1024 * 1024
MAX_PROFILES = 32
MAX_RESTORE_DAYS = 365
MAX_AUDIT_DAYS = 3650
_LANGS = ("ru", "kk", "en")
_SID = re.compile(r"S-1-\d{1,2}(?:-\d{1,10}){1,15}")
_POLICY_KEY = r"SOFTWARE\Policies\PrivacyGuard"


class PolicyError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class ProtectionProfile:
    profile_id: str
    names: dict[str, str]
    modes: dict[str, str]
    """Category → mode for every known category (locked categories are always mandatory)."""
    reversible: bool
    retention_days: int

    @property
    def mandatory(self) -> frozenset[str]:
        return frozenset(category for category, mode in self.modes.items() if mode == "mandatory")

    @property
    def optional(self) -> frozenset[str]:
        return frozenset(category for category, mode in self.modes.items() if mode == "optional")

    def name(self, language: str) -> str:
        return self.names.get(language) or self.names.get("ru") or self.profile_id


@dataclass(frozen=True)
class OrgPolicy:
    policy_id: str
    name: str
    version: int
    source: str
    """`managed`, `local` or `built-in`."""
    profiles: dict[str, ProtectionProfile]
    default_profile: str
    allow_profile_choice: bool
    restore_mode: str
    restore_group: str
    restore_group_name: str
    audit_days: int
    corporate: CorporateRules | None = field(default=None, repr=False)
    digest: str = ""
    """SHA-256 of the canonical policy document: names exactly what was applied."""
    dictionary_entries: int = 0
    pattern_count: int = 0

    def identity(self) -> dict:
        """What names this policy in a report: no names of people, terms or patterns."""
        return {"version": self.version, "digest": self.digest, "profiles": list(self.profiles),
                "dictionary_entries": self.dictionary_entries, "patterns": self.pattern_count}

    def profile(self, profile_id: str | None) -> ProtectionProfile:
        if profile_id in self.profiles and (self.allow_profile_choice or profile_id == self.default_profile):
            return self.profiles[profile_id]
        return self.profiles[self.default_profile]


# Built-in profiles ---------------------------------------------------------------------------------

_LOCKED = frozenset(category for category, item in CATEGORIES.items() if item.locked)
_SELECTABLE = tuple(category for category in CATEGORIES if category not in REVIEW_ONLY)
_CORPORATE = ("CORPORATE_PROJECT", "CORPORATE_PRODUCT", "CORPORATE_TERM", "CORPORATE_ID")
_COMMERCIAL = ("CONTRACT_NUMBER", "COMMERCIAL_AMOUNT", "COMMERCIAL_TERMS")
_PROFILES = (
    ("general", {"ru": "Общий", "kk": "Жалпы", "en": "General office"}, (), ()),
    ("hr", {"ru": "Кадры", "kk": "Кадрлар", "en": "Human resources"},
     ("PERSON", "PHONE_NUMBER", "EMAIL_ADDRESS", "ADDRESS", *_CORPORATE), ()),
    ("finance", {"ru": "Финансы", "kk": "Қаржы", "en": "Finance"},
     (*_COMMERCIAL, "RU_BIK", "ORGANIZATION", *_CORPORATE), ()),
    ("legal", {"ru": "Юридический отдел", "kk": "Заң бөлімі", "en": "Legal"},
     ("PERSON", "ORGANIZATION", "ADDRESS", "CASE_NUMBER", *_COMMERCIAL, *_CORPORATE), ()),
    ("procurement", {"ru": "Закупки", "kk": "Сатып алу", "en": "Procurement"},
     ("ORGANIZATION", *_COMMERCIAL, *_CORPORATE), ()),
    ("it", {"ru": "ИТ", "kk": "АТ", "en": "IT"},
     ("IP_ADDRESS", "EMAIL_ADDRESS", *_CORPORATE), _COMMERCIAL),
    ("management", {"ru": "Руководство", "kk": "Басшылық", "en": "Management"},
     ("PERSON", "ORGANIZATION", *_COMMERCIAL, *_CORPORATE), ()),
)


def _profile(profile_id: str, names: dict, mandatory=(), optional=(), *, reversible=True,
             retention_days=MAX_RESTORE_DAYS) -> ProtectionProfile:
    modes = {}
    for category in _SELECTABLE:
        modes[category] = ("mandatory" if category in _LOCKED or category in mandatory
                           else "optional" if category in optional else "protect")
    return ProtectionProfile(profile_id, dict(names), modes, reversible, retention_days)


def template_profiles() -> dict[str, ProtectionProfile]:
    """Practical starting profiles for an organization policy (general, HR, finance, legal, …)."""
    return {item[0]: _profile(*item) for item in _PROFILES}


BUILT_IN = OrgPolicy(
    "built-in", "PrivacyGuard", 1, "built-in", {"general": _profile(*_PROFILES[0])}, "general", False,
    "all", "", "", 180,
)


# Parsing and validation ----------------------------------------------------------------------------

def _object(value, *keys: str, required: tuple[str, ...] = ()) -> dict:
    if type(value) is not dict or value.keys() - set(keys) or set(required) - value.keys():
        raise PolicyError("ORG_POLICY_INVALID")
    return value


def _text(value, limit: int, *, empty: bool = False) -> str:
    if type(value) is not str or len(value) > limit or (not empty and not value.strip()) or any(
            ord(char) < 32 for char in value):
        raise PolicyError("ORG_POLICY_INVALID")
    return value.strip()


def _int(value, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise PolicyError("ORG_POLICY_INVALID")
    return value


def _names(value) -> dict[str, str]:
    value = _object(value, *_LANGS, required=("ru",))
    return {language: _text(text, 80) for language, text in value.items()}


def _parse_profile(value) -> ProtectionProfile:
    value = _object(value, "id", "names", "categories", "reversible", "retention_days",
                    required=("id", "names", "categories"))
    if not identifier_valid(value["id"]):
        raise PolicyError("ORG_POLICY_INVALID")
    categories = _object(value["categories"], *_SELECTABLE)
    modes = {}
    for category in _SELECTABLE:
        mode = categories.get(category, "mandatory" if category in _LOCKED else "protect")
        if type(mode) is not str or mode not in MODES or (category in _LOCKED and mode != "mandatory"):
            raise PolicyError("ORG_POLICY_WEAKENS_LOCKED")
        modes[category] = mode
    reversible = value.get("reversible", True)
    if type(reversible) is not bool:
        raise PolicyError("ORG_POLICY_INVALID")
    return ProtectionProfile(value["id"], _names(value["names"]), modes, reversible,
                             _int(value.get("retention_days", MAX_RESTORE_DAYS), 1, MAX_RESTORE_DAYS))


def _parse_common(data: dict) -> dict:
    profiles = data["profiles"]
    if type(profiles) is not list or not 1 <= len(profiles) <= MAX_PROFILES:
        raise PolicyError("ORG_POLICY_INVALID")
    parsed = {}
    for item in profiles:
        profile = _parse_profile(item)
        if profile.profile_id in parsed:
            raise PolicyError("ORG_POLICY_INVALID")
        parsed[profile.profile_id] = profile
    default = data.get("default_profile", next(iter(parsed)))
    if type(default) is not str or default not in parsed:
        raise PolicyError("ORG_POLICY_INVALID")
    choice = data.get("allow_profile_choice", True)
    if type(choice) is not bool:
        raise PolicyError("ORG_POLICY_INVALID")
    restore = _object(data.get("restore", {}), "mode", "group_sid", "group_name")
    mode = restore.get("mode", "all")
    group = restore.get("group_sid", "")
    if type(mode) is not str or mode not in RESTORE_MODES or type(group) is not str or (mode == "group") != bool(group) or (
            group and not _SID.fullmatch(group)):
        raise PolicyError("ORG_POLICY_INVALID")
    group_name = _text(restore.get("group_name", ""), 256, empty=True)
    retention = _object(data.get("retention", {}), "audit_days")
    patterns = data.get("patterns", [])
    if type(patterns) is not list or len(patterns) > MAX_PATTERNS:
        raise PolicyError("ORG_POLICY_INVALID")
    compiled, seen = [], set()
    for item in patterns:
        item = _object(item, "id", "name", "category", "regex", required=("id", "category", "regex"))
        if not identifier_valid(item["id"]) or item["id"] in seen or not _selectable(item["category"]):
            raise PolicyError("ORG_POLICY_INVALID")
        seen.add(item["id"])
        _text(item.get("name", item["id"]), 80)
        try:
            compile_pattern(item["regex"])
        except DictionaryError:
            raise PolicyError("ORG_POLICY_PATTERN_INVALID") from None
        compiled.append((item["id"], item["category"], item["regex"]))
    return {
        "policy_id": _text(data["policy_id"], 64) if identifier_valid(data["policy_id"]) else _bad(),
        "name": _text(data["name"], 120), "version": _int(data["version"], 1, 2**31 - 1),
        "profiles": parsed, "default_profile": default, "allow_profile_choice": choice,
        "restore_mode": mode, "restore_group": group, "restore_group_name": group_name,
        "audit_days": _int(retention.get("audit_days", 180), 1, MAX_AUDIT_DAYS), "patterns": compiled,
    }


def _selectable(category) -> bool:
    return type(category) is str and category in CATEGORIES and category not in REVIEW_ONLY


def _encode(data: dict) -> bytes:
    """Canonical input of a document; text that UTF-8 cannot carry (an unpaired surrogate) is invalid."""
    try:
        return json.dumps(data, ensure_ascii=False).encode("utf-8")
    except UnicodeError:
        raise PolicyError("ORG_POLICY_INVALID") from None


def _bad():
    raise PolicyError("ORG_POLICY_INVALID")


_KEYS = ("schema", "policy_id", "name", "version", "updated", "default_profile", "allow_profile_choice",
         "profiles", "restore", "retention", "patterns", "dictionary")


def _digest(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def parse_policy(raw: bytes, source: str) -> OrgPolicy:
    """Validate a deployable policy document (digests only) and compile its recognizers."""
    if type(raw) is not bytes or len(raw) > MAX_POLICY_BYTES:
        raise PolicyError("ORG_POLICY_INVALID")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeError, RecursionError):
        raise PolicyError("ORG_POLICY_INVALID") from None
    data = _object(data, *_KEYS, required=("schema", "policy_id", "name", "version", "profiles"))
    if data["schema"] != SCHEMA:
        raise PolicyError("ORG_POLICY_INVALID")
    _encode(data)
    common = _parse_common(data)
    dictionary = _object(data.get("dictionary", {"salt": "", "entries": []}), "salt", "entries")
    entries = dictionary.get("entries", [])
    salt_hex = dictionary.get("salt", "")
    if type(entries) is not list or len(entries) > MAX_ENTRIES or type(salt_hex) is not str or (
            entries and not re.fullmatch(r"[0-9a-f]{32}", salt_hex)):
        raise PolicyError("ORG_POLICY_INVALID")
    parsed_entries = []
    for entry in entries:
        entry = _object(entry, "d", "s", "c", "f", "w", required=("d", "s", "c", "w"))
        digests, starts, forms = entry["d"], entry["s"], entry.get("f", False)
        if (type(digests) is not list or not 1 <= len(digests) <= 6**MAX_FORM_WORDS or type(forms) is not bool
                or type(starts) is not list or not 1 <= len(starts) <= 6
                or any(type(item) is not str or not re.fullmatch(r"[0-9a-f]{32}", item) for item in digests + starts)):
            raise PolicyError("ORG_POLICY_INVALID")
        parsed_entries.append((tuple(digests), tuple(starts), entry["c"], forms, entry["w"]))
    patterns = common.pop("patterns")
    corporate = None
    if parsed_entries or patterns:
        try:
            corporate = build_rules(bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16),
                                    parsed_entries, patterns)
        except DictionaryError as error:
            raise PolicyError({"PATTERN_INVALID": "ORG_POLICY_PATTERN_INVALID",
                               "DICTIONARY_CONFLICT": "ORG_POLICY_TERM_CONFLICT"}.get(error.code, "ORG_POLICY_INVALID")) from None
    return OrgPolicy(**common, source=source, corporate=corporate, digest=_digest(data),
                     dictionary_entries=len(parsed_entries), pattern_count=len(patterns))


# Administrator source (plain dictionary) --------------------------------------------------------

def compile_source(source: dict) -> dict:
    """Turn an administrator's source policy into the deployable document (terms become digests)."""
    source = _object(source, "schema", "policy_id", "name", "version", "default_profile", "allow_profile_choice",
                     "profiles", "restore", "retention", "patterns", "dictionary",
                     required=("schema", "policy_id", "name", "version", "profiles"))
    if source["schema"] != SOURCE_SCHEMA:
        raise PolicyError("ORG_POLICY_INVALID")
    dictionary = _object(source.get("dictionary", {}), "salt", "terms", "sealed")
    salt_hex = dictionary.get("salt") or secrets.token_hex(16)
    if type(salt_hex) is not str or not re.fullmatch(r"[0-9a-f]{32}", salt_hex):
        raise PolicyError("ORG_POLICY_INVALID")
    salt = bytes.fromhex(salt_hex)
    terms = dictionary.get("terms", [])
    sealed = dictionary.get("sealed", [])
    if type(terms) is not list or type(sealed) is not list or len(terms) + len(sealed) > MAX_ENTRIES:
        raise PolicyError("ORG_POLICY_DICTIONARY_TOO_LARGE")
    entries = list(sealed)
    for term in terms:
        term = _object(term, "term", "category", "forms", required=("term", "category"))
        forms = term.get("forms", False)
        if type(forms) is not bool or not _selectable(term["category"]):
            raise PolicyError("ORG_POLICY_INVALID")
        try:
            words = term_words(term["term"])
        except DictionaryError:
            raise PolicyError("ORG_POLICY_TERM_INVALID") from None
        count = (len(words) + 1) // 2
        forms = forms and count <= MAX_FORM_WORDS
        entries.append({"d": phrase_digests(salt, words, forms), "s": start_digests(salt, words, forms),
                        "c": term["category"], "f": forms, "w": count})
    document = {key: value for key, value in source.items() if key not in ("schema", "dictionary")}
    document.update({"schema": SCHEMA, "updated": time.strftime("%Y-%m-%d"),
                     "dictionary": {"salt": salt_hex, "entries": entries}})
    parse_policy(_encode(document), "local")
    return document


def policy_from_source(source: dict, origin: str = "local") -> OrgPolicy:
    return parse_policy(json.dumps(compile_source(source), ensure_ascii=False).encode("utf-8"), origin)


def profile_document(profile: ProtectionProfile) -> dict:
    return {"id": profile.profile_id, "names": dict(profile.names), "categories": dict(profile.modes),
            "reversible": profile.reversible, "retention_days": profile.retention_days}


def template_source() -> dict:
    """A new administrator source with the practical department profiles."""
    return {
        "schema": SOURCE_SCHEMA, "policy_id": "organization", "name": "Организация", "version": 1,
        "default_profile": "general", "allow_profile_choice": True,
        "profiles": [profile_document(profile) for profile in template_profiles().values()],
        "restore": {"mode": "all"}, "retention": {"audit_days": 180}, "patterns": [],
        "dictionary": {"salt": secrets.token_hex(16), "terms": [], "sealed": []},
    }


def source_from_policy(raw: bytes) -> dict:
    """Import a deployable policy for editing: its dictionary stays sealed (digests cannot be read)."""
    parse_policy(raw, "local")
    data = json.loads(raw.decode("utf-8-sig"))
    dictionary = data.pop("dictionary", {"salt": "", "entries": []})
    data.pop("updated", None)
    data["schema"] = SOURCE_SCHEMA
    data["dictionary"] = {"salt": dictionary.get("salt") or secrets.token_hex(16), "terms": [],
                          "sealed": dictionary.get("entries", [])}
    return data


# Managed location and its trust check -------------------------------------------------------------

def _registry() -> tuple[str | None, bool]:
    """(PolicyFile, AllowLocalPolicy) from the machine policy key; absent values give (None, True)."""
    if os.name != "nt":
        return None, True
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _POLICY_KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
    except OSError:
        return None, True
    with key:
        values = {}
        for name in ("PolicyFile", "AllowLocalPolicy"):
            try:
                values[name] = winreg.QueryValueEx(key, name)
            except OSError:
                pass
    path = values.get("PolicyFile")
    allow = values.get("AllowLocalPolicy")
    return (str(path[0]) if path and path[1] in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else None,
            not (allow and allow[1] == winreg.REG_DWORD and allow[0] == 0))


def default_managed_path() -> Path | None:
    base = os.environ.get("ProgramData")
    return Path(base) / "PrivacyGuard" / "policy.json" if base and os.name == "nt" else None


_TRUSTED_SIDS = frozenset({
    "S-1-5-18",  # SYSTEM
    "S-1-5-32-544",  # Administrators
    "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464",  # TrustedInstaller
})
_CREATOR_OWNER = "S-1-3-0"
# Rights that let an account replace, rename, re-permission or delete the object.
_FILE_WRITE = 0x2 | 0x4 | 0x10 | 0x100 | 0x10000 | 0x40000 | 0x80000 | 0x10000000 | 0x40000000
_FOLDER_REPLACE = 0x40 | 0x10000 | 0x40000 | 0x80000 | 0x10000000 | 0x40000000


def _sid_text(pointer) -> str:
    """The S-1-… form of the SID at `pointer`; raises OSError."""
    import ctypes
    from ctypes import wintypes

    convert = ctypes.WinDLL("advapi32").ConvertSidToStringSidW
    convert.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    text = wintypes.LPWSTR()
    if not convert(pointer, ctypes.byref(text)):
        raise OSError("sid")
    try:
        return text.value
    finally:
        ctypes.WinDLL("kernel32").LocalFree(text)


def _security(path: Path):
    """(owner SID, [(ace type, flags, mask, SID)]) of a file or folder; raises OSError."""
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    owner, dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    advapi.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                                             ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                             ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                             ctypes.POINTER(ctypes.c_void_p)]
    status = advapi.GetNamedSecurityInfoW(str(path), 1, 0x1 | 0x4, ctypes.byref(owner), None,
                                          ctypes.byref(dacl), None, ctypes.byref(descriptor))
    if status != 0:
        raise OSError(status, "security")
    try:
        owner_sid = _sid_text(owner)
        if not dacl.value:
            return owner_sid, None  # A NULL DACL grants everyone full access.

        class ACL(ctypes.Structure):
            _fields_ = [("revision", ctypes.c_ubyte), ("sbz1", ctypes.c_ubyte), ("size", ctypes.c_ushort),
                        ("count", ctypes.c_ushort), ("sbz2", ctypes.c_ushort)]

        class ACE(ctypes.Structure):
            _fields_ = [("type", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("size", ctypes.c_ushort),
                        ("mask", wintypes.DWORD), ("sid", wintypes.DWORD)]

        acl = ACL.from_address(dacl.value)
        aces = []
        advapi.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        for index in range(acl.count):
            pointer = ctypes.c_void_p()
            if not advapi.GetAce(dacl, index, ctypes.byref(pointer)):
                raise OSError("ace")
            ace = ACE.from_address(pointer.value)
            sid = _sid_text(pointer.value + ACE.sid.offset) if ace.type in (0, 1) else ""
            aces.append((ace.type, ace.flags, ace.mask, sid))
        return owner_sid, aces
    finally:
        kernel.LocalFree(descriptor)


def trusted_location(path: Path) -> bool:
    """True when only SYSTEM, Administrators or TrustedInstaller can change `path` or its folders."""
    if os.name != "nt":
        return False
    try:
        path = Path(os.path.realpath(path))
        chain = [path, *path.parents]
        for depth, item in enumerate(chain):
            owner, aces = _security(item)
            if aces is None:
                return False
            if depth <= 1 and owner not in _TRUSTED_SIDS:
                return False
            rights = _FILE_WRITE if depth == 0 else _FOLDER_REPLACE
            for kind, flags, mask, sid in aces:
                if flags & 0x08:  # INHERIT_ONLY: does not apply to this object.
                    continue
                if kind == 0 and mask & rights and sid not in _TRUSTED_SIDS and sid != _CREATOR_OWNER:
                    return False
                if kind not in (0, 1):  # Object or callback ACEs are not expected on these folders.
                    return False
        return True
    except (OSError, ValueError):
        return False


def current_user_in_group(sid: str) -> bool:
    """Windows group membership of the current access token (CheckTokenMembership)."""
    if os.name != "nt" or not _SID.fullmatch(sid or ""):
        return False
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.c_void_p()
    if not advapi.ConvertStringSidToSidW(wintypes.LPCWSTR(sid), ctypes.byref(pointer)):
        return False
    try:
        member = wintypes.BOOL()
        if not advapi.CheckTokenMembership(None, pointer, ctypes.byref(member)):
            return False
        return bool(member.value)
    finally:
        ctypes.WinDLL("kernel32").LocalFree(pointer)


def resolve_group(name: str) -> str:
    """SID of a local or domain group name (LookupAccountName), for the administrator editor."""
    if os.name != "nt" or type(name) is not str or not 0 < len(name) <= 256:
        raise PolicyError("ORG_GROUP_NOT_FOUND")
    if _SID.fullmatch(name):
        return name
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    sid = ctypes.create_string_buffer(256)
    sid_size, domain_size = wintypes.DWORD(256), wintypes.DWORD(256)
    domain = ctypes.create_unicode_buffer(256)
    use = wintypes.DWORD()
    if not advapi.LookupAccountNameW(None, name, sid, ctypes.byref(sid_size), domain, ctypes.byref(domain_size),
                                     ctypes.byref(use)) or use.value not in (2, 4, 5):  # group, alias, well-known
        raise PolicyError("ORG_GROUP_NOT_FOUND")
    try:
        return _sid_text(sid)
    except OSError:
        raise PolicyError("ORG_GROUP_NOT_FOUND") from None


@dataclass(frozen=True, slots=True)
class ActivePolicy:
    policy: OrgPolicy | None
    error: str | None
    managed_path: str | None
    local_allowed: bool


def local_policy_path(home: Path) -> Path:
    return Path(home) / "organization" / "policy.json"


@lru_cache(maxsize=2)
def _parsed(raw: bytes, source: str) -> OrgPolicy:
    """A folder export reloads the policy for every file; a full dictionary takes over a second to parse."""
    return parse_policy(raw, source)


def load_active_policy(home: Path, *, registry=None, managed: Path | None | object = ...) -> ActivePolicy:
    """Find the policy in force. `registry` and `managed` replace the machine lookups in tests."""
    explicit, local_allowed = (registry or _registry)()
    path = Path(explicit) if explicit else (default_managed_path() if managed is ... else managed)
    if path is not None and (explicit or path.exists()):
        if not path.is_file():
            return ActivePolicy(None, "ORG_POLICY_UNAVAILABLE", str(path), False)
        if not trusted_location(path):
            return ActivePolicy(None, "ORG_POLICY_UNTRUSTED", str(path), False)
        try:
            return ActivePolicy(_parsed(path.read_bytes(), "managed"), None, str(path), False)
        except OSError:
            return ActivePolicy(None, "ORG_POLICY_UNAVAILABLE", str(path), False)
        except PolicyError as error:
            return ActivePolicy(None, error.code, str(path), False)
    local = local_policy_path(home)
    if local_allowed and local.is_file():
        try:
            return ActivePolicy(_parsed(local.read_bytes(), "local"), None, None, True)
        except (OSError, PolicyError):
            # A damaged personal policy must not silently fall back to weaker defaults.
            return ActivePolicy(None, "ORG_POLICY_INVALID", None, True)
    return ActivePolicy(BUILT_IN, None, None, local_allowed)


def write_policy(path: Path, document: dict) -> None:
    """Write a deployable document atomically (validated first)."""
    raw = json.dumps(document, ensure_ascii=False, indent=1).encode("utf-8")
    parse_policy(raw, "local")
    replace_file(path, raw)

