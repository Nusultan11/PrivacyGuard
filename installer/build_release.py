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
import getpass
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import tomllib
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_SCHEMA = "privacyguard.release.v1"
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
INSTALLER_SCRIPTS = ("install.ps1", "lifecycle.ps1", "uninstall.ps1", "update.ps1", "detect.ps1", "sign_release.ps1")
RELEASE_INSTALLER_FILES = (*INSTALLER_SCRIPTS, "build_release.py", "requirements.lock", "privacyguard.ico")
AUTHENTICODE_START = "# SIG # Begin signature block"
ROSLYN_PACKAGE_SHA256 = "fe24ef31a6ffcb7c49383d2fd362763dee291ad9b9d98cc0c19ef80203b99ebc"


class ReleaseVerificationError(RuntimeError):
    """Fail-closed release verification error carrying a stable code only."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(f"{code}: {detail}" if detail else code)


def _version(root: Path) -> str:
    text = (root / "src" / "privacyguard" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("unable to read __version__ from src/privacyguard/__init__.py")
    return match.group(1)


def _git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _release_files(root: Path = ROOT) -> list[tuple[str, Path]]:
    """Deterministic sorted list of (archive_posix_path, absolute_path) for a Windows release."""
    items: list[tuple[str, Path]] = []
    candidates = [root / "installer" / name for name in RELEASE_INSTALLER_FILES]
    candidates.extend((root / "src" / "privacyguard").rglob("*"))
    for path in candidates:
        if not path.is_file() or "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        items.append((path.relative_to(root).as_posix(), path))
    items.sort(key=lambda pair: pair[0])
    return items


def _script_text(data: bytes) -> str:
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return data.decode(encoding).replace("\r\n", "\n")


def build_release(out_dir: Path, *, root: Path, commit: str, version: str | None = None,
                  tree: str | None = None, signed_from: Path | None = None) -> dict:
    """Build a reproducible ZIP archive and release-manifest.json in out_dir."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ver = version or _version(root)
    archive_name = f"PrivacyGuard-{ver}-win64.zip"
    archive_path = out_dir / archive_name

    files_meta: dict[str, dict] = {}
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, src in _release_files(root):
            data = src.read_bytes()
            if src.suffix == ".ps1":
                source = _script_text(data)
                if signed_from is None:
                    data = source.replace("\n", "\r\n").encode("utf-8-sig")
                else:
                    data = (signed_from / rel).read_bytes()
                    body, separator, _ = _script_text(data).partition("\n" + AUTHENTICODE_START)
                    if not separator or body.rstrip("\n") != source.rstrip("\n"):
                        raise ReleaseVerificationError("SIGNED_SOURCE_MISMATCH", rel)
            files_meta[rel] = {"sha256": _sha256_bytes(data), "bytes": len(data)}
            info = zipfile.ZipInfo(filename=rel, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0o644 << 16
            zf.writestr(info, data, compresslevel=9)

    archive_bytes = archive_path.read_bytes()
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "version": ver,
        "commit": commit,
        "tree": tree,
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


def build_committed_release(out_dir: Path, signed_from: Path | None = None) -> dict:
    if _git("status", "--porcelain", "--untracked-files=all"):
        raise ReleaseVerificationError("SOURCE_DIRTY")
    commit = _git("rev-parse", "HEAD").decode("ascii").strip()
    tree = _git("rev-parse", f"{commit}^{{tree}}").decode("ascii").strip()
    with tempfile.TemporaryDirectory(prefix="PrivacyGuardSource-") as temp:
        source = Path(temp)
        archive = source / "source.zip"
        _git("archive", "--format=zip", f"--output={archive}", commit, "installer", "src/privacyguard", "pyproject.toml")
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(source)
        version = _version(source)
        metadata = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))
        install = _script_text((source / "installer" / "install.ps1").read_bytes())
        if (not re.fullmatch(r"\d+\.\d+\.\d+", version) or metadata["project"]["version"] != version
                or not re.search(rf"^\$Version = '{re.escape(version)}'$", install, re.MULTILINE)):
            raise ReleaseVerificationError("SOURCE_VERSION_MISMATCH")
        for name in RELEASE_INSTALLER_FILES:
            if not (source / "installer" / name).is_file():
                raise ReleaseVerificationError("SOURCE_FILE_MISSING", name)
        return build_release(out_dir, root=source, commit=commit, version=version, tree=tree, signed_from=signed_from)


