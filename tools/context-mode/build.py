"""Build the local image from a closed list of public, byte-pinned inputs."""

import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# Reviewed METADATA description ranges (1-based), excluding headers and credits.
PUBLIC = {
    "regex-2026.11.19": (1, 1036, "b4f93a073f5b129d55bf9c2d9d09dd06fc55908d255e65d442035bd1a6dd1444"),
    "tqdm-4.70.1": (158, 1399, "a5da70b966afea3a759716041bad7187f2ece02c22348cf9e7c0a512bbf15f57"),
}


def references(packages):
    lock = (ROOT / "installer/requirements.lock").read_text(encoding="utf8")
    result = {}
    for label, (first, last, digest) in PUBLIC.items():
        name, version = label.split("-")
        with (packages / f"{label}.dist-info/METADATA").open("rb") as stream:
            data = stream.read(256 * 1024)
        if (len(data) >= 256 * 1024 or hashlib.sha256(data).hexdigest() != digest
                or not any(row.startswith(f"{name}=={version} ") for row in lock.splitlines())):
            raise ValueError(f"Unreviewed dependency documentation: {label}")
        body = data.decode().replace("\r\n", "\n").split("\n\n", 1)[1]
        records = []
        continuation = False
        for i, line in enumerate(body.splitlines(), 1):
            if not first <= i <= last or not line.strip() or re.search(r"://|[A-Za-z]:\\|@|\.env\b", line):
                continuation = False
                continue
            if continuation and line.startswith("  "):
                records[-1] += f"\n{i} {line}"
            else:
                records.append(f"{i} {line}")
                continuation = line.startswith("* ")
        result[label] = "\n\n".join(records)
    return result


def main():
    manifest = json.loads((ROOT / ".mcp.json").read_bytes())
    tag = manifest["mcpServers"]["context-mode"]["args"][-1]
    docs = references(Path(sys.prefix) / "Lib/site-packages")
    bundle = io.BytesIO()
    with tarfile.open(fileobj=bundle, mode="w") as archive:
        for name, data in [("Dockerfile", (HERE / "Dockerfile").read_bytes()),
                           ("gate.mjs", (HERE / "gate.mjs").read_bytes()),
                           ("references.json", json.dumps(docs).encode())]:
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    subprocess.run(["docker", "build", "--network=none", "-t", tag, "-"],
                   input=bundle.getvalue(), timeout=300, check=True)


if __name__ == "__main__":
    main()
