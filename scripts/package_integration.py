"""Build the HACS release asset from the integration at the checked commit."""

from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile


def build_package(destination):
    config = json.loads(Path("hacs.json").read_text())
    filename = config["filename"]
    if not config["zip_release"] or not re.fullmatch(r"[a-z0-9_-]+\.zip", filename):
        raise ValueError("Expected a HACS release ZIP filename")

    tracked = subprocess.check_output(
        ["git", "archive", "--format=zip", "HEAD:custom_components/immich_frames"]
    )
    with ZipFile(BytesIO(tracked)) as source:
        manifest = json.loads(source.read("manifest.json"))
        version = manifest["version"]
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            raise ValueError(f"Invalid source manifest version {version}")
        tag = os.environ.get("RELEASE_TAG")
        if tag:
            if tag != f"v{version}":
                raise ValueError(f"Release tag {tag} must match source manifest v{version}")
        else:
            number = os.environ["GITHUB_RUN_NUMBER"]
            if not re.fullmatch(r"[1-9][0-9]*", number):
                raise ValueError(f"Invalid workflow run number {number}")
            version = f"{version.rsplit('.', 1)[0]}.{number}"
        manifest["version"] = version

        with ZipFile(destination / filename, "w") as package:
            for entry in source.infolist():
                data = source.read(entry)
                if entry.filename == "manifest.json":
                    data = (json.dumps(manifest, indent=2) + "\n").encode()
                package.writestr(entry, data)

    return f"v{version}", filename


if __name__ == "__main__":
    tag, filename = build_package(Path(sys.argv[1]))
    print(f"tag={tag}\nfilename={filename}")
