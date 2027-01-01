#!/usr/bin/env python3
"""Download source XMLTV feeds, merge them, and write release assets."""

from __future__ import annotations

import gzip
import os
import pathlib
import shutil
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

SOURCE_NAMES = ("eu-8k-epg.gz", "us-world-8k-epg.gz")
COMBINED_GZ = "strong.xml.gz"
COMBINED_XML = "strong.xml"
ASSET_NAMES = SOURCE_NAMES + (COMBINED_GZ, COMBINED_XML)
# GitHub release assets can be up to 2 GiB.
LIMIT = 2 * 1024 * 1024 * 1024
GENERATOR = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<tv generator-info-name="Strong EPG" '
    b'generator-info-url="https://github.com/jkbeans/EPG">\n'
)


def validate_gzip_xmltv(path: pathlib.Path) -> None:
    with gzip.open(path, "rb") as stream:
        root = None
        depth = 0
        for event, element in ET.iterparse(stream, events=("start", "end")):
            if event == "start":
                depth += 1
                if root is None:
                    root = element
                    if root.tag != "tv":
                        raise ValueError(f"{path.name}: expected an XMLTV tv root")
            else:
                if depth == 2:
                    root.remove(element)
                depth -= 1
        if root is None:
            raise ValueError(f"{path.name}: empty XMLTV document")
    size = path.stat().st_size
    if not 0 < size <= LIMIT:
        raise ValueError(f"{path.name}: feed exceeds the 2 GiB release asset limit")


def validate_xmltv(path: pathlib.Path) -> None:
    with path.open("rb") as stream:
        root = None
        depth = 0
        for event, element in ET.iterparse(stream, events=("start", "end")):
            if event == "start":
                depth += 1
                if root is None:
                    root = element
                    if root.tag != "tv":
                        raise ValueError(f"{path.name}: expected an XMLTV tv root")
            else:
                if depth == 2:
                    root.remove(element)
                depth -= 1
        if root is None:
            raise ValueError(f"{path.name}: empty XMLTV document")
    size = path.stat().st_size
    if not 0 < size <= LIMIT:
        raise ValueError(f"{path.name}: feed exceeds the 2 GiB release asset limit")


def merge(folder: pathlib.Path, source_names: tuple[str, ...]) -> None:
    gz_path = folder / COMBINED_GZ
    with gz_path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as output:
            output.write(GENERATOR)
            # XMLTV requires channel definitions before programme entries.
            for wanted in ("channel", "programme"):
                for name in source_names:
                    with gzip.open(folder / name, "rb") as source:
                        root = None
                        depth = 0
                        for event, element in ET.iterparse(source, events=("start", "end")):
                            if event == "start":
                                depth += 1
                                if root is None:
                                    root = element
                            else:
                                if depth == 2:
                                    if element.tag == wanted:
                                        output.write(ET.tostring(element, encoding="utf-8"))
                                    root.remove(element)
                                depth -= 1
            output.write(b"\n</tv>\n")
    validate_gzip_xmltv(gz_path)

    xml_path = folder / COMBINED_XML
    written = 0
    with gzip.open(gz_path, "rb") as source, xml_path.open("wb") as output:
        while chunk := source.read(1024 * 1024):
            written += len(chunk)
            if written > LIMIT:
                raise ValueError(f"{COMBINED_XML}: uncompressed feed exceeds the 2 GiB release asset limit")
            output.write(chunk)
    validate_xmltv(xml_path)


def download(url: str, destination: pathlib.Path) -> None:
    if not url.startswith("https://"):
        raise ValueError("Feed sources must use HTTPS")
    last_error: Exception | None = None
    user_agents = (
        "EPG-Updater",
        "Mozilla/5.0 (compatible; EPG-Updater/1.0)",
        "Mozilla/5.0",
    )
    for attempt in range(5):
        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": user_agents[min(attempt, len(user_agents) - 1)]},
            )
            with urllib.request.urlopen(request, timeout=180) as response, destination.open("wb") as output:
                if not response.geturl().startswith("https://"):
                    raise ValueError("Feed source redirected away from HTTPS")
                total = 0
                while chunk := response.read(1048576):
                    total += len(chunk)
                    if total > LIMIT:
                        raise ValueError("Downloaded feed exceeds the 2 GiB release asset limit")
                    output.write(chunk)
            validate_gzip_xmltv(destination)
            return
        except Exception as error:  # noqa: BLE001 - retry any download/validation failure
            last_error = error
            if attempt == 4:
                raise RuntimeError("Feed download or XMLTV validation failed") from last_error
            print(f"{destination.name}: attempt {attempt + 1} failed: {type(error).__name__}: {error}", file=sys.stderr)
            time.sleep(10 * (attempt + 1))


def download_current_release(output_dir: pathlib.Path) -> None:
    base = "https://github.com/jkbeans/EPG/releases/download/latest"
    for name in ASSET_NAMES:
        destination = output_dir / name
        request = urllib.request.Request(
            f"{base}/{name}",
            headers={"User-Agent": "EPG-Updater"},
        )
        with urllib.request.urlopen(request, timeout=180) as response, destination.open("wb") as output:
            if not response.geturl().startswith("https://"):
                raise ValueError("Current release download redirected away from HTTPS")
            shutil.copyfileobj(response, output, length=1024 * 1024)
        if name.endswith(".gz"):
            validate_gzip_xmltv(destination)
        else:
            validate_xmltv(destination)


def main() -> int:
    output_dir = pathlib.Path(os.environ.get("EPG_OUTPUT_DIR", "dist")).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    source_names = (os.environ["FILE_1"], os.environ["FILE_2"])
    if set(source_names) != set(SOURCE_NAMES):
        raise ValueError("Source filenames must match the existing two feed URLs")

    try:
        for name, key in zip(source_names, ("URL_1", "URL_2")):
            url = os.environ.get(key, "")
            if not url:
                raise ValueError(f"Missing {key}")
            download(url, output_dir / name)
        merge(output_dir, SOURCE_NAMES)
    except Exception as error:  # noqa: BLE001 - keep the last good release publishable
        print(f"Source generation failed: {error}", file=sys.stderr)
        print("Falling back to the current latest release assets.", file=sys.stderr)
        download_current_release(output_dir)

    for name in ASSET_NAMES:
        path = output_dir / name
        print(f"{name}\t{path.stat().st_size}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:  # noqa: BLE001
        print(error, file=sys.stderr)
        raise SystemExit(1)
