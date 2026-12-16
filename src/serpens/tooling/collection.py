"""Select runtime files from the synced project, without modifying the environment."""

from importlib import metadata
from pathlib import Path
import re
import tomllib


def dev_only(lock):
    """Keep shared dependencies, extras and all versions of a platform-dependent package."""
    if not lock.is_file():
        return set()
    with lock.open("rb") as stream:
        packages = tomllib.load(stream).get("package", [])
    runtime = set()
    dev = set()
    edges = {}
    for package in packages:
        name = package["name"]
        source = package.get("source", {})
        if source.get("virtual") == "." or source.get("editable") == ".":
            runtime.add(name)
        dependencies = edges.setdefault(name, set())
        dependencies.update(item["name"] for item in package.get("dependencies", []))
        for group in package.get("optional-dependencies", {}).values():
            dependencies.update(item["name"] for item in group)
        for group, items in package.get("dev-dependencies", {}).items():
            (dev if group == "dev" else runtime).update(item["name"] for item in items)

    def reachable(roots):
        seen = set()
        pending = list(roots)
        while pending:
            name = pending.pop()
            if name not in seen:
                seen.add(name)
                pending.extend(edges.get(name, ()))
        return seen

    if not runtime:
        return set()
    return reachable(dev) - reachable(runtime | {"serpens-desktop"})


def dependency_filter(config, site):
    settings = config.build.python
    omitted = set() if settings.include_dev else dev_only(config.environment().parent / "uv.lock")
    removed, kept = set(), set()
    if omitted:
        for dist in metadata.distributions(path=[str(site)]):
            name = re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower()
            files = removed if name in omitted else kept
            for file in dist.files or ():
                path = Path(file)
                files.add(path)
                files.update(path.parents)
        removed.difference_update(kept)

    def exclude(relative):
        if relative.is_relative_to("serpens/templates") or relative in removed:
            return True
        if not settings.include_dependency_tests and relative.name.lower() in {"test", "tests"}:
            return (site / relative).is_dir()
        return False

    return exclude
