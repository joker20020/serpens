from collections.abc import Callable, Mapping
from dataclasses import dataclass
import json
import logging
from math import isfinite
import secrets
from typing import TYPE_CHECKING

from .authority import Authority, Peer
from .isolation import IsolationChannel
from serpens.resources import Resources
from serpens.runtime import CommandContext, Completion, Runtime
from serpens.worker import WorkerEntry

MAX_MESSAGE_BYTES = 64 * 1024

if TYPE_CHECKING:
    from serpens.app import AppHandle, WindowHandle


@dataclass(frozen=True)
class Command:
    permission: str
    scope_argument: str
    fields: set[str] | Mapping[str, type]
    handler: Callable[..., dict] | None
    with_context: bool = False
    result_fields: Mapping[str, type] | None = None
    worker: WorkerEntry | None = None
    nullable: bool = False
    each_scope: bool = False

    def __post_init__(self):
        if self.worker is not None and (self.with_context or self.handler is not None):
            raise ValueError("Process commands accept only JSON arguments and a worker entry")
        if self.worker is None and not callable(self.handler):
            raise ValueError("In-process commands require a handler")
        if isinstance(self.fields, Mapping):
            types = dict(self.fields)
        else:
            types = dict.fromkeys(self.fields, str)
        if self.each_scope:
            if self.worker is not None or types.get(self.scope_argument) is not list:
                raise ValueError("Batch scope requires a list on an in-process command")
        elif types.get(self.scope_argument) is not str:
            raise ValueError("Command scope must name a string argument")
        if "context" in types or any(
            kind not in (str, int, float, bool, list, dict, type(None)) for kind in types.values()
        ):
            raise ValueError("Command fields must use JSON types and exclude context")
        object.__setattr__(self, "fields", types)


@dataclass(frozen=True)
class Topic:
    permission: str
    scope_field: str
    fields: Mapping[str, type] | None = None


def _matches_type(value, kind: type) -> bool:
    if kind is float and type(value) in (int, float):
        try:
            return isfinite(value)
        except OverflowError:
            return False
    return type(value) is kind


