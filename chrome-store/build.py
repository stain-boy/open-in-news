"""Make the Chrome Web Store ZIP from the committed extension files."""

import io
import json
from pathlib import Path
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    root = Path(__file__).resolve().parent.parent
    source = subprocess.check_output(
        ["git", "archive", "--format=zip", "HEAD:extension"], cwd=root
    )
    with ZipFile(io.BytesIO(source)) as extension:
        manifest = json.loads(extension.read("manifest.json"))
        manifest.update(
            name="Open in News (for Apple News+ readers)",
            short_name="Open in News",
            description=(
                "Opens news articles in the Apple News app, "
                "for people who already subscribe to Apple News+."
            ),
        )
        if b"const RELAY_DEFAULT = null;" not in extension.read("relay.js").splitlines():
            raise SystemExit("The Chrome package requires an empty built-in relay setting.")

        output = root / "dist" / f"OpenInNews-{manifest['version']}-chrome-store.zip"
        output.parent.mkdir(exist_ok=True)
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as package:
            for entry in extension.infolist():
                name = entry.filename
                if entry.is_dir() or name == "RELAY.md" or name.startswith("helper/"):
                    continue
                data = extension.read(entry)
                if name == "manifest.json":
                    data = json.dumps(manifest, indent=2).encode("utf-8") + b"\n"
                package.writestr(name, data)
    print(output.relative_to(root))


if __name__ == "__main__":
    main()