def keygen(private_path: Path, public_path: Path, *, password: bytes | None = None) -> str:
    """Generate an Ed25519 release signing keypair (encrypted PKCS8 PEM when password is given)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    encryption = (serialization.BestAvailableEncryption(password) if password
                  else serialization.NoEncryption())
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        encryption,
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


def sign_package(package_dir: Path, private_key_path: Path, *, kind: str = "production",
                 password: bytes | None = None) -> dict:
    """Sign release-manifest.json with an Ed25519 private key and write release-manifest.sig."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if kind not in {"production", "development"}:
        raise SystemExit("kind must be 'production' or 'development'")
    package_dir = Path(package_dir)
    manifest_path = package_dir / "release-manifest.json"
    if not manifest_path.is_file():
        raise ReleaseVerificationError("MANIFEST_MISSING")
    key = serialization.load_pem_private_key(Path(private_key_path).read_bytes(), password=password)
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


def _safe_extract_and_verify(archive_bytes: bytes, expected_files: dict[str, dict], extract_to: Path | None) -> None:
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive_bytes), "r")
    except zipfile.BadZipFile:
        raise ReleaseVerificationError("ARCHIVE_CORRUPTED") from None
    with zf:
        seen: set[str] = set()
        for info in zf.infolist():
            name = info.filename
            parts = name.split("/")
            if ("\\" in name or any(not part or part.endswith((".", " ")) or
                    re.search(r'[<>:"|?*\x00-\x1f]', part) or
                    re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", part.split(".")[0], re.I)
                    for part in parts)):
                raise ReleaseVerificationError("PATH_TRAVERSAL", name)
            if name.casefold() in seen:
                raise ReleaseVerificationError("DUPLICATE_ENTRY", name)
            if name not in expected_files:
                raise ReleaseVerificationError("UNEXPECTED_FILE", name)
            data = zf.read(info)
            spec = expected_files[name]
            if len(data) != spec.get("bytes") or _sha256_bytes(data) != spec.get("sha256"):
                raise ReleaseVerificationError("MANIFEST_MISMATCH", name)
            seen.add(name.casefold())
            if extract_to is not None:
                target = (extract_to / name).resolve()
                if not target.is_relative_to(extract_to.resolve()):
                    raise ReleaseVerificationError("PATH_TRAVERSAL", name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as output:
                    output.write(data)
        if len(seen) != len(expected_files):
            missing = sorted(name for name in expected_files if name.casefold() not in seen)
            if not missing:
                raise ReleaseVerificationError("DUPLICATE_ENTRY")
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

    if not isinstance(envelope, dict) or envelope.get("schema") != "privacyguard.signature.v1" or envelope.get("algorithm") != "Ed25519":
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

    if (not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA
            or not isinstance(manifest.get("files"), dict) or not isinstance(manifest.get("version"), str)
            or not re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])):
        raise ReleaseVerificationError("MANIFEST_INVALID")
    archive_info = manifest.get("archive")
    if not isinstance(archive_info, dict) or not isinstance(manifest.get("commit"), str):
        raise ReleaseVerificationError("MANIFEST_INVALID")
    filename = archive_info.get("filename")
    if filename != f'PrivacyGuard-{manifest["version"]}-win64.zip':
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
        if extract_to.is_symlink() or extract_to.is_junction() or any(extract_to.iterdir()):
            raise ReleaseVerificationError("EXTRACTION_DESTINATION_NOT_EMPTY")
    _safe_extract_and_verify(archive_bytes, manifest["files"], extract_to)
    return {"ok": True, "version": manifest["version"], "commit": manifest["commit"], "tree": manifest.get("tree"),
            "kind": kind, "files": len(manifest["files"]),
            "archive_sha256": archive_info["sha256"], "manifest_sha256": envelope["manifest_sha256"],
            "public_key_sha256": envelope["public_key_sha256"]}


def _verify_windows_scripts(source: Path, thumbprint: str) -> None:
    if os.name != "nt" or not re.fullmatch(r"[a-fA-F0-9]{40}", thumbprint):
        raise ReleaseVerificationError("PRODUCTION_SIGNER_REQUIRED")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}
    result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-File",
                             str(ROOT / "installer/sign_release.ps1"), "-VerifyOnly", "-TargetDir", str(source),
                             "-ExpectedThumbprint", thumbprint], env=env, capture_output=True)
    if result.returncode != 0:
        raise ReleaseVerificationError("AUTHENTICODE_INVALID")


def _assert_committed_package(package: Path, source: Path, *, signed: bool) -> dict:
    manifest = json.loads((package / "release-manifest.json").read_bytes())
    with tempfile.TemporaryDirectory(prefix="PrivacyGuardRebuild-") as output:
        rebuilt = build_committed_release(Path(output), signed_from=source if signed else None)
    if rebuilt != manifest:
        raise ReleaseVerificationError("PACKAGE_SOURCE_MISMATCH")
    return rebuilt


