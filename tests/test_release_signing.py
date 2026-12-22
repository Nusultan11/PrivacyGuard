"""Reproducible release build, cryptographic signature verification, and updater rollback tests (SR-13, ROADMAP 5)."""

import json
import os
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "installer"))

import build_release  # noqa: E402

# Windows PowerShell 5.1 started from PowerShell 7 inherits its module path and then lacks the
# Certificate provider; without PSModulePath it builds its own default path.
_PS_ENV = {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}


def _mini_tree(tmp_path: Path) -> Path:
    tree = tmp_path / "repo"
    (tree / "src" / "privacyguard").mkdir(parents=True)
    (tree / "src" / "privacyguard" / "__init__.py").write_text('__version__ = "1.5.0"\n', encoding="utf-8")
    (tree / "installer").mkdir()
    (tree / "installer" / "install.ps1").write_text("Write-Host 'install'\r\nexit 0\r\n", encoding="utf-8")
    (tree / "installer" / "lifecycle.ps1").write_text("# lifecycle\n", encoding="utf-8")
    (tree / "installer" / "uninstall.ps1").write_text("Write-Host 'uninstall'\r\nexit 0\r\n", encoding="utf-8")
    (tree / "installer" / "update.ps1").write_text("Write-Host 'update'\r\nexit 0\r\n", encoding="utf-8")
    (tree / "installer" / "sign_release.ps1").write_text("Write-Host 'sign'\r\nexit 0\r\n", encoding="utf-8")
    (tree / "Установить PrivacyGuard.cmd").write_text("@echo off\r\n", encoding="utf-8")
    return tree


def test_release_build_is_byte_reproducible(tmp_path):
    tree = _mini_tree(tmp_path)
    out1, out2 = tmp_path / "r1", tmp_path / "r2"
    m1 = build_release.build_release(out1, root=tree, version="1.5.0", commit="a" * 40)
    m2 = build_release.build_release(out2, root=tree, version="1.5.0", commit="a" * 40)
    assert m1 == m2
    z1 = (out1 / m1["archive"]["filename"]).read_bytes()
    z2 = (out2 / m2["archive"]["filename"]).read_bytes()
    assert z1 == z2
    assert not any(name.endswith(".cmd") for name in m1["files"])


