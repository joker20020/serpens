"""UserNotifications adapter for a real, identifiable .app bundle."""

from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Event, RLock

import Foundation as F
import UserNotifications as UN
import objc


class ResponseDelegate(F.NSObject, protocols=[objc.protocolNamed("UNUserNotificationCenterDelegate")]):
    def userNotificationCenter_willPresentNotification_withCompletionHandler_(self, center, notification, done):
        quiet = notification.request().content().userInfo().get("quiet")
        options = UN.UNNotificationPresentationOptionList
        if not quiet:
            options |= UN.UNNotificationPresentationOptionBanner | UN.UNNotificationPresentationOptionSound
        done(options)

    def userNotificationCenter_didReceiveNotificationResponse_withCompletionHandler_(self, center, response, done):
        try:
            request = response.notification().request()
            launch = request.content().userInfo().get("launch")
            key, action = str(request.identifier()), str(response.actionIdentifier())
            service = self.service
            if service is not None:
                F.NSOperationQueue.mainQueue().addOperationWithBlock_(
                    lambda: service.received(key, action, str(launch or "")))
        finally:
            done()


def _wait(submit, timeout=5):
    completed = Event()
    data = []

    def done(*args):
        data.extend(args)
        completed.set()

    submit(done)
    if not completed.wait(timeout):
        raise TimeoutError("UserNotifications did not respond")
    return data


class UserNotifications:
    def __init__(self, activate):
        self.center = UN.UNUserNotificationCenter.currentNotificationCenter()
        self.activate = activate
        self.live = {}
        self.lock = RLock()
        self.delegate = ResponseDelegate.alloc().init()
        self.delegate.service = self
        self.original = self.center.delegate()
        self.center.setDelegate_(self.delegate)
        category = UN.UNNotificationCategory.categoryWithIdentifier_actions_intentIdentifiers_options_(
            "serpens", [], [], UN.UNNotificationCategoryOptionCustomDismissAction)
        self.center.setNotificationCategories_(F.NSSet.setWithObject_(category))

    @staticmethod
    def compose(title, body, image, launch, quiet):
        return title, body, image, launch

    def status(self):
        try:
            settings, = _wait(self.center.getNotificationSettingsWithCompletionHandler_)
        except TimeoutError:
            return "unknown"
        return {0: "undecided", 1: "denied", 2: "granted", 3: "granted", 4: "granted"}.get(
            settings.authorizationStatus(), "unknown")

    def request(self):
        options = UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound
        try:
            granted, error = _wait(lambda done: self.center.requestAuthorizationWithOptions_completionHandler_(
                options, done), timeout=60)
        except TimeoutError:
            return "unknown"
        if error:
            return "unknown"
        return "granted" if granted else "denied"

    def received(self, key, action, launch):
        with self.lock:
            callback = self.live.pop(key, None)
        if action == UN.UNNotificationDefaultActionIdentifier and launch:
            self.activate(launch)
        elif action == UN.UNNotificationDismissActionIdentifier and callback:
            callback("dismissed")

    def show(self, key, values, expires, quiet, callback, capacity):
        title, body, image, launch = values
        content = UN.UNMutableNotificationContent.alloc().init()
        content.setTitle_(title)
        content.setBody_(body)
        content.setCategoryIdentifier_("serpens")
        content.setUserInfo_({"launch": launch, "quiet": quiet})
        if not quiet:
            content.setSound_(UN.UNNotificationSound.defaultSound())
        with TemporaryDirectory() as directory:
            if image:
                # The OS can take ownership of attachment files. Always pass a private copy.
                copy = Path(directory) / "icon.png"
                shutil.copyfile(image, copy)
                attachment, error = UN.UNNotificationAttachment.attachmentWithIdentifier_URL_options_error_(
                    "icon", F.NSURL.fileURLWithPath_(str(copy)), None, None)
                if error:
                    raise OSError("Cannot attach notification image")
                content.setAttachments_([attachment])
            request = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(key, content, None)
            error, = _wait(lambda done: self.center.addNotificationRequest_withCompletionHandler_(request, done))
            if error:
                raise OSError("UserNotifications rejected this request")
        with self.lock:
            self.live[key] = callback
            while len(self.live) > capacity:
                self.live.pop(next(iter(self.live)))

    def cancel(self, key):
        self.center.removePendingNotificationRequestsWithIdentifiers_([key])
        self.center.removeDeliveredNotificationsWithIdentifiers_([key])
        with self.lock:
            self.live.pop(key, None)

    def close(self):
        self.center.setDelegate_(self.original)
        self.delegate.service = None
        with self.lock:
            self.live.clear()
