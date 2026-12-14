"""Discover and authorize installed plugins before importing their entry points."""

from contextlib import ExitStack, contextmanager
from copy import deepcopy
from dataclasses import dataclass
from importlib import metadata
from importlib.machinery import PathFinder
import logging
from pathlib import Path, PurePosixPath
import re
import sys
import tomllib

from serpens.ipc.authority import Authority
from serpens.ipc.protocol import Command, Topic
from serpens.config import ProjectConfig
from serpens.worker import WorkerEntry


_log = logging.getLogger(__name__)
_types = {"string": str, "integer": int, "number": float, "boolean": bool,
          "object": dict, "array": list, "null": type(None)}
_module = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")
_identifier = re.compile(r"[A-Za-z_]\w*")


def _canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _list(values, key):
    if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
        raise ValueError(f"{key} must be a list of nonempty strings")
    if len(values) != len(set(values)):
        raise ValueError(f"{key} contains duplicate entries")
    return values


def _schema(schema):
    if schema["type"] != "object" or schema.get("additionalProperties") is not False:
        raise ValueError("Plugin schemas must use a closed object")
    fields = schema["properties"]
    if set(_list(schema["required"], "required")) != fields.keys():
        raise ValueError("Plugin schema fields must be required")
    if any(set(field) != {"type"} or field["type"] not in _types for field in fields.values()):
        raise ValueError("Plugin properties must use a supported JSON type")
    return {name: _types[field["type"]] for name, field in fields.items()}


@dataclass(frozen=True)
class Operation:
    permission: str
    scope: str
    fields: dict[str, type]
    output: dict[str, type] | None = None
    worker: WorkerEntry | None = None
    each_scope: bool = False


@dataclass(frozen=True)
class Plugin:
    id: str
    distribution: str
    version: str
    entry: metadata.EntryPoint
    files: dict[str, Path]
    requires: tuple[str, ...]
    commands: dict[str, Operation]
    events: dict[str, Operation]
    groups: dict[str, list[str]]

    def module_source(self, module):
        if not _module.fullmatch(module):
            raise ValueError(f"Invalid Python module {module}")
        base = module.replace(".", "/")
        source = self.files.get(base + ".py") or self.files.get(base + "/__init__.py")
        if source is None or not source.is_file():
            raise ValueError(f"{module} is not owned by plugin distribution {self.distribution}")
        return source

    def verify_resolution(self, module):
        search = None
        parts = module.split(".")
        for index in range(1, len(parts) + 1):
            parent = ".".join(parts[:index])
            source = self.module_source(parent)
            loaded = sys.modules.get(parent)
            spec = loaded.__spec__ if loaded is not None else PathFinder.find_spec(parent, search)
            if spec is None or not spec.origin or Path(spec.origin).resolve() != source:
                raise ValueError(f"{parent} does not resolve to the installed {self.distribution} wheel")
            search = spec.submodule_search_locations


