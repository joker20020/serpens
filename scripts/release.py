"""Build Serpens distribution artifacts and optionally publish those exact files."""

from argparse import ArgumentParser
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep
import tomllib
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "scripts/release.local.toml"
NPM_REGISTRY = "https://registry.npmjs.org"
NPM_PACKAGES = (("@serpens-app/cli", "cli"), ("create-serpens", "create-serpens"))
STABLE_VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")


def release_version(root):
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = project["version"]
    if project["name"] != "serpens-desktop" or not STABLE_VERSION.fullmatch(version):
        raise ValueError("Expected serpens-desktop with a three-part release version in pyproject.toml")
    for name, directory in NPM_PACKAGES:
        metadata = json.loads((root / "packages" / directory / "package.json").read_text(encoding="utf-8"))
        if (metadata["name"], metadata["version"]) != (name, version):
            raise ValueError(f"Expected {name}@{version} in packages/{directory}/package.json")
    return version


def npm_command():
    if sys.platform != "win32":
        return ("npm",)
    launcher = shutil.which("npm.cmd")
    cli = Path(launcher).with_name("node_modules") / "npm/bin/npm-cli.js" if launcher else None
    if cli is None or not cli.is_file():
        raise ValueError("Install Node.js with npm and put its npm.cmd on PATH")
    return ("node", str(cli))


def artifacts(output, version):
    return (
        output / f"serpens_desktop-{version}-py3-none-any.whl",
        output / f"serpens-app-cli-{version}.tgz",
        output / f"create-serpens-{version}.tgz",
    )


def digest(path, algorithm):
    with path.open("rb") as content:
        checksum = hashlib.file_digest(content, algorithm)
    if algorithm == "sha512":
        return "sha512-" + base64.b64encode(checksum.digest()).decode("ascii")
    return checksum.hexdigest()


def checksums(archives, *, write=False):
    manifest = archives[0].with_name("SHA256SUMS")
    expected = {path.name: digest(path, "sha256") for path in archives}
    if write:
        manifest.write_text("".join(f"{hash_value}  {name}\n" for name, hash_value in expected.items()),
                            encoding="utf-8", newline="\n")
        return
    checked = set()
    for line in manifest.read_text(encoding="utf-8").splitlines():
        hash_value, separator, name = line.partition(" ")
        if not separator or name[:1] not in {" ", "*"} or not re.fullmatch(r"[0-9a-fA-F]{64}", hash_value):
            raise ValueError(f"Invalid checksum entry in {manifest}")
        name = name[1:]
        if name not in expected:
            continue
        if name in checked or expected[name] != hash_value.lower():
            raise ValueError(f"{name} does not match a unique entry in {manifest}")
        checked.add(name)
    if checked != expected.keys():
        raise ValueError(f"Missing release artifacts in {manifest}")


def clean_environment():
    return {key: value for key, value in os.environ.items() if key.upper() not in {
        "UV_PUBLISH_TOKEN", "UV_PUBLISH_USERNAME", "UV_PUBLISH_PASSWORD",
        "SERPENS_NPM_TOKEN", "NPM_TOKEN", "NODE_AUTH_TOKEN",
    }}


def run(args, *, cwd, env):
    subprocess.run(args, cwd=cwd, env=env, check=True)


def build(output, version, npm):
    try:
        output.mkdir(parents=True)
    except FileExistsError:
        raise ValueError(f"Use a new output directory or publish the existing artifacts with --from-dir: {output}") from None
    env = clean_environment()
    run(["uv", "build", "--no-sources", "--wheel", "--out-dir", str(output)], cwd=ROOT, env=env)
    for _, directory in NPM_PACKAGES:
        run([*npm, "pack", f"./packages/{directory}", "--ignore-scripts", "--pack-destination", str(output)],
            cwd=ROOT, env=env)
    checksums(artifacts(output, version), write=True)


