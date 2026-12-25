#!/usr/bin/env python3
"""Publish independent, immutable component tags after CI has passed."""
import json
import subprocess

from build_release import ROOT, build, git, version


def publish(component):
    ver = version(component, "HEAD")
    tag = f"{component}-v{ver}"
    exists = subprocess.run(["git", "show-ref", "--verify", "--quiet", "refs/tags/" + tag], cwd=ROOT).returncode == 0
    if exists:
        paths = ["extension"] if component == "extension" else ["apple-news-relay-kit", ":(exclude)**/*.md"]
        changed = subprocess.run(["git", "diff", "--quiet", tag, "HEAD", "--", *paths], cwd=ROOT).returncode
        if changed:
            raise RuntimeError(f"{tag} already exists with different component code. Bump the version; never move the tag.")
    else:
        git("tag", "-a", tag, "-m", f"{component} {ver}")
        git("push", "origin", "refs/tags/" + tag)
    archive = build(component, tag)
    def release_info():
        result = subprocess.run(["gh", "release", "view", tag, "--json", "isDraft,assets"], cwd=ROOT, capture_output=True)
        return json.loads(result.stdout) if result.returncode == 0 else None
    info = release_info()
    if info is None:
        subprocess.run(["gh", "release", "create", tag, str(archive), "--verify-tag", "--draft", "--title", f"{component} {ver}",
                        "--notes", "Versioned source and installable package. See README.md and docs/VERSIONING.md on main for update and rollback instructions."], cwd=ROOT, check=True)
        info = release_info()
    if info is None:
        raise RuntimeError(f"Cannot verify the draft release for {tag}.")
    def has_archive(metadata):
        return any(asset.get("name") == archive.name and asset.get("size") == archive.stat().st_size for asset in metadata.get("assets", []))
    if not has_archive(info):
        conflict = any(asset.get("name") == archive.name for asset in info.get("assets", []))
        if conflict and not info.get("isDraft"):
            raise RuntimeError(f"The published {tag} package differs from this build. Publish a new version; never replace the released ZIP.")
        arguments = ["gh", "release", "upload", tag, str(archive)]
        if info.get("isDraft"):
            arguments.append("--clobber")
        subprocess.run(arguments, cwd=ROOT, check=True)
        info = release_info()
    if info is None or not has_archive(info):
        raise RuntimeError(f"The {tag} package upload is incomplete.")
    if info.get("isDraft"):
        subprocess.run(["gh", "release", "edit", tag, "--draft=false"], cwd=ROOT, check=True)
    info = release_info()
    if info is None or info.get("isDraft") or not has_archive(info):
        raise RuntimeError(f"The {tag} release is not completely published.")
    print(f"Published {tag}.")


if __name__ == "__main__":
    for component in ("relay", "extension"):
        publish(component)