def test_ed25519_signing_and_fail_closed_tamper_rejections(tmp_path):
    tree = _mini_tree(tmp_path)
    pkg = tmp_path / "pkg"
    manifest = build_release.build_release(pkg, root=tree, version="1.5.0", commit="a" * 40)
    priv, pub = tmp_path / "keys" / "release.key", tmp_path / "keys" / "release.pub"
    other_priv, other_pub = tmp_path / "keys" / "other.key", tmp_path / "keys" / "other.pub"
    build_release.keygen(priv, pub)
    build_release.keygen(other_priv, other_pub)

    # 1. Unsigned package refused
    with pytest.raises(build_release.ReleaseVerificationError) as err:
        build_release.verify_package(pkg, pub)
    assert err.value.code == "UNSIGNED"

    # 2. Development signature refused unless allow_dev=True
    build_release.sign_package(pkg, priv, kind="development")
    with pytest.raises(build_release.ReleaseVerificationError) as err:
        build_release.verify_package(pkg, pub)
    assert err.value.code == "DEV_SIGNATURE_REFUSED"
    extracted = tmp_path / "extracted_dev"
    ok = build_release.verify_package(pkg, pub, allow_dev=True, extract_to=extracted)
    assert ok["ok"] and ok["version"] == "1.5.0" and (extracted / "installer" / "install.ps1").is_file()

    # 3. Production signature accepted; wrong public key refused
    build_release.sign_package(pkg, priv, kind="production")
    assert build_release.verify_package(pkg, pub)["ok"]
    with pytest.raises(build_release.ReleaseVerificationError) as err:
        build_release.verify_package(pkg, other_pub)
    assert err.value.code == "SIGNER_UNTRUSTED"

    # 4. Tampered manifest rejected
    mpath = pkg / "release-manifest.json"
    orig_manifest = mpath.read_bytes()
    mpath.write_bytes(orig_manifest.replace(b"1.5.0", b"9.9.9"))
    with pytest.raises(build_release.ReleaseVerificationError) as err:
        build_release.verify_package(pkg, pub)
    assert err.value.code == "SIGNATURE_INVALID"
    mpath.write_bytes(orig_manifest)

    # 5. Tampered archive rejected
    apath = pkg / manifest["archive"]["filename"]
    orig_archive = apath.read_bytes()
    apath.write_bytes(orig_archive[:-1] + bytes([orig_archive[-1] ^ 0xFF]))
    with pytest.raises(build_release.ReleaseVerificationError) as err:
        build_release.verify_package(pkg, pub)
    assert err.value.code == "ARCHIVE_CORRUPTED"
    apath.write_bytes(orig_archive)

    # 6. Extra injected file inside re-signed archive rejected against manifest
    with zipfile.ZipFile(apath, "a") as zf:
        zf.writestr("src/privacyguard/injected.py", b"evil")
    data = apath.read_bytes()
    tampered_manifest = json.loads(orig_manifest.decode("utf-8"))
    tampered_manifest["archive"]["bytes"] = len(data)
    tampered_manifest["archive"]["sha256"] = build_release._sha256_bytes(data)
    mpath.write_text(json.dumps(tampered_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    build_release.sign_package(pkg, priv, kind="production")
    with pytest.raises(build_release.ReleaseVerificationError) as err:
        build_release.verify_package(pkg, pub)
    assert err.value.code == "UNEXPECTED_FILE"


def test_signed_setup_payload_comparison_excludes_only_signing_fields(tmp_path):
    pe = bytearray(513)
    pe[:2] = b"MZ"
    struct.pack_into("<I", pe, 60, 64)
    pe[64:70] = b"PE\x00\x00\x64\x86"
    struct.pack_into("<H", pe, 84, 240)
    struct.pack_into("<H", pe, 88, 0x20B)
    struct.pack_into("<I", pe, 196, 16)
    unsigned = tmp_path / "unsigned.exe"
    unsigned.write_bytes(pe)
    signed = tmp_path / "signed.exe"
    signed.write_bytes(pe)
    with pytest.raises(build_release.ReleaseVerificationError, match="SETUP_SIGNATURE_LAYOUT_MISMATCH"):
        build_release.verify_setup_bytes(unsigned, signed)

    struct.pack_into("<I", pe, 152, 123)
    struct.pack_into("<II", pe, 232, 520, 16)
    pe.extend(bytes(23))  # Seven bytes of alignment padding and sixteen certificate-table bytes.
    signed.write_bytes(pe)
    assert build_release.verify_setup_bytes(unsigned, signed)["payload_matches_unsigned"]
    pe[512] = 1
    signed.write_bytes(pe)
    with pytest.raises(build_release.ReleaseVerificationError, match="SETUP_PAYLOAD_MISMATCH"):
        build_release.verify_setup_bytes(unsigned, signed)


@pytest.mark.skipif(os.name != "nt", reason="Windows Authenticode and PowerShell updater checks")
def test_authenticode_signing_and_updater_rejects_downgrade_and_rolls_back(tmp_path):
    tree = _mini_tree(tmp_path)
    # Copy real sign_release.ps1 into tree so Authenticode signing exercises the real script
    shutil.copy2(ROOT / "installer" / "sign_release.ps1", tree / "installer" / "sign_release.ps1")

    sign_script = ROOT / "installer" / "sign_release.ps1"
    # Verify unsigned fails
    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(sign_script),
         "-TargetDir", str(tree), "-VerifyOnly"],
        capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
    )
    assert res.returncode != 0

    # Sign with ephemeral development self-signed certificate and clean up cert afterwards
    thumbprint = None
    try:
        signed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(sign_script),
             "-TargetDir", str(tree), "-DevSelfSigned"],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert signed.returncode == 0, signed.stdout + signed.stderr
        entries = json.loads(signed.stdout)
        thumbprint = entries[0]["thumbprint"]
        assert all(e["subject"] == "CN=PrivacyGuard Development Test (NOT FOR PRODUCTION)" for e in entries)

        unsigned_tree = _mini_tree(tmp_path / "unsigned")
        shutil.copy2(ROOT / "installer/sign_release.ps1", unsigned_tree / "installer/sign_release.ps1")
        package = tmp_path / "signed-source"
        build_release.build_release(package, root=unsigned_tree, commit="a" * 40, signed_from=tree)

        # Must FAIL verification without -AllowDevCertificate (never misrepresent dev cert as production!)
        prod_check = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(sign_script),
             "-TargetDir", str(tree), "-VerifyOnly", "-ExpectedThumbprint", thumbprint],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert prod_check.returncode != 0

        # A matching development thumbprint does not override Windows trust.
        dev_check = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(sign_script),
             "-TargetDir", str(tree), "-VerifyOnly", "-AllowDevCertificate", "-ExpectedThumbprint", thumbprint],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert dev_check.returncode != 0
        assert all(not entry["ok"] and entry["thumbprint"] == thumbprint for entry in json.loads(dev_check.stdout))

        # A valid signature on the remaining scripts cannot authorize an incomplete release.
        missing_script = tree / "installer" / "uninstall.ps1"
        signed_bytes = missing_script.read_bytes()
        missing_script.unlink()
        missing = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(sign_script),
             "-TargetDir", str(tree), "-VerifyOnly", "-AllowDevCertificate", "-ExpectedThumbprint", thumbprint],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        # PowerShell wraps its error text at the console width, so the checkout path moves the line breaks.
        assert missing.returncode != 0 and "uninstall.ps1" in "".join(missing.stderr.split())
        missing_script.write_bytes(signed_bytes)

        # RequireTimestamp must fail on a non-timestamped dev signature
        ts_check = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(sign_script),
             "-TargetDir", str(tree), "-VerifyOnly", "-AllowDevCertificate", "-ExpectedThumbprint", thumbprint,
             "-RequireTimestamp"],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert ts_check.returncode != 0

        # Modifying a signed script must break verification even with -AllowDevCertificate
        (tree / "installer" / "install.ps1").write_text("# tampered\r\nexit 0\r\n", encoding="utf-8")
        tamper_check = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(sign_script),
             "-TargetDir", str(tree), "-VerifyOnly", "-AllowDevCertificate", "-ExpectedThumbprint", thumbprint],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert tamper_check.returncode != 0
        with pytest.raises(build_release.ReleaseVerificationError, match="SIGNED_SOURCE_MISMATCH"):
            build_release.build_release(package, root=unsigned_tree, commit="a" * 40, signed_from=tree)

        # Test updater anti-downgrade & automatic rollback preserving previous installation
        install_dir = tmp_path / "installed"
        (install_dir / "runtime").mkdir(parents=True)
        (install_dir / "runtime" / "privacyguard-runtime.json").write_text(
            json.dumps({"version": "1.5.0", "sandbox": "appcontainer", "granted": True,
                        "container": "S-1-15-2-1-2-3-4-5-6-7"}), encoding="utf-8"
        )
        (install_dir / "marker.txt").write_text("previous-good-install", encoding="utf-8")

        priv, pub = tmp_path / "u.key", tmp_path / "u.pub"
        build_release.keygen(priv, pub)

        # Downgrade package (1.4.0 < 1.5.0) must be rejected
        pkg_down = tmp_path / "pkg_down"
        build_release.build_release(pkg_down, root=tree, version="1.4.0", commit="b" * 40)
        build_release.sign_package(pkg_down, priv, kind="development")
        down = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(ROOT / "installer" / "update.ps1"), "-PackageDir", str(pkg_down),
             "-TrustedPublicKey", str(pub), "-InstallDir", str(install_dir),
             "-VerifierPython", sys.executable, "-AllowDevCertificate", "-NoShortcuts", "-NoLaunch"],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert down.returncode != 0 and "DOWNGRADE_REJECTED" in down.stdout + down.stderr

        # Version metadata from a tampered manifest must never reach anti-downgrade policy.
        manifest = pkg_down / "release-manifest.json"
        data = manifest.read_bytes()
        manifest.write_bytes(data.replace(b'"version": "1.4.0"', b'"version": "1.3.0"'))
        forged = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(ROOT / "installer" / "update.ps1"), "-PackageDir", str(pkg_down),
             "-TrustedPublicKey", str(pub), "-InstallDir", str(install_dir),
             "-VerifierPython", sys.executable, "-AllowDevCertificate", "-NoShortcuts", "-NoLaunch"],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert forged.returncode != 0 and "PACKAGE_VERIFICATION_FAILED" in forged.stdout + forged.stderr
        manifest.write_bytes(data)

        # RequireAuthenticode must reject tampered/unsigned extracted scripts before modifying install_dir
        auth_fail = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(ROOT / "installer" / "update.ps1"), "-PackageDir", str(pkg_down),
             "-TrustedPublicKey", str(pub), "-InstallDir", str(install_dir),
             "-VerifierPython", sys.executable, "-AllowDevCertificate", "-AllowSameOrDowngrade",
             "-RequireAuthenticode", "-TrustedThumbprint", thumbprint, "-NoShortcuts", "-NoLaunch"],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert auth_fail.returncode != 0 and "AUTHENTICODE_INVALID" in auth_fail.stdout + auth_fail.stderr

        # The verifier does not touch the current installation when a verified installer fails.
        (tree / "installer" / "install.ps1").write_text("exit 1\r\n", encoding="utf-8")
        pkg_fail = tmp_path / "pkg_fail"
        build_release.build_release(pkg_fail, root=tree, version="1.6.0", commit="c" * 40)
        build_release.sign_package(pkg_fail, priv, kind="development")
        rolled = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(ROOT / "installer" / "update.ps1"), "-PackageDir", str(pkg_fail),
             "-TrustedPublicKey", str(pub), "-InstallDir", str(install_dir),
             "-VerifierPython", sys.executable, "-AllowDevCertificate", "-NoShortcuts", "-NoLaunch"],
            capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
        )
        assert rolled.returncode != 0 and "INSTALL_FAILED" in rolled.stdout + rolled.stderr
        assert (install_dir / "marker.txt").read_text(encoding="utf-8") == "previous-good-install"
    finally:
        if thumbprint:
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command",
                 f"Import-Module Microsoft.PowerShell.Security; Remove-Item 'Cert:\\CurrentUser\\My\\{thumbprint}' -DeleteKey -Force -ErrorAction SilentlyContinue"],
                capture_output=True, env=_PS_ENV,
            )


