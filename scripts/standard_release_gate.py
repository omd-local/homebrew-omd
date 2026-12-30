"""Complementary standard Homebrew gate; never a raw Pillow audit clean claim."""

from __future__ import annotations

import argparse
import email.parser
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ENGINE = "omd-local/markdown-everything"
PILLOW_VERSION = "13.0.0+omd.1"
PILLOW_SOURCE_SHA = "12917bf554d268cf89e303dfe7104731a868475fc90495386e333250b8f845f7"
PILLOW_SOURCE_URL = (
    f"https://github.com/{ENGINE}/releases/download/"
    "pillow-13.0.0-omd.1/pillow-13.0.0%2Bomd.1.tar.gz"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identities():
    values = {
        key: os.environ.get(key, "")
        for key in (
            "EXPECTED_VERSION",
            "EXPECTED_ENGINE_SHA",
            "EXPECTED_SDIST_SHA256",
            "EXPECTED_WHEEL_SHA256",
        )
    }
    require(
        values["EXPECTED_VERSION"] == "0.3.0b7", "Only the new b7 release may be tested"
    )
    for key, size in (
        ("EXPECTED_ENGINE_SHA", 40),
        ("EXPECTED_SDIST_SHA256", 64),
        ("EXPECTED_WHEEL_SHA256", 64),
    ):
        value = values[key]
        require(
            bool(re.fullmatch(rf"[0-9a-f]{{{size}}}", value)) and len(set(value)) > 1,
            f"Missing independently recorded final release identity: {key}",
        )
    return values


def guard(formula):
    values = identities()
    recipe = formula.read_text(encoding="utf-8")
    url = (
        f"https://github.com/{ENGINE}/releases/download/v{values['EXPECTED_VERSION']}/"
        f"omd-{values['EXPECTED_VERSION']}.tar.gz"
    )
    require(f'  url "{url}"' in recipe, "Formula is not the exact public b7 sdist")
    require(
        f'  sha256 "{values["EXPECTED_SDIST_SHA256"]}"' in recipe,
        "Formula source SHA does not match the independent public sdist SHA",
    )
    require("env :std" not in recipe, "Default superenv must remain enabled")
    return values


def fetch(url, *, api=False):
    headers = {"User-Agent": "omd-standard-release-validation"}
    if api:
        headers["Accept"] = "application/vnd.github+json"
        if os.environ.get("GH_TOKEN"):
            headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    with urllib.request.urlopen(
        urllib.request.Request(url, headers=headers), timeout=90
    ) as response:
        return response.read()


def api(path):
    return json.loads(fetch(f"https://api.github.com/repos/{ENGINE}/{path}", api=True))


def check_package(files, version, revision, *, wheel):
    build_files = [name for name in files if name.endswith("omd/_build_info.py")]
    metadata_files = [
        name
        for name in files
        if (
            name.endswith(".dist-info/METADATA")
            if wheel
            else name.count("/") == 1 and name.endswith("/PKG-INFO")
        )
    ]
    require(
        len(build_files) == len(metadata_files) == 1,
        "Ambiguous or missing release identity",
    )
    build_info = files[build_files[0]].decode("utf-8")
    require(
        re.search(
            rf'^BUILD_REVISION = [\'"]{revision}[\'"]$', build_info, re.MULTILINE
        ),
        "Public artifact does not embed the final Engine revision",
    )
    metadata = email.parser.BytesParser().parsebytes(files[metadata_files[0]])
    require(
        metadata["Name"] == "omd" and metadata["Version"] == version,
        "Public artifact package name/version differs from the expected release",
    )


def assets(output):
    values = identities()
    version, revision = values["EXPECTED_VERSION"], values["EXPECTED_ENGINE_SHA"]
    release = api(f"releases/tags/v{version}")
    require(
        release["draft"] is False and release["tag_name"] == f"v{version}",
        "Final release must be publicly downloadable",
    )
    ref = api(f"git/ref/tags/v{version}")["object"]
    # Resolve both annotated and lightweight public tags without trusting target_commitish.
    for _ in range(4):
        if ref["type"] != "tag":
            break
        ref = api(f"git/tags/{ref['sha']}")["object"]
    require(
        ref["type"] == "commit" and ref["sha"] == revision,
        "Public release tag does not identify the expected final Engine commit",
    )
    output.mkdir(parents=True, exist_ok=False)
    result = {"engine_revision": revision, "release_id": release["id"], "assets": []}
    for kind, sha_key in (
        ("sdist", "EXPECTED_SDIST_SHA256"),
        ("wheel", "EXPECTED_WHEEL_SHA256"),
    ):
        matches = [
            asset
            for asset in release["assets"]
            if (
                asset["name"] == f"omd-{version}.tar.gz"
                if kind == "sdist"
                else re.fullmatch(
                    rf"omd-{re.escape(version)}-[A-Za-z0-9_.-]+\.whl", asset["name"]
                )
            )
        ]
        require(len(matches) == 1, f"Expected one unambiguous public {kind} asset")
        asset = matches[0]
        url = (
            f"https://github.com/{ENGINE}/releases/download/v{version}/{asset['name']}"
        )
        require(asset["browser_download_url"] == url, "Unexpected public asset URL")
        data = fetch(url)
        digest = hashlib.sha256(data).hexdigest()
        require(
            digest == values[sha_key],
            f"Public {kind} SHA does not match independent canonical identity",
        )
        (output / asset["name"]).write_bytes(data)
        if kind == "wheel":
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                files = {
                    name: archive.read(name)
                    for name in archive.namelist()
                    if name.endswith(("omd/_build_info.py", ".dist-info/METADATA"))
                }
        else:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
                files = {}
                for member in archive.getmembers():
                    if member.isfile() and member.name.endswith(
                        ("omd/_build_info.py", "/PKG-INFO")
                    ):
                        stream = archive.extractfile(member)
                        require(stream is not None, "Unreadable public source identity")
                        files[member.name] = stream.read()
        check_package(files, version, revision, wheel=kind == "wheel")
        result["assets"].append({"name": asset["name"], "sha256": digest, "url": url})
    (output / "identity.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return result


def installed(keg, brew_prefix, output):
    values = identities()
    keg, brew_prefix = keg.resolve(strict=True), brew_prefix.resolve(strict=True)
    venv = keg / "libexec"
    require(
        Path(sys.prefix).resolve() == venv,
        "Verifier is not using the installed product interpreter",
    )
    config_path = venv / "pyvenv.cfg"
    config = config_path.read_text(encoding="utf-8")
    system_site_packages = [
        line.partition("=")[2].strip().lower()
        for line in config.splitlines()
        if line.partition("=")[0].strip().lower() == "include-system-site-packages"
    ]
    require(
        system_site_packages == ["false"],
        "Installed virtualenv must explicitly disable system site-packages",
    )
    require(
        not any(
            os.environ.get(key)
            for key in ("OMD_BUILD_REVISION", "PYTHONPATH", "PYTHONHOME")
        ),
        "Release identity must not be supplied by an environment override",
    )
    output.mkdir(parents=True, exist_ok=False)
    commands = {}
    for command in ("omd", "markitdown"):
        selected = shutil.which(command)
        require(selected is not None, f"Missing installed command: {command}")
        target = Path(selected).resolve(strict=True)
        require(
            target.is_relative_to(venv / "bin"),
            f"{command} resolves outside the candidate keg",
        )
        require(
            (brew_prefix / "bin" / command).resolve(strict=True) == target,
            f"Public {command} link does not point at the new keg",
        )
        shebang = target.read_text(encoding="utf-8").splitlines()[0]
        require(
            shebang.startswith("#!") and Path(shebang[2:]).parent == venv / "bin",
            f"{command} shebang does not use the candidate virtualenv",
        )
        commands[command] = {
            "selected": selected,
            "resolved": str(target),
            "shebang": shebang,
        }
    capabilities = json.loads(
        subprocess.check_output(
            [commands["omd"]["selected"], "capabilities", "--json"],
            cwd=output,
            text=True,
        )
    )
    require(
        capabilities["package_version"] == values["EXPECTED_VERSION"],
        "Installed OMD version mismatch",
    )
    require(
        capabilities["build_revision"] == values["EXPECTED_ENGINE_SHA"],
        "Installed final revision mismatch",
    )
    require(capabilities["protocol_version"] == 1, "Installed Home protocol mismatch")
    require(
        capabilities["enrich_note"]["schema_versions"] == [1],
        "Installed enrich-note schema mismatch",
    )
    require(
        importlib.metadata.version("omd") == values["EXPECTED_VERSION"],
        "Installed OMD metadata mismatch",
    )
    require(
        importlib.util.find_spec("gradio") is None,
        "Browser UI leaked into the core product",
    )
    modules = {}
    for name in (
        "omd",
        "markitdown",
        "PIL",
        "PIL.ImageMath",
        "PIL._imaging",
        "PIL._imagingmath",
    ):
        module = __import__(name, fromlist=["__file__"])
        path = Path(module.__file__).resolve(strict=True)
        require(
            path.is_relative_to(venv), f"Imported {name} is outside the new product keg"
        )
        modules[name] = str(path)
    from PIL import Image, __version__, features

    require(
        __version__ == importlib.metadata.version("pillow") == PILLOW_VERSION,
        "Installed Pillow metadata/runtime is not the reviewed backport",
    )
    require(
        Image.core.PILLOW_VERSION == PILLOW_VERSION, "Native Pillow version mismatch"
    )
    pillow = importlib.metadata.distribution("pillow")
    origin = json.loads(pillow.read_text("direct_url.json"))
    require(
        urllib.parse.unquote(origin["url"]) == urllib.parse.unquote(PILLOW_SOURCE_URL),
        "Installed Pillow source URL mismatch",
    )
    require(
        origin["archive_info"]["hashes"]["sha256"] == PILLOW_SOURCE_SHA,
        "Installed Pillow source SHA mismatch",
    )
    native = {
        "jpeg": features.check("jpg"),
        "zlib": features.check("zlib"),
        "libtiff": features.check("libtiff"),
    }
    require(
        all(value is True for value in native.values()),
        "A required native codec is absent",
    )
    formats = []
    for fmt, mode in (
        ("PNG", "RGB"),
        ("JPEG", "RGB"),
        ("TIFF", "I"),
        ("GIF", "P"),
        ("BMP", "RGB"),
    ):
        path = output / f"codec-{fmt.lower()}"
        image = Image.new(mode, (7, 5), 7 if mode in ("I", "P") else (1, 2, 3))
        image.save(path, format=fmt)
        with Image.open(path) as actual:
            actual.load()
            require(actual.size == (7, 5), f"{fmt} roundtrip dimensions changed")
            formats.append({"format": fmt, "mode": actual.mode, "size": actual.size})
    result = {
        "keg": str(keg),
        "python": sys.executable,
        "python_version": sys.version,
        "python_abi": sysconfig.get_config_var("SOABI"),
        "pyvenv_cfg": {"path": str(config_path), "text": config},
        "sys_path": sys.path,
        "native_platform": platform.platform(),
        "native_cpu": platform.machine(),
        "commands": commands,
        "capabilities": capabilities,
        "modules": modules,
        "markitdown_version": importlib.metadata.version("markitdown"),
        "pillow_version": PILLOW_VERSION,
        "pillow_direct_url": origin,
        "native_codecs": native,
        "format_roundtrips": formats,
        "raw_audit_clean": False,
        "pillow_raw_scanner": "separate_gate_not_run_here",
        "official_26_regressions": "separate_gate_not_run_here",
        "frozen_canonical_payload": "separate_gate_not_run_here",
        "scope": "standard Homebrew gate plus identity/native smoke; complete Pillow proof is separate",
    }
    (output / "identity.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("guard").add_argument("--formula", required=True, type=Path)
    commands.add_parser("assets").add_argument("--output", required=True, type=Path)
    product = commands.add_parser("installed")
    product.add_argument("--keg", required=True, type=Path)
    product.add_argument("--brew-prefix", required=True, type=Path)
    product.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "guard":
        result = guard(args.formula)
    elif args.command == "assets":
        result = assets(args.output)
    else:
        result = installed(args.keg, args.brew_prefix, args.output)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
