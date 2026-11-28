"""Reproducible Windows release package builder, Ed25519 signer, and fail-closed verifier (SR-13, ROADMAP 5).

    python installer/build_release.py build --out <dir>
    python installer/build_release.py keygen --private <priv.pem> --public <pub.pem>
    python installer/build_release.py sign --package <dir> --private-key <priv.pem> [--kind production|development]
    python installer/build_release.py verify --package <dir> --public-key <pub.pem> [--extract-to <dir>] [--allow-dev]

Produces a byte-reproducible ZIP archive (`PrivacyGuard-<version>-win64.zip`) and a SHA-256
manifest (`release-manifest.json`) covering the archive and every shipped file. Detached
Ed25519 signatures (`release-manifest.sig`) use `cryptography` (already pinned in the runtime
lock) so both the build pipeline and installed updater verify integrity offline without adding
dependencies. Windows Authenticode signing of `.ps1` scripts is handled by `installer/sign_release.ps1`.
"""

import argparse
import base64
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_SCHEMA = "privacyguard.release.v1"
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
RELEASE_ROOT_FILES = ("Установить PrivacyGuard.cmd", "README.md", "LICENSE")
RELEASE_DIRS = ("src/privacyguard", "installer")
EXCLUDED_INSTALLER_FILES = {"make_icon.py"}


class ReleaseVerificationError(RuntimeError):
    """Fail-closed release verification error carrying a stable code only."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(f"{code}: {detail}" if detail else code)


def _version() -> str:
    text = (ROOT / "src" / "privacyguard" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("unable to read __version__ from src/privacyguard/__init__.py")
    return match.group(1)


def _git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
        return out.stdout.strip()
    except Exception:
        return "unknown"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _release_files(root: Path = ROOT) -> list[tuple[str, Path]]:
    """Deterministic sorted list of (archive_posix_path, absolute_path) for a Windows release."""
    items: list[tuple[str, Path]] = []
    for name in RELEASE_ROOT_FILES:
        path = root / name
        if path.is_file():
            items.append((name, path))
    for folder in RELEASE_DIRS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue
            rel = path.relative_to(root).as_posix()
            if folder == "installer" and path.name in EXCLUDED_INSTALLER_FILES:
                continue
            items.append((rel, path))
    items.sort(key=lambda pair: pair[0])
    return items


def build_release(out_dir: Path, *, root: Path = ROOT, version: str | None = None,
                  commit: str | None = None) -> dict:
    """Build a reproducible ZIP archive and release-manifest.json in out_dir."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ver = version or _version()
    archive_name = f"PrivacyGuard-{ver}-win64.zip"
    archive_path = out_dir / archive_name

    files_meta: dict[str, dict] = {}
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, src in _release_files(root):
            data = src.read_bytes()
            files_meta[rel] = {"sha256": _sha256_bytes(data), "bytes": len(data)}
            info = zipfile.ZipInfo(filename=rel, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)

    archive_bytes = archive_path.read_bytes()
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "version": ver,
        "commit": commit if commit is not None else _git_commit(),
        "archive": {
            "filename": archive_name,
            "sha256": _sha256_bytes(archive_bytes),
            "bytes": len(archive_bytes),
        },
        "files": files_meta,
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    (out_dir / "release-manifest.json").write_bytes(manifest_bytes)
    return manifest


