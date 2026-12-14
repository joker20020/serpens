"""Installed Unix launch, first-run consent and desktop event normalization."""

from contextvars import ContextVar
from hashlib import sha256
import locale
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

from serpens.activation import Inbox, parse_open


current = ContextVar("serpens_platform_inbox", default=None)


def desktop_events(config, values):
    """Desktop files can supply local paths, file URIs and declared URLs together."""
    if len(values) > config.activation.capacity:
        raise ValueError("Too many desktop arguments")
    events = []
    for value in values:
        if len(value) > 16384 or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Invalid desktop argument")
        if value.lower().startswith("file:"):
            uri = urlsplit(value)
            if (uri.netloc.lower() not in ("", "localhost") or uri.query or uri.fragment
                    or re.search(r"%(?![a-fA-F0-9]{2})", value)):
                raise ValueError("Only local file URIs are supported")
            value = unquote(uri.path, errors="strict")
            if not Path(value).is_absolute():
                raise ValueError("Expected an absolute file URI")
        kind = "file" if Path(value).is_absolute() else "url"
        events.extend(parse_open(config, [kind, value]))
    return events


def _ask(text, title, chinese):
    yes, no = ("接受", "拒绝") if chinese else ("Accept", "Decline")
    if sys.platform == "darwin":
        import AppKit as NS
        NS.NSApplication.sharedApplication()
        alert = NS.NSAlert.alloc().init()
        alert.setMessageText_(title)
        view = NS.NSScrollView.alloc().initWithFrame_(((0, 0), (500, 300)))
        view.setHasVerticalScroller_(True)
        label = NS.NSTextView.alloc().initWithFrame_(((0, 0), (480, 300)))
        label.setEditable_(False)
        label.setString_(text)
        view.setDocumentView_(label)
        alert.setAccessoryView_(view)
        alert.addButtonWithTitle_(no)
        alert.addButtonWithTitle_(yes)
        return alert.runModal() == NS.NSAlertSecondButtonReturn
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import GLib, Gtk

    if not Gtk.init_check():
        return False
    loop = GLib.MainLoop()
    dialog = Gtk.Dialog(title=title, modal=True)
    dialog.add_button(no, Gtk.ResponseType.CANCEL)
    dialog.add_button(yes, Gtk.ResponseType.ACCEPT)
    area = Gtk.ScrolledWindow(min_content_width=500, min_content_height=300)
    label = Gtk.TextView(editable=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    label.get_buffer().set_text(text)
    area.set_child(label)
    dialog.get_content_area().append(area)
    responses = []

    def response(dialog, result):
        responses.append(result)
        loop.quit()

    dialog.connect("response", response)
    dialog.present()
    loop.run()
    dialog.destroy()
    return responses == [Gtk.ResponseType.ACCEPT]


def consent(config, home):
    license = config.build.license
    if not license or not license.require_acceptance:
        return True
    tag = (locale.getlocale()[0] or "en_US").replace("_", "-")
    raw, text = license.read(config.root, license.localized.get(tag, license.default))
    digest = sha256(raw).hexdigest()
    receipt = home / "license" / "accepted.sha256"
    if receipt.is_file() and receipt.read_text(encoding="ascii") == digest:
        return True
    if not _ask(text, config.title or config.package_id, tag.startswith("zh")):
        return False
    receipt.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile(dir=receipt.parent, delete=False) as temp:
        temp.write(digest.encode("ascii"))
    Path(temp.name).replace(receipt)
    return True


def launch(bundle, config, args, external, run, home):
    if args.verify or args.doctor:
        return run(bundle, config, args, None)
    if external is None:
        events = []
    elif external[:1] == ["desktop"]:
        events = desktop_events(config, external[1:])
    elif external[:1] == ["arguments"]:
        from serpens.extensions.launch import parse_arguments
        events = [parse_arguments(config, external[1:])]
    else:
        events = parse_open(config, external)
    data = home / config.package_id
    if not consent(config, data):
        return 13
    directory = data / "activation" if config.activation.single_instance else None
    with Inbox(config.activation, directory, config.identifier) as inbox:
        if not inbox.primary and not events:
            events = [("focus", "", "")]
        if events and not inbox.enqueue(events):
            return 11
        if not inbox.primary:
            return 0
        token = current.set(inbox)
        try:
            return run(bundle, config, args, inbox)
        finally:
            current.reset(token)