@pytest.mark.skipif(os.name != "nt", reason="Windows installer recovery")
@pytest.mark.parametrize("published", [False, True])
def test_installer_recovers_interrupted_swap_and_keeps_previous_on_failed_retry(tmp_path, published):
    install = tmp_path / "PrivacyGuard"
    transaction = install.with_suffix(".setup")
    (transaction / "stage").mkdir(parents=True)
    previous = transaction / "previous"
    (previous / "runtime").mkdir(parents=True)
    (transaction / "privacyguard.transaction").write_text(str(install), encoding="utf-8")
    marker = json.dumps({"version": "1.6.0", "sandbox": "appcontainer", "granted": True,
                         "container": "S-1-15-2-1-2-3-4-5-6-7"})
    (previous / "runtime/privacyguard-runtime.json").write_text(marker, encoding="utf-8")
    (previous / "original.txt").write_bytes(b"working installation")
    if published:
        (install / "runtime").mkdir(parents=True)
        (transaction / "candidate").write_text("interrupted", encoding="utf-8")
        new = json.loads(marker) | {"version": "1.6.1", "setup_id": "interrupted"}
        (install / "runtime/privacyguard-runtime.json").write_text(json.dumps(new), encoding="utf-8")

    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "installer/install.ps1"),
         "-InstallDir", str(install), "-WheelDir", str(tmp_path / "missing"), "-NoShortcuts", "-NoLaunch"],
        capture_output=True, encoding="utf-8", errors="replace", env=_PS_ENV,
    )
    assert result.returncode != 0
    assert "python-3.12.10-embed-amd64.zip" in result.stdout, result.stdout + result.stderr
    assert (install / "original.txt").read_bytes() == b"working installation"
    assert (install / "runtime/privacyguard-runtime.json").read_text(encoding="utf-8") == marker
    assert not transaction.exists()