def _descriptor(plugin_id, distribution, platform, process_commands):
    entries = [ep for ep in distribution.entry_points if ep.group == "serpens.plugins" and ep.name == plugin_id]
    if len(entries) != 1:
        raise ValueError(f"Expected one serpens.plugins entry for {plugin_id}")
    entry = entries[0]
    if not _module.fullmatch(entry.module) or not entry.attr or not _identifier.fullmatch(entry.attr) or entry.extras:
        raise ValueError(f"Invalid plugin entry point for {plugin_id}")
    files = {file.as_posix(): Path(distribution.locate_file(file)).resolve() for file in distribution.files or ()}
    python_path = Path(distribution.locate_file("")).resolve()
    root = entry.module.split(".")[0]
    descriptor_path = files.get(str(PurePosixPath(root, "serpens-plugin.toml")))
    if descriptor_path is None:
        raise ValueError(f"Wheel does not own the plugin descriptor for {plugin_id}")
    descriptor = tomllib.loads(descriptor_path.read_text(encoding="utf-8"))
    if descriptor["id"] != plugin_id:
        raise ValueError("Plugin descriptor ID does not match its entry point")
    if any(type(descriptor[key]) is not int or descriptor[key] != 1 for key in ("plugin_api", "command_api")):
        raise ValueError(f"Unsupported plugin or command API for {plugin_id}")
    platforms = _list(descriptor["platforms"], "platforms")
    if platform not in platforms or set(platforms) - {"windows", "linux", "macos"}:
        raise ValueError(f"Invalid or unsupported platform for plugin {plugin_id}")

    commands, events, workers = {}, {}, {}
    for kind, destination in (("commands", commands), ("events", events)):
        declarations = descriptor.get(kind, {})
        for name, declaration in declarations.items():
            if not name.startswith(plugin_id + "."):
                raise ValueError(f"Invalid plugin operation namespace: {name}")
            fields = _schema(declaration["input" if kind == "commands" else "payload"])
            output = _schema(declaration["output"]) if kind == "commands" else None
            destination[name] = fields, output
            if kind == "commands":
                executor = declaration.get("executor", "inline")
                if executor not in ("inline", "process"):
                    raise ValueError(f"Unknown executor for {name}")
                worker = declaration.get("worker_entry")
                use_process = executor == "process" or name in process_commands
                if worker is None and use_process:
                    raise ValueError(f"Process command {name} requires worker_entry")
                if worker is not None:
                    if not isinstance(worker, str):
                        raise ValueError(f"Invalid worker_entry for {name}")
                    module, separator, function = worker.partition(":")
                    if not separator or not _module.fullmatch(module) or not _identifier.fullmatch(function):
                        raise ValueError(f"Invalid worker_entry for {name}")
                    base = module.replace(".", "/")
                    source = files.get(base + ".py") or files.get(base + "/__init__.py")
                    if source is None or not source.is_relative_to(python_path):
                        raise ValueError(f"Worker entry {worker} is outside the {plugin_id} wheel")
                    workers[name] = WorkerEntry(module, function, python_path, source), use_process
    if set(process_commands) - commands.keys():
        raise ValueError(f"Unknown process command for plugin {plugin_id}")

    operations = {"commands": {}, "events": {}}
    permissions = descriptor.get("permissions", {})
    for permission, declaration in permissions.items():
        if not permission.startswith(plugin_id + ":"):
            raise ValueError(f"Invalid plugin permission namespace: {permission}")
        scope = declaration["scope"]
        if scope["kind"] not in {"exact-set", "each-of"}:
            raise ValueError(f"Unsupported scope for {permission}")
        batch = scope["kind"] == "each-of"
        for kind, source in (("commands", commands), ("events", events)):
            for name in _list(declaration.get(kind, []), kind):
                fields, output = source[name]
                if batch and (kind != "commands" or name in workers):
                    raise ValueError("Batch permissions require in-process commands")
                if name in operations[kind] or fields.get(scope["argument"]) is not (list if batch else str):
                    raise ValueError(f"Invalid or duplicate permission mapping for {name}")
                worker, use_process = workers.get(name, (None, False)) if kind == "commands" else (None, False)
                operations[kind][name] = Operation(permission, scope["argument"], fields, output,
                                                   worker if use_process else None, batch)
    if operations["commands"].keys() != commands.keys() or operations["events"].keys() != events.keys():
        raise ValueError(f"Every operation on {plugin_id} needs a permission")
    groups = {}
    for name, group in descriptor.get("permission_sets", {}).items():
        if not name.startswith(plugin_id + ":"):
            raise ValueError(f"Invalid permission group namespace: {name}")
        groups[name] = _list(group["permissions"], "permissions")
    plugin = Plugin(plugin_id, distribution.metadata["Name"], distribution.version, entry, files,
                    tuple(_list(descriptor.get("requires_plugins", []), "requires_plugins")),
                    operations["commands"], operations["events"], groups)
    plugin.verify_resolution(entry.module)
    for worker, _ in workers.values():
        plugin.verify_resolution(worker.module)
    return plugin


class PluginContext:
    def __init__(self, plugin, commands, cleanup, config):
        self.state = {}
        self.config = config
        self.options = deepcopy(config.plugin_options.get(plugin.id, {}))
        self._service = None
        self._plugin = plugin
        self._commands = commands
        self._cleanup = cleanup
        self._setup = True

    def provide(self, service):
        """Expose one Python-only service after the entire plugin plan succeeds."""
        if not self._setup or self._service is not None or service is None:
            raise ValueError("Provide one non-null service during plugin setup")
        self._service = service

    def bind(self, name, handler, *, with_context=False):
        if not self._setup or name not in self._plugin.commands or name in self._commands or not callable(handler):
            raise ValueError(f"Cannot register plugin command {name}")
        operation = self._plugin.commands[name]
        self._commands[name] = Command(
            operation.permission, operation.scope, operation.fields,
            handler if operation.worker is None else None,
            with_context if operation.worker is None else False, operation.output, operation.worker,
            each_scope=operation.each_scope,
        )

    def on_close(self, callback):
        if not self._setup:
            raise RuntimeError("Plugin setup has finished")

        def cleanup():
            try:
                callback()
            except Exception:
                _log.exception("Plugin %s cleanup failed", self._plugin.id)

        self._cleanup.callback(cleanup)