def keygen(private_path: Path, public_path: Path) -> str:
    """Generate an Ed25519 release signing keypair (PKCS8 unencrypted PEM + SubjectPublicKeyInfo PEM)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    pub_pem = pub.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    private_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    private_path.write_bytes(priv_pem)
    public_path.write_bytes(pub_pem)
    return _sha256_bytes(pub_pem)


def sign_package(package_dir: Path, private_key_path: Path, *, kind: str = "production") -> dict:
    """Sign release-manifest.json with an Ed25519 private key and write release-manifest.sig."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if kind not in {"production", "development"}:
        raise SystemExit("kind must be 'production' or 'development'")
    package_dir = Path(package_dir)
    manifest_path = package_dir / "release-manifest.json"
    if not manifest_path.is_file():
        raise ReleaseVerificationError("MANIFEST_MISSING")
    key = serialization.load_pem_private_key(Path(private_key_path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SystemExit("private key must be Ed25519")
    pub_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    manifest_bytes = manifest_path.read_bytes()
    payload = f"{kind}\n".encode("ascii") + manifest_bytes
    sig_bytes = key.sign(payload)
    envelope = {
        "schema": "privacyguard.signature.v1",
        "algorithm": "Ed25519",
        "kind": kind,
        "public_key_sha256": _sha256_bytes(pub_pem),
        "manifest_sha256": _sha256_bytes(manifest_bytes),
        "signature_b64": base64.b64encode(sig_bytes).decode("ascii"),
    }
    (package_dir / "release-manifest.sig").write_text(
        json.dumps(envelope, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return envelope


def _safe_extract_and_verify(archive_path: Path, expected_files: dict[str, dict], extract_to: Path | None) -> None:
    try:
        zf = zipfile.ZipFile(archive_path, "r")
    except zipfile.BadZipFile:
        raise ReleaseVerificationError("ARCHIVE_CORRUPTED") from None
    with zf:
        seen: set[str] = set()
        for info in zf.infolist():
            name = info.filename
            if info.is_dir():
                continue
            if name.startswith(("/", "\\")) or ".." in Path(name).parts or ":" in name:
                raise ReleaseVerificationError("PATH_TRAVERSAL", name)
            if name in seen:
                raise ReleaseVerificationError("DUPLICATE_ENTRY", name)
            if name not in expected_files:
                raise ReleaseVerificationError("UNEXPECTED_FILE", name)
            data = zf.read(info)
            spec = expected_files[name]
            if len(data) != spec.get("bytes") or _sha256_bytes(data) != spec.get("sha256"):
                raise ReleaseVerificationError("MANIFEST_MISMATCH", name)
            seen.add(name)
            if extract_to is not None:
                target = (extract_to / name).resolve()
                if not target.is_relative_to(extract_to.resolve()):
                    raise ReleaseVerificationError("PATH_TRAVERSAL", name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        if seen != set(expected_files):
            missing = sorted(set(expected_files) - seen)
            raise ReleaseVerificationError("MANIFEST_MISSING_FILE", missing[0])


def verify_package(package_dir: Path, public_key_path: Path, *, allow_dev: bool = False,
                   extract_to: Path | None = None) -> dict:
    """Fail-closed verification of signature, manifest, archive SHA-256, and every contained file."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    package_dir = Path(package_dir)
    manifest_path = package_dir / "release-manifest.json"
    sig_path = package_dir / "release-manifest.sig"
    if not manifest_path.is_file():
        raise ReleaseVerificationError("MANIFEST_MISSING")
    if not sig_path.is_file():
        raise ReleaseVerificationError("UNSIGNED")
    try:
        pub_pem = Path(public_key_path).read_bytes()
        pub_key = serialization.load_pem_public_key(pub_pem)
        if not isinstance(pub_key, Ed25519PublicKey):
            raise ReleaseVerificationError("KEY_INVALID")
    except ReleaseVerificationError:
        raise
    except Exception:
        raise ReleaseVerificationError("KEY_INVALID") from None

    try:
        envelope = json.loads(sig_path.read_text(encoding="utf-8"))
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except Exception:
        raise ReleaseVerificationError("MANIFEST_INVALID") from None

    if envelope.get("schema") != "privacyguard.signature.v1" or envelope.get("algorithm") != "Ed25519":
        raise ReleaseVerificationError("SIGNATURE_INVALID")
    kind = envelope.get("kind")
    if kind not in {"production", "development"}:
        raise ReleaseVerificationError("SIGNATURE_INVALID")
    if kind == "development" and not allow_dev:
        raise ReleaseVerificationError("DEV_SIGNATURE_REFUSED")
    if envelope.get("public_key_sha256") != _sha256_bytes(pub_pem):
        raise ReleaseVerificationError("SIGNER_UNTRUSTED")
    if envelope.get("manifest_sha256") != _sha256_bytes(manifest_bytes):
        raise ReleaseVerificationError("SIGNATURE_INVALID")
    try:
        sig_bytes = base64.b64decode(envelope["signature_b64"], validate=True)
        pub_key.verify(sig_bytes, f"{kind}\n".encode("ascii") + manifest_bytes)
    except (InvalidSignature, KeyError, ValueError):
        raise ReleaseVerificationError("SIGNATURE_INVALID") from None

    if manifest.get("schema") != MANIFEST_SCHEMA or not isinstance(manifest.get("files"), dict):
        raise ReleaseVerificationError("MANIFEST_INVALID")
    archive_info = manifest.get("archive") or {}
    filename = archive_info.get("filename")
    if not isinstance(filename, str) or "/" in filename or "\\" in filename or ".." in filename:
        raise ReleaseVerificationError("MANIFEST_INVALID")
    archive_path = package_dir / filename
    if not archive_path.is_file():
        raise ReleaseVerificationError("ARCHIVE_MISSING")
    archive_bytes = archive_path.read_bytes()
    if len(archive_bytes) != archive_info.get("bytes") or _sha256_bytes(archive_bytes) != archive_info.get("sha256"):
        raise ReleaseVerificationError("ARCHIVE_CORRUPTED")

    if extract_to is not None:
        extract_to = Path(extract_to)
        extract_to.mkdir(parents=True, exist_ok=True)
    _safe_extract_and_verify(archive_path, manifest["files"], extract_to)
    return {"ok": True, "version": manifest["version"], "kind": kind, "files": len(manifest["files"]),
            "archive_sha256": archive_info["sha256"], "public_key_sha256": envelope["public_key_sha256"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Build reproducible ZIP and release-manifest.json")
    p_build.add_argument("--out", type=Path, required=True)

    p_keygen = sub.add_parser("keygen", help="Generate Ed25519 release signing keypair")
    p_keygen.add_argument("--private", type=Path, required=True)
    p_keygen.add_argument("--public", type=Path, required=True)

    p_sign = sub.add_parser("sign", help="Sign release-manifest.json with Ed25519")
    p_sign.add_argument("--package", type=Path, required=True)
    p_sign.add_argument("--private-key", type=Path, required=True)
    p_sign.add_argument("--kind", choices=("production", "development"), default="production")

    p_verify = sub.add_parser("verify", help="Verify signed release package fail-closed")
    p_verify.add_argument("--package", type=Path, required=True)
    p_verify.add_argument("--public-key", type=Path, required=True)
    p_verify.add_argument("--extract-to", type=Path, default=None)
    p_verify.add_argument("--allow-dev", action="store_true")

    args = parser.parse_args()
    try:
        if args.command == "build":
            result = build_release(args.out)
            print(json.dumps({"version": result["version"], "archive": result["archive"],
                              "files": len(result["files"])}, indent=2))
        elif args.command == "keygen":
            fp = keygen(args.private, args.public)
            print(json.dumps({"public_key_sha256": fp}, indent=2))
        elif args.command == "sign":
            env = sign_package(args.package, args.private_key, kind=args.kind)
            print(json.dumps(env, indent=2))
        elif args.command == "verify":
            res = verify_package(args.package, args.public_key, allow_dev=args.allow_dev, extract_to=args.extract_to)
            print(json.dumps(res, indent=2))
        return 0
    except ReleaseVerificationError as exc:
        print(json.dumps({"ok": False, "code": exc.code}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
