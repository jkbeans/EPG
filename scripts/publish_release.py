#!/usr/bin/env python3
"""Publish feed assets without leaving the live release missing a file."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ASSET_NAMES = (
    "eu-8k-epg.gz",
    "us-world-8k-epg.gz",
    "strong.xml.gz",
    "strong.xml",
)
UPLOAD_SUFFIX = ".uploading"
BACKUP_SUFFIX = ".bak"
LATEST_NOTES = """Daily XMLTV feeds. Assets are replaced in place so these download URLs stay stable:

* https://github.com/jkbeans/EPG/releases/download/latest/strong.xml.gz
* https://github.com/jkbeans/EPG/releases/download/latest/strong.xml
* https://github.com/jkbeans/EPG/releases/download/latest/eu-8k-epg.gz
* https://github.com/jkbeans/EPG/releases/download/latest/us-world-8k-epg.gz
"""
BACKUP_NOTES = (
    "Previous successfully published EPG assets. "
    "This prerelease is the rollback copy for the latest release."
)


class PublishError(RuntimeError):
    pass


def repository() -> str:
    repo = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("GH_REPO")
    if not repo:
        raise PublishError("GITHUB_REPOSITORY is required")
    return repo


def run_gh(args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    command = ["gh", *args]
    if args and args[0] != "api":
        command.extend(["-R", repository()])
    result = subprocess.run(
        command,
        check=False,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise PublishError(f"gh {' '.join(args)} failed: {detail}")
    return result


def asset_id(asset: dict) -> str:
    raw = str(asset.get("id", ""))
    if raw.isdigit():
        return raw
    api_url = str(asset.get("apiUrl") or asset.get("url") or "")
    if api_url.rstrip("/").split("/")[-1].isdigit():
        return api_url.rstrip("/").split("/")[-1]
    raise PublishError(f"could not determine numeric asset id for {asset.get('name')}")


def release_exists(tag: str) -> bool:
    return run_gh(["release", "view", tag], check=False).returncode == 0


def list_assets(tag: str) -> dict[str, dict]:
    if not release_exists(tag):
        return {}
    result = run_gh(["release", "view", tag, "--json", "assets"])
    payload = json.loads(result.stdout)
    return {asset["name"]: asset for asset in payload.get("assets", [])}


def ensure_release(tag: str, title: str, notes: str, prerelease: bool, latest: bool) -> None:
    if release_exists(tag):
        args = ["release", "edit", tag, "--title", title, "--notes", notes]
        if prerelease:
            args.extend(["--prerelease", "--latest=false"])
        elif latest:
            args.append("--latest")
        run_gh(args)
        return
    target = os.environ.get("GITHUB_SHA", "")
    args = ["release", "create", tag, "--title", title, "--notes", notes]
    if target:
        args.extend(["--target", target])
    if prerelease:
        args.append("--prerelease")
    args.append("--latest" if latest else "--latest=false")
    run_gh(args)


def delete_asset_if_present(tag: str, name: str) -> None:
    asset = list_assets(tag).get(name)
    if asset:
        run_gh(["api", "-X", "DELETE", f"repos/{repository()}/releases/assets/{asset_id(asset)}"])


def rename_asset(tag: str, current_name: str, new_name: str) -> None:
    asset = list_assets(tag).get(current_name)
    if not asset:
        raise PublishError(f"{tag}: missing asset {current_name}")
    if current_name == new_name:
        return
    if new_name in list_assets(tag):
        raise PublishError(f"{tag}: cannot rename {current_name} to existing {new_name}")
    run_gh(
        [
            "api",
            "-X",
            "PATCH",
            f"repos/{repository()}/releases/assets/{asset_id(asset)}",
            "-f",
            f"name={new_name}",
        ]
    )


def upload_named(tag: str, source: pathlib.Path, asset_name: str) -> None:
    if not source.is_file() or source.stat().st_size <= 0:
        raise PublishError(f"missing or empty upload source for {asset_name}")
    delete_asset_if_present(tag, asset_name)
    with tempfile.TemporaryDirectory() as temporary:
        staged = pathlib.Path(temporary) / asset_name
        shutil.copy2(source, staged)
        run_gh(["release", "upload", tag, str(staged)])
    uploaded = list_assets(tag).get(asset_name)
    if not uploaded or int(uploaded["size"]) != source.stat().st_size:
        raise PublishError(f"{tag}: uploaded {asset_name} is missing or the wrong size")


def download_asset(tag: str, name: str, destination: pathlib.Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    run_gh(["release", "download", tag, "-p", name, "-D", str(destination.parent), "--clobber"])
    downloaded = destination.parent / name
    if downloaded != destination:
        downloaded.replace(destination)
    if not destination.is_file() or destination.stat().st_size <= 0:
        raise PublishError(f"{tag}: failed to download {name}")


def maybe_fail(stage: str) -> None:
    if os.environ.get("EPG_PUBLISH_FAIL") == stage:
        raise PublishError(f"simulated failure at {stage}")


def backup_current_assets(live_tag: str, backup_tag: str, backup_dir: pathlib.Path) -> dict[str, pathlib.Path]:
    current = list_assets(live_tag)
    saved: dict[str, pathlib.Path] = {}
    for name in ASSET_NAMES:
        if name not in current:
            continue
        destination = backup_dir / name
        download_asset(live_tag, name, destination)
        saved[name] = destination
    if not saved:
        return saved

    ensure_release(
        backup_tag,
        "Previous EPG feeds",
        BACKUP_NOTES,
        prerelease=True,
        latest=False,
    )
    for name, path in saved.items():
        upload_named(backup_tag, path, f"{name}{UPLOAD_SUFFIX}")
    maybe_fail("after_backup_upload")
    for name in saved:
        promote_asset(backup_tag, name)
    for name, path in saved.items():
        asset = list_assets(backup_tag).get(name)
        if not asset or int(asset["size"]) != path.stat().st_size:
            raise PublishError(f"{backup_tag}: backup of {name} is missing or the wrong size")
    return saved


def promote_asset(tag: str, name: str) -> None:
    assets = list_assets(tag)
    uploading = f"{name}{UPLOAD_SUFFIX}"
    backup_name = f"{name}{BACKUP_SUFFIX}"
    if uploading not in assets:
        raise PublishError(f"{tag}: missing staged asset {uploading}")
    if backup_name in assets and name in assets:
        delete_asset_if_present(tag, backup_name)
        assets = list_assets(tag)
    if name in assets:
        rename_asset(tag, name, backup_name)
    rename_asset(tag, uploading, name)
    delete_asset_if_present(tag, backup_name)


def restore_assets(live_tag: str, backups: dict[str, pathlib.Path]) -> None:
    for name in ASSET_NAMES:
        delete_asset_if_present(live_tag, f"{name}{UPLOAD_SUFFIX}")
        backup = backups.get(name)
        assets = list_assets(live_tag)
        if backup is None:
            continue
        current = assets.get(name)
        if current and int(current["size"]) == backup.stat().st_size:
            delete_asset_if_present(live_tag, f"{name}{BACKUP_SUFFIX}")
            continue
        upload_named(live_tag, backup, f"{name}{UPLOAD_SUFFIX}")
        assets = list_assets(live_tag)
        if name in assets:
            if f"{name}{BACKUP_SUFFIX}" in assets:
                delete_asset_if_present(live_tag, name)
            else:
                rename_asset(live_tag, name, f"{name}{BACKUP_SUFFIX}")
        rename_asset(live_tag, f"{name}{UPLOAD_SUFFIX}", name)
        delete_asset_if_present(live_tag, f"{name}{BACKUP_SUFFIX}")
        restored = list_assets(live_tag).get(name)
        if not restored or int(restored["size"]) != backup.stat().st_size:
            raise PublishError(f"{live_tag}: failed to restore {name}")
    missing = [name for name in backups if name not in list_assets(live_tag)]
    if missing:
        raise PublishError(f"{live_tag}: restore left assets missing: {', '.join(missing)}")


def publish(output_dir: pathlib.Path, live_tag: str, backup_tag: str) -> None:
    for name in ASSET_NAMES:
        path = output_dir / name
        if not path.is_file() or path.stat().st_size <= 0:
            raise PublishError(f"generated asset missing: {path}")

    ensure_release(
        live_tag,
        "Latest EPG feeds",
        LATEST_NOTES,
        prerelease=live_tag != "latest",
        latest=live_tag == "latest",
    )

    with tempfile.TemporaryDirectory() as temporary:
        backup_dir = pathlib.Path(temporary)
        backups = backup_current_assets(live_tag, backup_tag, backup_dir)
        mutated_live_names = False
        try:
            for name in ASSET_NAMES:
                upload_named(live_tag, output_dir / name, f"{name}{UPLOAD_SUFFIX}")
            maybe_fail("after_upload")
            for name in ASSET_NAMES:
                mutated_live_names = True
                promote_asset(live_tag, name)
                maybe_fail("during_swap")
            live = list_assets(live_tag)
            for name in ASSET_NAMES:
                asset = live.get(name)
                expected = (output_dir / name).stat().st_size
                if not asset or int(asset["size"]) != expected:
                    raise PublishError(f"{live_tag}: final asset {name} is missing or the wrong size")
                if f"{name}{UPLOAD_SUFFIX}" in live or f"{name}{BACKUP_SUFFIX}" in live:
                    raise PublishError(f"{live_tag}: leftover temporary asset for {name}")
        except Exception:
            if backups:
                restore_assets(live_tag, backups)
            elif mutated_live_names:
                for name in ASSET_NAMES:
                    delete_asset_if_present(live_tag, f"{name}{UPLOAD_SUFFIX}")
            else:
                for name in ASSET_NAMES:
                    delete_asset_if_present(live_tag, f"{name}{UPLOAD_SUFFIX}")
            raise

    for name in ASSET_NAMES:
        asset = list_assets(live_tag)[name]
        print(f"{name}\t{asset['size']}")


def main() -> int:
    output_dir = pathlib.Path(os.environ.get("EPG_OUTPUT_DIR", "dist")).resolve()
    live_tag = os.environ.get("EPG_RELEASE_TAG", "latest")
    backup_tag = os.environ.get("EPG_BACKUP_TAG", "latest-previous")
    if live_tag == "latest" and backup_tag == "latest":
        raise PublishError("backup tag must differ from the live tag")
    publish(output_dir, live_tag, backup_tag)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:  # noqa: BLE001
        print(error, file=sys.stderr)
        raise SystemExit(1)