@dataclass(frozen=True)
class PluginPlan:
    entries: tuple[Plugin, ...]
    authority: Authority
    config: ProjectConfig

    @contextmanager
    def activate(self, app):
        old_commands, old_topics = app.commands, app.topics
        commands, topics = dict(old_commands), dict(old_topics)
        services = {}
        active = ActivePlugins(self.authority)
        with ExitStack() as cleanup:
            for plugin in self.entries:
                plugin.verify_resolution(plugin.entry.module)
                instance = plugin.entry.load()()
                context = PluginContext(plugin, commands, cleanup, self.config)
                shutdown = getattr(instance, "shutdown", None)
                if shutdown is not None:
                    context.on_close(shutdown)
                try:
                    instance.setup(context)
                finally:
                    context._setup = False
                if plugin.commands.keys() - commands.keys():
                    raise ValueError(f"Plugin {plugin.id} did not register all declared commands")
                for topic, operation in plugin.events.items():
                    topics[topic] = Topic(operation.permission, operation.scope, operation.fields)
                active.instances.append((plugin.id, instance))
                if context._service is not None:
                    services[plugin.id] = context._service
            old_services, app._services = app._services, services
            app.commands, app.topics = commands, topics
            try:
                yield active
            finally:
                app.commands, app.topics = old_commands, old_topics
                app._services = old_services


class ActivePlugins:
    def __init__(self, authority):
        self.authority = authority
        self.instances = []

    def notify(self, hook, *args):
        for plugin_id, instance in self.instances:
            try:
                method = getattr(instance, hook, None)
                if method is not None and method(*args) is False and hook == "on_navigation":
                    return False
            except Exception:
                _log.exception("Plugin %s hook %s failed", plugin_id, hook)
                if hook == "on_navigation":
                    return False
        return True


def prepare_plugins(config, app, *, platform, distributions=None):
    installed = {}
    if config.plugins:
        requested = {_canonical(name) for _, name in config.plugins}
        for distribution in metadata.distributions() if distributions is None else distributions:
            name = distribution.metadata.get("Name")
            if name and _canonical(name) in requested:
                installed.setdefault(_canonical(name), []).append(distribution)
    descriptors = {}
    process_commands = dict(config.process_commands)
    for plugin_id, name in config.plugins:
        matches = installed.get(_canonical(name), ())
        if len(matches) != 1:
            raise ValueError(f"Expected one installed distribution {name} for plugin {plugin_id}")
        try:
            descriptors[plugin_id] = _descriptor(plugin_id, matches[0], platform,
                                                 process_commands.get(plugin_id, ()))
        except (KeyError, AttributeError, OSError, TypeError, ValueError) as error:
            raise ValueError(f"Plugin {plugin_id}: {error}") from error

    remaining = dict(descriptors)
    ordered = {}
    while remaining:
        for plugin in remaining.values():
            missing = set(plugin.requires) - descriptors.keys()
            if missing:
                raise ValueError(f"Plugin {plugin.id} requires enabled plugins: {', '.join(sorted(missing))}")
        ready = sorted(pid for pid, plugin in remaining.items() if set(plugin.requires) <= ordered.keys())
        if not ready:
            raise ValueError(f"Plugin dependency cycle: {', '.join(sorted(remaining))}")
        ordered.update((pid, remaining.pop(pid)) for pid in ready)

    commands, events, groups = set(app.commands), set(app.topics), {}
    permissions = {entry.permission for entry in (*app.commands.values(), *app.topics.values())}
    for plugin in ordered.values():
        owned_permissions = {entry.permission for entry in (*plugin.commands.values(), *plugin.events.values())}
        if commands & plugin.commands.keys() or events & plugin.events.keys() or permissions & owned_permissions:
            raise ValueError(f"Plugin {plugin.id} collides with an application command, event or permission")
        commands.update(plugin.commands)
        events.update(plugin.events)
        permissions.update(owned_permissions)
        groups.update(plugin.groups)
    authority = Authority.load(config.authority, permissions=permissions, windows=set(config.windows),
                               permission_sets=groups)
    return PluginPlan(tuple(ordered.values()), authority, config)