def credentials(path):
    try:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"Copy scripts/release.example.toml to {path} and fill in the release credentials") from None
    except tomllib.TOMLDecodeError:
        raise ValueError(f"Invalid TOML in {path}") from None
    pypi = config.get("pypi_token", "")
    npm = config.get("npm_token", "")
    if not isinstance(pypi, str) or not pypi or any(char.isspace() for char in pypi):
        raise ValueError("Set pypi_token in the local release configuration")
    if not isinstance(npm, str) or any(char.isspace() for char in npm):
        raise ValueError("Set npm_token to a token or leave it empty to use npm login")
    return pypi, npm


def npm_integrity(name, version):
    endpoint = f"{NPM_REGISTRY}/{quote(name, safe='')}/{version}"
    try:
        with urlopen(Request(endpoint, headers={"Cache-Control": "no-cache"}), timeout=20) as response:
            return json.load(response)["dist"]["integrity"]
    except HTTPError as error:
        if error.code != 404:
            raise
        return None


def confirm_npm_release(name, version, expected):
    for delay in (2, 4, 6, 8, 0):
        actual = npm_integrity(name, version)
        if actual == expected:
            return
        if actual is not None:
            raise ValueError(f"Public npm reports different contents for {name}@{version}")
        if delay:
            sleep(delay)
    raise ValueError(f"Public npm has not confirmed {name}@{version}; retry with --from-dir")


def publish(archives, version, npm, pypi_token, npm_token):
    wheel, *tarballs = archives
    output = wheel.parent
    pending = []
    for (name, _), archive in zip(NPM_PACKAGES, tarballs, strict=True):
        expected = digest(archive, "sha512")
        integrity = npm_integrity(name, version)
        if integrity is None:
            pending.append((name, archive, expected))
        elif integrity == expected:
            print(f"Already published: {name}@{version}", flush=True)
        else:
            raise ValueError(f"{name}@{version} already exists with different contents")

    env = clean_environment()
    run(["uv", "publish", "--no-config", "--publish-url", "https://upload.pypi.org/legacy/",
         "--check-url", "https://pypi.org/simple/", wheel.name],
        cwd=output, env={**env, "UV_PUBLISH_TOKEN": pypi_token})

    with TemporaryDirectory(prefix="serpens-release-") as temporary:
        if npm_token:
            config = Path(temporary) / ".npmrc"
            config.write_text("//registry.npmjs.org/:_authToken=${SERPENS_NPM_TOKEN}\n", encoding="ascii")
            env.update(NPM_CONFIG_USERCONFIG=str(config), SERPENS_NPM_TOKEN=npm_token)
        for name, archive, expected in pending:
            try:
                run([*npm, "publish", "./" + archive.name, "--access", "public", "--tag", "latest",
                     "--registry", NPM_REGISTRY, f"--@serpens-app:registry={NPM_REGISTRY}",
                     "--dry-run=false", "--ignore-scripts"], cwd=output, env=env)
            except subprocess.CalledProcessError as error:
                hint = ""
                if name.startswith("@"):
                    scope = name.split("/", 1)[0]
                    hint = (f" For E404 'Scope not found', create the {scope[1:]} organization on npmjs.com "
                            f"or use an account or token with publish access to {scope}.")
                raise ValueError(f"npm could not publish {name}@{version} (exit {error.returncode}).{hint} "
                                 f'Retry with --publish --from-dir "{output}" to reuse the artifacts.') from error
            confirm_npm_release(name, version, expected)


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Upload to PyPI and npm after building")
    directory = parser.add_mutually_exclusive_group()
    directory.add_argument("--out-dir", type=Path, help="Build into a new directory")
    directory.add_argument("--from-dir", type=Path, help="Publish previously built artifacts with SHA256SUMS")
    args = parser.parse_args(argv)
    if args.from_dir and not args.publish:
        parser.error("--from-dir requires --publish")
    try:
        version = release_version(ROOT)
        output = (args.from_dir or args.out_dir or ROOT / ".artifacts/release" / version).resolve()
        npm = npm_command()
        if not args.from_dir:
            build(output, version, npm)
        archives = artifacts(output, version)
        checksums(archives)
        print(f"Artifacts: {output}", flush=True)
        if args.publish:
            publish(archives, version, npm, *credentials(CONFIG))
            print(f"Published Serpens {version} to PyPI and npm.")
        return 0
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Serpens release: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