class Session:
    """Routes messages for one committed document. The host supplies its identity."""

    def __init__(
        self, mode: str, window: str, peer: Peer, authority: Authority, trace: list,
        commands: Mapping[str, Command], topics: Mapping[str, Topic], runtime: Runtime,
        window_handle: Callable[[str], "WindowHandle"] | None = None,
        app_handle: "AppHandle | None" = None,
        sender: Callable | None = None,
    ):
        self.id = secrets.token_hex(16)
        self.peer = peer
        self.authority = authority
        self.channel = IsolationChannel(self.id, window) if mode == "isolation" else None
        self.trace = trace
        self.commands = commands
        self.topics = topics
        self.runtime = runtime
        self._sender = sender
        self._created = set()
        runtime.documents[self.id] = self
        self.resources = Resources(runtime.settings)
        self.window_handle = window_handle(self.id) if window_handle is not None else None
        self.app_handle = app_handle
        self.ready = False
        self.closed = False
        self._cleanups: list[Callable[[], None]] = []
        self.pending: dict[str, str] = {}
        self.subscriptions: dict[str, tuple[str, str]] = {}
        self.unacknowledged_events: dict[str, str] = {}
        self.event_receipts: dict[str, Callable] = {}

    def record(self, stage: str, operation: str, request: str | None = None, **details) -> None:
        self.trace.append({"stage": stage, "window": self.peer.window, "operation": operation,
                           "session": self.id, "id": request, **details})

    def receive(self, raw: str) -> dict | None:
        if self.closed or len(raw.encode()) > MAX_MESSAGE_BYTES:
            return None
        try:
            message = json.loads(raw)
            if not isinstance(message, dict):
                return None
            if self.channel:
                message = self.channel.open(message)
        except (ValueError, RecursionError):
            self.record("envelope_rejected", "receive")
            return None
        if message.get("session") != self.id or type(message.get("v")) is not int or message["v"] != 1:
            return None
        kind = message.get("type")
        if kind == "hello":
            if not self.ready:
                self.ready = True
                return self.message("ready")
            return None
        request = message.get("id")
        if not self.ready or not isinstance(request, str) or not 0 < len(request) <= 80:
            return None
        if kind == "cancel":
            return self.cancel(request)
        if kind == "event_ack":
            self.unacknowledged_events.pop(request, None)
            receipt = self.event_receipts.pop(request, None)
            if receipt is not None:
                receipt()
            return None
        if request in self.pending:
            return None
        command_name = message.get("command")
        if kind == "invoke" and isinstance(command_name, str) and command_name in self.commands:
            command = self.commands[command_name]
            args = message.get("args")
            if not isinstance(args, dict) or args.keys() != command.fields.keys() or any(
                not _matches_type(args[field], kind) for field, kind in command.fields.items()
            ):
                return self.error(request, "INVALID_ARGUMENT")
            scope = args[command.scope_argument]
            if command.each_scope:
                if (not scope or not all(isinstance(item, str) and item for item in scope)
                        or len(set(scope)) != len(scope)):
                    return self.error(request, "INVALID_ARGUMENT")
                if not all(self.authorize(request, command.permission, item) for item in scope):
                    return self.error(request, "PERMISSION_DENIED")
            elif not self.authorize(request, command.permission, scope):
                return self.error(request, "PERMISSION_DENIED")
            from serpens.ipc.desktop import route_event
            if command.handler is route_event:
                return route_event(self, request, **args)
            context = CommandContext(self.resources, self.window_handle, self.app_handle, self)
            for field, kind in command.fields.items():
                if kind is float:
                    args[field] = float(args[field])
            if command.with_context:
                args["context"] = context
            if len(self.pending) >= self.runtime.settings.max_pending_commands or not self.runtime.submit(
                (self.id, request), command.handler, args, context,
                on_start=lambda: self.record("handler", command_name, request),
                worker=command.worker, scope=(command.scope_argument, scope) if command.worker else None,
                on_worker=lambda stage, task, pid: self.record(stage, command_name, request, task=task, pid=pid),
            ):
                return self.error(request, "BUSY")
            self.pending[request] = command_name
            return None
        topic_name = message.get("topic")
        if kind == "subscribe" and isinstance(topic_name, str) and topic_name in self.topics:
            topic = self.topics[topic_name]
            filters = message.get("filter")
            if not isinstance(filters, dict) or set(filters) != {topic.scope_field}:
                return self.error(request, "INVALID_ARGUMENT")
            scope = filters[topic.scope_field]
            if not isinstance(scope, str):
                return self.error(request, "INVALID_ARGUMENT")
            if not self.authorize(request, topic.permission, scope):
                return self.error(request, "PERMISSION_DENIED")
            if len(self.subscriptions) >= self.runtime.settings.max_subscriptions:
                return self.error(request, "BUSY")
            subscription = secrets.token_hex(16)
            self.subscriptions[subscription] = topic_name, scope
            if topic_name == "serpens.system" and scope in self._created and self.app_handle:
                self.app_handle.run_on_ui(lambda: self._replay_creation(subscription, scope))
            return self.message("result", id=request, value={"subscription": subscription})
        if kind == "unsubscribe":
            subscription = message.get("subscription")
            if not isinstance(subscription, str) or subscription not in self.subscriptions:
                return self.error(request, "INVALID_ARGUMENT")
            del self.subscriptions[subscription]
            for event, owner in self.unacknowledged_events.items():
                if owner == subscription:
                    receipt = self.event_receipts.pop(event, None)
                    if receipt is not None:
                        receipt()
            self.unacknowledged_events = {
                event: owner for event, owner in self.unacknowledged_events.items() if owner != subscription
            }
            return self.message("result", id=request, value=None)
        return self.error(request, "INVALID_ARGUMENT")

    def cancel(self, request: str) -> dict | None:
        command = self.pending.pop(request, None)
        if command is None:
            return None
        self.runtime.cancel((self.id, request))
        self.record("cancelled", command, request)
        return self.error(request, "CANCELLED")

    def complete(self, result: Completion) -> dict | None:
        session, request = result.key
        if session != self.id:
            return None
        command = self.pending.pop(request, None)
        if command is None:
            return None
        if result.error:
            return self.error(request, result.error)
        if result.value is None and not self.commands[command].nullable:
            return self.error(request, "NOT_FOUND")
        fields = self.commands[command].result_fields
        if fields is not None and (
            not isinstance(result.value, dict) or result.value.keys() != fields.keys()
            or any(not _matches_type(result.value[field], kind) for field, kind in fields.items())
        ):
            return self.error(request, "INTERNAL")
        response = self.message("result", id=request, value=result.value)
        try:
            size = len(json.dumps(response, allow_nan=False))
        except (TypeError, ValueError, RecursionError):
            return self.error(request, "INTERNAL")
        if size > MAX_MESSAGE_BYTES:
            return self.error(request, "RESPONSE_TOO_LARGE")
        return response

    def on_close(self, callback: Callable[[], None]) -> None:
        if self.closed:
            raise RuntimeError("Window document is closed")
        if not callable(callback):
            raise TypeError("Document cleanup must be callable")
        if len(self._cleanups) >= self.runtime.settings.max_resources:
            raise RuntimeError("Document cleanup capacity reached")
        self._cleanups.append(callback)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.runtime.documents.pop(self.id, None)
        self.ready = False
        self.channel = None
        for request in self.pending:
            self.runtime.cancel((self.id, request))
        self.pending.clear()
        self.subscriptions.clear()
        self.unacknowledged_events.clear()
        self.event_receipts.clear()
        while self._cleanups:
            cleanup = self._cleanups.pop()
            try:
                cleanup()
            except Exception:
                logging.getLogger(__name__).exception("Document cleanup failed")
        self.runtime.cleanup_resources(self.resources)

    def authorize(self, request: str, permission: str, collection: str) -> bool:
        allowed = self.authority.allows(self.peer, permission, collection)
        self.record("allowed" if allowed else "denied", permission, request)
        return allowed

    def deliver(self, topic, payload):
        if not self.ready or not self._sender or topic not in self.topics:
            return 0
        count = 0
        for message in self.events(topic, payload):
            if self._sender(message) is False:
                self.unacknowledged_events.pop(message["event_id"], None)
            else:
                count += 1
        return count

    def _replay_creation(self, subscription, scope):
        data = {"event": scope, "source": self.peer.window, "payload": {"label": self.peer.window}}
        if self._sender and subscription in self.subscriptions:
            for message in self.events("serpens.system", data, only=subscription):
                self._sender(message)

    def system_event(self, event, payload=None):
        name = event if event.startswith("tauri://") else "tauri://" + event
        if name in ("tauri://window-created", "tauri://webview-created"):
            self._created.add(name)
        return self.deliver("serpens.system", {"event": name, "source": self.peer.window,
                                               "payload": {} if payload is None else payload})

    def publish_channel(self, channel, payload):
        if not isinstance(channel, str) or not channel or len(channel) > 80:
            raise ValueError("Invalid channel")
        return self.deliver("serpens.channel", {"stream": "receive", "id": channel, "data": payload})

    def events(self, topic_name: str, payload: dict, *, only=None) -> list[dict]:
        topic = self.topics[topic_name]
        if topic.fields is not None and (
            payload.keys() != topic.fields.keys()
            or any(not _matches_type(payload[field], kind) for field, kind in topic.fields.items())
        ):
            return []
        scope = payload.get(topic.scope_field)
        if not self.ready or not isinstance(scope, str) or not self.authority.allows(self.peer, topic.permission, scope):
            return []
        available = self.runtime.settings.max_pending_events - len(self.unacknowledged_events)
        messages = []
        for subscription, entry in self.subscriptions.items():
            if len(messages) >= available:
                break
            if entry == (topic_name, scope) and (only is None or subscription == only):
                event_id = secrets.token_hex(16)
                event = self.message("event", subscription=subscription, topic=topic_name,
                                     event_id=event_id, payload=payload)
                if len(json.dumps(event, allow_nan=False)) > MAX_MESSAGE_BYTES:
                    break
                self.unacknowledged_events[event_id] = subscription
                messages.append(event)
        return messages

    def message(self, kind: str, **fields) -> dict:
        return {"v": 1, "type": kind, "session": self.id, **fields}

    def error(self, request: str, code: str) -> dict:
        return self.message("error", id=request, error={"code": code})
