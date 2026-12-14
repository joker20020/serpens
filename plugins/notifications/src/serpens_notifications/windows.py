"""Native toasts. All WinRT objects are created and released on a dedicated thread."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from xml.etree import ElementTree as ET


def xml_for(title, body, image, launch, quiet):
    attrs = {"activationType": "protocol", "launch": launch} if launch else {}
    toast = ET.Element("toast", attrs)
    binding = ET.SubElement(ET.SubElement(toast, "visual"), "binding", template="ToastGeneric")
    ET.SubElement(binding, "text").text = title
    if body:
        ET.SubElement(binding, "text").text = body
    if image:
        ET.SubElement(binding, "image", placement="appLogoOverride", src=image.as_uri())
    if quiet:
        ET.SubElement(toast, "audio", silent="true")
    return ET.tostring(toast, encoding="unicode")


def tag(category, notification_id):
    return sha256(f"{category}/{notification_id}".encode()).hexdigest()[:16]


class Windows:
    def __init__(self, identifier):
        self.identifier = identifier
        self.executor = ThreadPoolExecutor(1, thread_name_prefix="serpens-notifications")
        self.live = {}

    def _run(self, operation, *args):
        return self.executor.submit(operation, *args).result()

    def status(self):
        return self._run(self._status)

    def _status(self):
        from winrt.windows.ui.notifications import ToastNotificationManager
        try:
            setting = ToastNotificationManager.create_toast_notifier(self.identifier).setting
        except OSError:
            return "unknown"
        return {0: "granted", 1: "denied", 2: "denied", 3: "denied", 4: "unsupported"}.get(int(setting), "unknown")

    def show(self, *args):
        self._run(self._show, *args)

    def _show(self, key, xml, expires, quiet, callback, capacity):
        from winrt.windows.data.xml.dom import XmlDocument
        from winrt.windows.ui.notifications import ToastNotification, ToastNotificationManager

        document = XmlDocument()
        document.load_xml(xml)
        toast = ToastNotification(document)
        toast.tag = key
        toast.group = "serpens"
        toast.suppress_popup = quiet
        toast.expiration_time = datetime.fromtimestamp(expires, timezone.utc)
        token = toast.add_dismissed(lambda _, args: callback(args.reason.name.lower()))
        try:
            ToastNotificationManager.create_toast_notifier(self.identifier).show(toast)
        except Exception:
            toast.remove_dismissed(token)
            raise
        self._release(key)
        while len(self.live) >= capacity:
            self._release(next(iter(self.live)))
        self.live[key] = toast, token

    def _release(self, key):
        entry = self.live.pop(key, None)
        if entry:
            toast, token = entry
            toast.remove_dismissed(token)

    def cancel(self, key):
        self._run(self._cancel, key)

    def _cancel(self, key):
        from winrt.windows.ui.notifications import ToastNotificationManager
        ToastNotificationManager.history.remove(key, "serpens", self.identifier)
        self._release(key)

    def close(self):
        try:
            self._run(self._close)
        finally:
            self.executor.shutdown()

    def _close(self):
        for key in list(self.live):
            self._release(key)
