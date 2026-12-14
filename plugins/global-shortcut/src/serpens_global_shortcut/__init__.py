"""Serpens Windows global shortcuts. The native service belongs to the UI thread."""

import asyncio
from dataclasses import dataclass
from itertools import count
import logging
import re
from threading import get_ident
from weakref import WeakSet


_MODS = {"Ctrl": 2, "Alt": 1, "Shift": 4}
_ALIASES = {"commandorcontrol": "Ctrl", "cmdorctrl": "Ctrl", "control": "Ctrl",
            **{name.lower(): name for name in _MODS}}
_KEYS = {"Space": 0x20, "Enter": 0x0D, **{f"F{i}": 0x6F + i for i in range(1, 12)}}
# Never reassign an ID while a stale WM_HOTKEY might still be queued.
_ids = count(1)
_log = logging.getLogger(__name__)


def parse(text):
    if not isinstance(text, str) or not text.isascii():
        raise ValueError("Expected an ASCII shortcut")
    *parts, key = [item.strip().lower() for item in text.split("+")]
    mods = [_ALIASES.get(item) for item in parts]
    if not mods or None in mods or len(set(mods)) != len(mods):
        raise ValueError(f"Missing, invalid or repeated modifier: {text}")
    name = key.capitalize()
    if re.fullmatch("[A-Z0-9]", name):
        vk = ord(name)
    elif name in _KEYS:
        vk = _KEYS[name]
    else:
        raise ValueError(f"Unsupported or reserved key: {key}")
    ordered = [mod for mod in _MODS if mod in mods]
    return "+".join([*ordered, name]), sum(_MODS[mod] for mod in ordered), vk


@dataclass(frozen=True)
class _Registration:
    token: int
    owner: object
    callback: object


def _result(code=""):
    return {"ok": not code, "code": code}


class Shortcuts:
    """The Python application owns registrations made without a document owner."""

    def __init__(self, bindings, backend):
        if not isinstance(bindings, dict) or any(
            not re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", key) for key in bindings
        ):
            raise ValueError("Invalid shortcuts.bindings action IDs")
        self.bindings = {action: parse(text) for action, text in bindings.items()}
        if len(set(self.bindings.values())) != len(self.bindings):
            raise ValueError("Duplicate shortcut combinations")
        self.backend = backend
        self._thread = get_ident()
        self._registered = {}
        self._tokens = {}
        self._closed = False

    def _check(self):
        if self._closed or get_ident() != self._thread:
            raise RuntimeError("Shortcut service requires its live UI thread")

    def is_registered(self, action, *, owner=None):
        self._check()
        item = self._registered.get(action)
        return item is not None and item.owner is owner

    def register(self, actions, callback, *, owner=None):
        self._check()
        if not callable(callback):
            raise TypeError("Expected a synchronous shortcut handler")
        actions = [actions] if isinstance(actions, str) else list(actions)
        if not actions or any(a not in self.bindings for a in actions):
            return _result("UNKNOWN_ACTION")
        if len(set(actions)) != len(actions) or any(a in self._registered for a in actions):
            return _result("ALREADY_REGISTERED")
        added = []
        for action in actions:
            _, mods, key = self.bindings[action]
            token = next(_ids)
            try:
                if token > 0xBFFF:
                    raise OSError("Host hotkey IDs exhausted")
                self.backend.register(token, mods, key)
            except OSError:
                if not self.unregister(added, owner=owner)["ok"]:
                    return _result("ROLLBACK_FAILED")
                return _result("UNAVAILABLE")
            self._registered[action] = _Registration(token, owner, callback)
            self._tokens[token] = action
            added.append(action)
        return _result()

    def unregister(self, actions, *, owner=None):
        self._check()
        actions = [actions] if isinstance(actions, str) else list(dict.fromkeys(actions))
        if not all(self.is_registered(action, owner=owner) for action in actions):
            return _result("NOT_REGISTERED")
        failed = False
        for action in actions:
            item = self._registered[action]
            try:
                self.backend.unregister(item.token)
            except OSError:
                failed = True
                continue
            del self._tokens[item.token]
            del self._registered[action]
        return _result("RELEASE_FAILED" if failed else "")

    def unregister_all(self, *, owner=None):
        return self.unregister([a for a, item in self._registered.items() if item.owner is owner], owner=owner)

    def pressed(self, token, modifiers, key):
        self._check()
        action = self._tokens.get(token)
        if action is None:
            return
        name, expected, vk = self.bindings[action]
        if (modifiers, key) != (expected, vk):
            return
        self._registered[action].callback({"action": action, "shortcut": name, "id": token, "state": "Pressed"})

    def close(self):
        if self._closed:
            return
        self._check()
        for action, item in list(self._registered.items()):
            if not self.unregister(action, owner=item.owner)["ok"]:
                _log.error("Could not release shortcut %s", action)
        self._closed = True


class Plugin:
    def setup(self, ctx):
        from .windows import WindowsBackend

        if ctx.options.keys() - {"bindings"}:
            raise ValueError("Unknown shortcuts option")
        self.service = Shortcuts(ctx.options.get("bindings", {}), WindowsBackend())
        ctx.on_close(self.service.close)
        ctx.provide(self.service)
        self._tracked = WeakSet()
        self._lock = asyncio.Lock()
        ctx.bind("shortcuts.register", self.register, with_context=True)
        ctx.bind("shortcuts.unregister", self.unregister, with_context=True)
        ctx.bind("shortcuts.is_registered", self.query, with_context=True)

    def on_hotkey(self, token, modifiers, key):
        self.service.pressed(token, modifiers, key)

    async def register(self, *, actions, context):
        owner = context.window
        async with self._lock:
            if owner not in self._tracked:
                await asyncio.wrap_future(owner.on_close(lambda: self.service.unregister_all(owner=owner)))
                self._tracked.add(owner)
            context.check_cancelled()
            return await asyncio.wrap_future(owner.run_on_ui(lambda: self.service.register(
                actions, lambda event: owner.emit("shortcuts.triggered", event), owner=owner)))

    async def unregister(self, *, actions, context):
        owner = context.window
        async with self._lock:
            context.check_cancelled()
            return await asyncio.wrap_future(owner.run_on_ui(
                lambda: self.service.unregister(actions, owner=owner)))

    async def query(self, *, action, context):
        owner = context.window
        context.check_cancelled()
        return {"registered": await asyncio.wrap_future(owner.run_on_ui(
            lambda: self.service.is_registered(action, owner=owner)))}