def build_setup(package: Path, key: Path, output: Path, compiler_package: Path, *, thumbprint: str = "",
                development: bool = False) -> dict:
    """Embed the verified archive in a deterministic, as-invoker Windows executable."""
    package, output = package.resolve(), output.resolve()
    compiler_bytes = compiler_package.read_bytes()
    if _sha256_bytes(compiler_bytes) != ROSLYN_PACKAGE_SHA256:
        raise ReleaseVerificationError("COMPILER_HASH_MISMATCH")
    with tempfile.TemporaryDirectory(prefix="PrivacyGuardBundle-") as temp:
        work = Path(temp)
        tools = work / "tools"
        with zipfile.ZipFile(io.BytesIO(compiler_bytes)) as zf:
            zf.extractall(tools)
        compiler = tools / "tasks/net472/csc.exe"
        source = work / "extracted"
        verified = verify_package(package, key, allow_dev=development, extract_to=source)
        if development != (verified["kind"] == "development") or (development and thumbprint):
            raise ReleaseVerificationError("SIGNING_MODE_MISMATCH")
        if not development:
            _verify_windows_scripts(source, thumbprint)
        manifest = _assert_committed_package(package, source, signed=not development)
        archive = package / manifest["archive"]["filename"]
        payload = work / "payload.zip"
        data = archive.read_bytes()
        if _sha256_bytes(data) != verified["archive_sha256"]:
            raise ReleaseVerificationError("ARCHIVE_CORRUPTED")
        payload.write_bytes(data)
        (work / "publisher.txt").write_bytes(thumbprint.upper().encode("ascii"))
        (work / "source.cs").write_bytes(_git("show", f'{manifest["commit"]}:installer/setup.cs'))
        metadata = (package / "release-manifest.json").read_bytes()
        if _sha256_bytes(metadata) != verified["manifest_sha256"]:
            raise ReleaseVerificationError("MANIFEST_MISMATCH")
        (work / "manifest.json").write_bytes(metadata)
        native = work / "PrivacyGuard-Setup.exe"
        # Compile against in-box .NET Framework assemblies, not an additional installed runtime.
        framework = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319"
        refs = ["mscorlib.dll", "System.dll", "System.IO.Compression.dll", "System.IO.Compression.FileSystem.dll"]
        command = [str(compiler), "/nologo", "/noconfig", "/nostdlib+", "/deterministic+", "/optimize+", "/target:exe",
                   "/platform:x64", "/codepage:65001", f"/pathmap:{work}=/_/", f"/out:{native}",
                   *(f"/reference:{framework / ref}" for ref in refs),
                   f"/win32icon:{source / 'installer/privacyguard.ico'}",
                   f"/resource:{payload},PrivacyGuard.Payload", "/resource:publisher.txt,PrivacyGuard.Publisher",
                   "/resource:manifest.json,PrivacyGuard.Manifest", "source.cs"]
        subprocess.run(command, cwd=work, check=True)
        output.parent.mkdir(parents=True, exist_ok=True)
        setup_data = native.read_bytes()
        output.write_bytes(setup_data)
    return {"commit": manifest["commit"], "tree": manifest["tree"], "archive_sha256": verified["archive_sha256"],
            "setup_unsigned_sha256": _sha256_bytes(setup_data), "roslyn_package_sha256": ROSLYN_PACKAGE_SHA256,
            "framework_sha256": {ref: _sha256_bytes((framework / ref).read_bytes()) for ref in refs},
            "python": sys.version.split()[0], "zlib": zlib.ZLIB_RUNTIME_VERSION}


def _setup_signature_fields(data: bytes) -> tuple[int, int, int, int]:
    """Locate the PE32+ checksum and Authenticode certificate directory."""
    if len(data) < 64 or data[:2] != b"MZ":
        raise ReleaseVerificationError("SETUP_FORMAT_INVALID")
    pe, = struct.unpack_from("<I", data, 60)
    optional = pe + 24
    if optional + 152 > len(data) or data[pe:pe + 6] != b"PE\x00\x00\x64\x86":
        raise ReleaseVerificationError("SETUP_FORMAT_INVALID")
    size, = struct.unpack_from("<H", data, pe + 20)
    magic, = struct.unpack_from("<H", data, optional)
    directories, = struct.unpack_from("<I", data, optional + 108)
    if size < 152 or magic != 0x20B or directories < 5:
        raise ReleaseVerificationError("SETUP_FORMAT_INVALID")
    certificate = optional + 144
    position, length = struct.unpack_from("<II", data, certificate)
    return optional + 64, certificate, position, length


