"""Framework commands shared by all WebView hosts. All grants are explicit."""

import base64
import io
import json
import os
import re
from threading import Lock

from .protocol import Command, Topic, MAX_MESSAGE_BYTES

MAX_BYTES = 8 * 1024 * 1024
CHUNK = 16 * 1024


def route_event(session, request, *, route, body):
    # Called on the host UI thread after authorization of the entire name@target.
    name, _, target = route.partition("@")
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{0,95}", name) or name.startswith("serpens.") or not target:
        return session.error(request, "INVALID_ARGUMENT")
    payload = {"event": name, "source": session.peer.window, "target": target, "payload": body.get("payload")}
    try:
        if len(json.dumps(payload, allow_nan=False)) > MAX_MESSAGE_BYTES - 1024:
            return session.error(request, "MESSAGE_TOO_LARGE")
    except (ValueError, RecursionError):
        return session.error(request, "INVALID_ARGUMENT")
    recipients = [doc for doc in list(session.runtime.documents.values()) if doc.ready
                  and (target == "*" or doc.peer.window == target)
                  and doc.authority.allows(doc.peer, "serpens:event-listen", name)]
    for doc in recipients:
        count = list(doc.subscriptions.values()).count(("serpens.event", name))
        if count + len(doc.unacknowledged_events) > doc.runtime.settings.max_pending_events:
            return session.error(request, "BUSY")
    count = sum(doc.deliver("serpens.event", payload) for doc in recipients)
    return session.message("result", id=request, value=count)


def declared_file(config, name, external=False):
    choices = config.build.external_bins if external else config.build.resources
    if name not in choices:
        raise ValueError("Resource was not declared")
    path = (config.root / name).resolve()
    if not path.is_relative_to(config.root) or not path.is_file():
        raise ValueError("Invalid resource file")
    return path


class Buffer:
    def __init__(self, data=b"", size=None):
        if len(data) > MAX_BYTES:
            raise ValueError("Resource too large")
        self.data = bytearray(data)
        self.size = size
        self.lock = Lock()


def _metadata(handle, buffer):
    return {"handle": handle, "length": len(buffer.data), "size": buffer.size}


def resource(*, context, action, options):
    store = context.resources
    handle = options.get("handle")
    context.check_cancelled()
    if action == "create":
        return store.store("buffer", Buffer())
    if not isinstance(handle, str):
        return None
    try:
        if action == "close":
            store.release(handle)
            return True
        value = store.get(handle, "buffer")
        with value.lock:
            offset = options.get("offset", 0)
            if type(offset) is not int or not 0 <= offset <= len(value.data):
                return None
            if action == "write" and value.size is None and offset == len(value.data):
                data = base64.b64decode(options["data"], validate=True)
                if len(data) > CHUNK or len(data) + offset > MAX_BYTES:
                    return None
                value.data.extend(data)
                return len(value.data)
            if action == "read":
                return base64.b64encode(value.data[offset:offset + CHUNK]).decode()
            if action == "size":
                return _metadata(handle, value)
            if action == "image" and value.size is None:
                from PIL import Image, UnidentifiedImageError
                if "width" in options or "height" in options:
                    width, height = options["width"], options["height"]
                    if (type(width) is not int or type(height) is not int or min(width, height) < 1
                            or max(width, height) > 8192 or width * height * 4 != len(value.data)):
                        return None
                else:
                    try:
                        with Image.open(io.BytesIO(value.data), formats=["PNG", "JPEG", "ICO", "WEBP"]) as image:
                            width, height = image.size
                            if width * height * 4 > MAX_BYTES:
                                return None
                            value.data = bytearray(image.convert("RGBA").tobytes())
                    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
                        return None
                value.size = {"width": width, "height": height}
                return _metadata(handle, value)
    except (ValueError, KeyError, TypeError):
        return None
    return None


def path_operation(*, action, paths):
    if not paths or not all(isinstance(x, str) and "\0" not in x for x in paths):
        return None
    if action == "join":
        return os.path.join(*paths)
    if action == "resolve":
        return os.path.abspath(os.path.join(*paths))
    if len(paths) != 1:
        return None
    value = paths[0]
    operations = {
        "normalize": os.path.normpath, "dirname": os.path.dirname, "basename": os.path.basename,
        "extname": lambda x: os.path.splitext(x)[1].lstrip("."), "isAbsolute": os.path.isabs,
        "sep": lambda _: os.sep, "delimiter": lambda _: os.pathsep,
    }
    return operations[action](value) if action in operations else None


def bind(app, config):
    def permissions(*, context, permission):
        session = context._session
        return session.authority.describe(session.peer).get(permission, {"allow": [], "deny": []})

    def asset(*, context, name, operation):
        try:
            if operation == "external":
                return str(declared_file(config, name, True))
            path = declared_file(config, name)
            if operation == "resolve":
                return str(path)
            if operation == "open":
                with path.open("rb") as stream:
                    value = Buffer(stream.read(MAX_BYTES + 1))
                return _metadata(context.resources.store("buffer", value), value)
        except (OSError, ValueError):
            return None
        return None

    commands = {
        "serpens.event.emit": Command("serpens:event-send", "route", {"route": str, "body": dict}, route_event),
        "serpens.permissions": Command("serpens:permission-query", "permission", {"permission": str}, permissions, True),
        "serpens.asset": Command("serpens:asset", "name", {"name": str, "operation": str}, asset, True),
        "serpens.resource": Command("serpens:resource", "action", {"action": str, "options": dict}, resource, True),
        "serpens.path.operation": Command("serpens:path-operation", "action",
                                          {"action": str, "paths": list}, path_operation),
    }
    topics = {
        "serpens.system": Topic("serpens:system-listen", "event"),
        "serpens.event": Topic("serpens:event-listen", "event"),
        "serpens.channel": Topic("serpens:channel", "stream"),
    }
    if commands.keys() & app.commands.keys() or topics.keys() & app.topics.keys():
        raise ValueError("Reserved desktop command or event")
    app.commands.update(commands)
    app.topics.update(topics)
