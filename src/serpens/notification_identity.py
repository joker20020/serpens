"""Stable, version-independent identity for the optional Windows notifications plugin."""

import hashlib
import importlib
import re


def enabled(config):
    return any(name == "notifications" and re.sub(r"[-_.]+", "-", dist.lower()) == "serpens-notifications"
               for name, dist in config.plugins)


def scheme(identifier):
    return "serpens-toast-" + hashlib.sha256(identifier.lower().encode()).hexdigest()[:32]


def load_plugin(plan):
    plugin = next(entry for entry in plan.entries if entry.id == "notifications")
    plugin.verify_resolution(plugin.entry.module)
    return importlib.import_module(plugin.entry.module)


def identity(config):
    if not enabled(config):
        return None
    return {"id": config.identifier, "icon": config.plugin_options["notifications"].get("app_icon", "sdk/serpens.png")}