def verify_setup_bytes(unsigned: Path, signed: Path) -> dict:
    """Compare an independently rebuilt PE and the final signed PE outside Authenticode fields."""
    original, final = unsigned.read_bytes(), signed.read_bytes()
    checksum, directory, no_position, no_length = _setup_signature_fields(original)
    final_checksum, final_directory, position, length = _setup_signature_fields(final)
    boundary = (len(original) + 7) & ~7
    if (no_position or no_length or (checksum, directory) != (final_checksum, final_directory)
            or position != boundary or length < 8 or position + length != len(final)
            or any(final[len(original):boundary])):
        raise ReleaseVerificationError("SETUP_SIGNATURE_LAYOUT_MISMATCH")
    if (original[:checksum] != final[:checksum] or original[checksum + 4:directory] != final[checksum + 4:directory]
            or original[directory + 8:] != final[directory + 8:len(original)]):
        raise ReleaseVerificationError("SETUP_PAYLOAD_MISMATCH")
    return {"payload_matches_unsigned": True, "setup_unsigned_sha256": _sha256_bytes(original),
            "setup_signed_sha256": _sha256_bytes(final)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Build reproducible ZIP and release-manifest.json")
    p_build.add_argument("--out", type=Path, required=True)
    p_build.add_argument("--signed-from", type=Path)

    p_keygen = sub.add_parser("keygen", help="Generate Ed25519 release signing keypair")
    p_keygen.add_argument("--private", type=Path, required=True)
    p_keygen.add_argument("--public", type=Path, required=True)

    p_sign = sub.add_parser("sign", help="Sign release-manifest.json with Ed25519")
    p_sign.add_argument("--package", type=Path, required=True)
    p_sign.add_argument("--private-key", type=Path, required=True)
    p_sign.add_argument("--kind", choices=("production", "development"), required=True)
    p_sign.add_argument("--expected-thumbprint", default="")

    p_setup = sub.add_parser("setup", help="Build the Authenticode-signable Windows setup executable")
    p_setup.add_argument("--package", type=Path, required=True)
    p_setup.add_argument("--public-key", type=Path, required=True)
    p_setup.add_argument("--out", type=Path, required=True)
    p_setup.add_argument("--compiler-package", type=Path, required=True, help="Pinned Microsoft.Net.Compilers.Toolset package")
    p_setup.add_argument("--expected-thumbprint", default="")
    p_setup.add_argument("--development", action="store_true")

    p_compare = sub.add_parser("verify-setup-bytes", help="Compare the final signed Setup with an independent unsigned build")
    p_compare.add_argument("--unsigned", type=Path, required=True)
    p_compare.add_argument("--signed", type=Path, required=True)

    p_verify = sub.add_parser("verify", help="Verify signed release package fail-closed")
    p_verify.add_argument("--package", type=Path, required=True)
    p_verify.add_argument("--public-key", type=Path, required=True)
    p_verify.add_argument("--extract-to", type=Path, default=None)
    p_verify.add_argument("--allow-dev", action="store_true")

    args = parser.parse_args()
    try:
        if args.command == "build":
            result = build_committed_release(args.out, args.signed_from)
            print(json.dumps({"version": result["version"], "archive": result["archive"],
                              "files": len(result["files"])}, indent=2))
        elif args.command == "keygen":
            fp = keygen(args.private, args.public)
            print(json.dumps({"public_key_sha256": fp}, indent=2))
        elif args.command == "sign":
            password = None
            if args.kind == "production":
                private = args.private_key.resolve()
                if private.is_relative_to(ROOT) or private.is_relative_to(args.package.resolve()):
                    raise ReleaseVerificationError("SIGNING_KEY_LOCATION_REFUSED")
                with tempfile.TemporaryDirectory(prefix="PrivacyGuardSigning-") as temp:
                    extracted = Path(temp)
                    metadata = json.loads((args.package / "release-manifest.json").read_bytes())
                    archive = args.package / f'PrivacyGuard-{_version(ROOT)}-win64.zip'
                    _safe_extract_and_verify(archive.read_bytes(), metadata["files"], extracted)
                    _verify_windows_scripts(extracted, args.expected_thumbprint)
                    _assert_committed_package(args.package, extracted, signed=True)
                if not sys.stdin.isatty():
                    raise ReleaseVerificationError("INTERACTIVE_SIGNING_REQUIRED")
                password = getpass.getpass("Production Ed25519 key passphrase: ").encode("utf-8")
                if not password:
                    raise ReleaseVerificationError("ENCRYPTED_SIGNING_KEY_REQUIRED")
            env = sign_package(args.package, args.private_key, kind=args.kind, password=password)
            print(json.dumps(env, indent=2))
        elif args.command == "setup":
            print(json.dumps(build_setup(args.package, args.public_key, args.out, args.compiler_package,
                                         thumbprint=args.expected_thumbprint, development=args.development), indent=2))
        elif args.command == "verify-setup-bytes":
            print(json.dumps(verify_setup_bytes(args.unsigned, args.signed), indent=2))
        elif args.command == "verify":
            res = verify_package(args.package, args.public_key, allow_dev=args.allow_dev, extract_to=args.extract_to)
            print(json.dumps(res, indent=2))
        return 0
    except ReleaseVerificationError as exc:
        print(json.dumps({"ok": False, "code": exc.code}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
