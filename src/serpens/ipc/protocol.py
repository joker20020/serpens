from collections.abc import Callable, Mapping
from dataclasses import dataclass
import json
import secrets

from .authority import Authority, Peer
from .isolation import IsolationChannel


@dataclass(frozen=True)
class Command:
    permission: str
    scope_argument: str
    fields: set[str]
    handler: Callable[..., dict]


@dataclass(frozen=True)
class Topic:
    permission: str
    scope_field: str


class Session:
    """Routes messages for one committed document. The host supplies its identity."""

    def __init__(
        self, mode: str, window: str, peer: Peer, authority: Authority, trace: list,
        commands: Mapping[str, Command], topics: Mapping[str, Topic],
    ):
        self.id = secrets.token_hex(16)
        self.peer = peer
        self.authority = authority
        self.channel = IsolationChannel(self.id, window) if mode == "isolation" else None
        self.trace = trace
        self.commands = commands
        self.topics = topics
        self.ready = False
        self.subscriptions: dict[str, tuple[str, str]] = {}

    def record(self, stage: str, operation: str, request: str | None = None) -> None:
        self.trace.append({"stage": stage, "window": self.peer.window, "operation": operation, "id": request})

    def receive(self, raw: str) -> dict | None:
        if len(raw.encode()) > 65536:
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
        command_name = message.get("command")
        if kind == "invoke" and isinstance(command_name, str) and command_name in self.commands:
            command = self.commands[command_name]
            args = message.get("args")
            if not isinstance(args, dict) or set(args) != command.fields or any(
                not isinstance(value, str) for value in args.values()
            ):
                return self.error(request, "INVALID_ARGUMENT")
            if not self.authorize(request, command.permission, args[command.scope_argument]):
                return self.error(request, "PERMISSION_DENIED")
            self.record("handler", command_name, request)
            value = command.handler(**args)
            if value is None:
                return self.error(request, "NOT_FOUND")
            return self.message("result", id=request, value=value)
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
            if len(self.subscriptions) >= 32:
                return self.error(request, "BUSY")
            subscription = secrets.token_hex(16)
            self.subscriptions[subscription] = topic_name, scope
            return self.message("result", id=request, value={"subscription": subscription})
        if kind == "unsubscribe":
            subscription = message.get("subscription")
            if not isinstance(subscription, str) or subscription not in self.subscriptions:
                return self.error(request, "INVALID_ARGUMENT")
            del self.subscriptions[subscription]
            return self.message("result", id=request, value=None)
        return self.error(request, "INVALID_ARGUMENT")

    def authorize(self, request: str, permission: str, collection: str) -> bool:
        allowed = self.authority.allows(self.peer, permission, collection)
        self.record("allowed" if allowed else "denied", permission, request)
        return allowed

    def events(self, topic_name: str, payload: dict) -> list[dict]:
        topic = self.topics[topic_name]
        scope = payload.get(topic.scope_field)
        if not isinstance(scope, str) or not self.authority.allows(self.peer, topic.permission, scope):
            return []
        return [
            self.message("event", subscription=subscription, topic=topic_name, payload=payload)
            for subscription, entry in self.subscriptions.items() if entry == (topic_name, scope)
        ]

    def message(self, kind: str, **fields) -> dict:
        return {"v": 1, "type": kind, "session": self.id, **fields}

    def error(self, request: str, code: str) -> dict:
        return self.message("error", id=request, error={"code": code})
