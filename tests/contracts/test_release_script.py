import importlib.util
from pathlib import Path
import subprocess

import pytest

spec = importlib.util.spec_from_file_location("serpens_release", Path(__file__).resolve().parents[2] / "scripts/release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def test_build_only_does_not_read_credentials(monkeypatch, tmp_path):
    def unexpected(*args):
        pytest.fail("Build-only must not load credentials or publish")

    builds = []
    monkeypatch.setattr(release, "build", lambda output, version, npm: builds.append((output, version)))
    monkeypatch.setattr(release, "checksums", lambda archives: None)
    monkeypatch.setattr(release, "npm_command", lambda: ("npm",))
    monkeypatch.setattr(release, "credentials", unexpected)
    monkeypatch.setattr(release, "publish", unexpected)

    assert release.main(["--out-dir", str(tmp_path / "dist")]) == 0
    assert builds == [(tmp_path / "dist", release.release_version(release.ROOT))]


def test_metadata_rejects_unsynchronized_versions(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "serpens-desktop"\nversion = "1.0.0"\n')
    for name, package in release.NPM_PACKAGES:
        metadata = tmp_path / "packages" / package / "package.json"
        metadata.parent.mkdir(parents=True)
        metadata.write_text(f'{{"name":"{name}","version":"2.0.0"}}')

    with pytest.raises(ValueError, match="1.0.0"):
        release.release_version(tmp_path)


def test_resume_rejects_changed_archives(tmp_path):
    artifacts = release.artifacts(tmp_path, "1.0.0")
    for path in artifacts:
        path.write_bytes(path.name.encode())
    release.checksums(artifacts, write=True)
    manifest = tmp_path / "SHA256SUMS"
    entries = sorted(manifest.read_text().splitlines(), key=lambda line: line[66:])
    entries.append(f"{'a' * 64}  serpens_notes-1.0.0-py3-none-any.whl")
    manifest.write_text("\n".join(entries) + "\n")
    release.checksums(artifacts)
    artifacts[1].write_bytes(b"different artifact")

    with pytest.raises(ValueError, match="SHA256SUMS"):
        release.checksums(artifacts)


def test_publish_reuses_matching_npm_artifacts_and_passes_only_needed_token(monkeypatch, tmp_path):
    archives = release.artifacts(tmp_path, "1.0.0")
    for path in archives:
        path.write_bytes(path.name.encode())
    calls = []
    pypi_token = "pypi-fixture-token"
    npm_token = "npm-fixture-token"

    def run(args, *, cwd, env):
        calls.append(args)
        assert pypi_token not in " ".join(args)
        assert npm_token not in " ".join(args)
        if args[0] == "uv":
            assert env["UV_PUBLISH_TOKEN"] == pypi_token
            assert "SERPENS_NPM_TOKEN" not in env
        else:
            assert env["SERPENS_NPM_TOKEN"] == npm_token
            assert "UV_PUBLISH_TOKEN" not in env
            config = Path(env["NPM_CONFIG_USERCONFIG"]).read_text()
            assert config.strip() == "//registry.npmjs.org/:_authToken=${SERPENS_NPM_TOKEN}"

    monkeypatch.setattr(release, "run", run)
    def integrity(name, version):
        if name == "@serpens-app/cli":
            return release.digest(archives[1], "sha512")
        return release.digest(archives[2], "sha512") if len(calls) == 2 else None

    monkeypatch.setattr(release, "npm_integrity", integrity)
    release.publish(archives, "1.0.0", ("npm",), pypi_token, npm_token)

    assert [(args[0], args[1]) for args in calls] == [("uv", "publish"), ("npm", "publish")]
    assert archives[0].name in calls[0]
    assert "./" + archives[2].name in calls[1]
    assert f"--@serpens-app:registry={release.NPM_REGISTRY}" in calls[1]
    assert "--dry-run=false" in calls[1]
    assert not list(tmp_path.glob("**/.npmrc"))


def test_conflicting_npm_version_stops_before_pypi(monkeypatch, tmp_path):
    archives = release.artifacts(tmp_path, "1.0.0")
    for path in archives:
        path.write_bytes(b"archive")
    monkeypatch.setattr(release, "npm_integrity", lambda name, version: "sha512-other-content")
    monkeypatch.setattr(release, "run", lambda *args, **kwargs: pytest.fail("No upload expected"))

    with pytest.raises(ValueError, match="already exists"):
        release.publish(archives, "1.0.0", ("npm",), "fixture", "fixture")


def test_npm_confirmation_waits_for_registry_visibility(monkeypatch):
    results = iter([None, "sha512-fixture"])
    delays = []
    monkeypatch.setattr(release, "npm_integrity", lambda name, version: next(results))
    monkeypatch.setattr(release, "sleep", delays.append)

    release.confirm_npm_release("create-serpens", "1.0.0", "sha512-fixture")

    assert delays == [2]


def test_failed_scoped_publish_explains_scope_and_how_to_resume(monkeypatch, tmp_path):
    archives = release.artifacts(tmp_path, "1.0.0")
    for path in archives:
        path.write_bytes(b"archive")
    uploaded = []

    def run(args, *, cwd, env):
        if args[0] == "uv":
            return
        assert cwd == tmp_path
        uploaded.append(args[2])
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(release, "run", run)
    monkeypatch.setattr(release, "npm_integrity", lambda name, version: None)

    with pytest.raises(ValueError, match="Scope not found") as failure:
        release.publish(archives, "1.0.0", ("npm",), "pypi-fixture", "npm-fixture")

    message = str(failure.value)
    assert "@serpens-app/cli@1.0.0" in message
    assert f'--publish --from-dir "{tmp_path}"' in message
    assert "npm-fixture" not in message
    assert uploaded == ["./serpens-app-cli-1.0.0.tgz"]
