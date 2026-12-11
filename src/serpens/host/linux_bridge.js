// Injected into the page world and Serpens' private WebKit script world.
(function ({appUrl, appOrigin, frameUrl, frameOrigin, hostWorld}) {
  const top = window === window.top;
  const isolation = !top && window.parent === window.top &&
    location.href.startsWith(frameUrl + "?document=");
  if (top ? location.href !== appUrl : !isolation) return;

  const up = "serpens:page-message";
  const down = "serpens:host-message";
  const listening = "serpens:page-listening";
  const initialize = "serpens:frame-key";
  const dispatch = (name, detail) => document.dispatchEvent(new CustomEvent(name, {detail}));
  if (!hostWorld) {
    if (isolation) {
      document.addEventListener(initialize, ({detail}) => {
        window.initializeIsolation?.(...JSON.parse(detail));
      }, {once: true});
      return;
    }
    const events = new EventTarget();
    const webview = Object.freeze({
      addEventListener(type, listener, options) {
        events.addEventListener(type, listener, options);
        if (type === "message") dispatch(listening, "");
      },
      removeEventListener: events.removeEventListener.bind(events),
      postMessage: (message) => dispatch(up, JSON.stringify(message)),
    });
    document.addEventListener(down, ({detail}) => {
      events.dispatchEvent(new MessageEvent("message", {data: JSON.parse(detail)}));
    });
    Object.defineProperty(window, "chrome", {value: Object.freeze({webview})});
    return;
  }

  const call = (kind, token, body) =>
    window.webkit.messageHandlers.serpens.postMessage(JSON.stringify([kind, token, body]));
  if (isolation) {
    document.addEventListener("DOMContentLoaded", async () => {
      const probe = Array.from(crypto.getRandomValues(new Uint8Array(32)),
        (byte) => byte.toString(16).padStart(2, "0")).join("");
      window.parent.postMessage({transport: "serpens-frame-claim", probe}, appOrigin);
      try {
        const key = await call("frame_claim", null, [location.href, probe]);
        if (typeof key === "string") dispatch(initialize, key);
      } catch {
        // The host revoked this document or found no matching frame.
      }
    }, {once: true});
    return;
  }

  let binding;
  let frame;
  let observer;
  let frameLoads = 0;
  let pageListening = false;
  let receiving = false;
  const frameIntact = () => frame.isConnected && frame.getAttribute("src") === binding.frameUrl &&
    !frame.hasAttribute("srcdoc") && frame.contentDocument === null;
  const revoke = () => {
    if (!binding) return;
    call("revoke", binding.token, null).catch(() => {});
    binding = null;
    observer?.disconnect();
  };
  const poll = () => {
    if (!binding) return;
    const request = {v: 1, type: "receive", session: binding.session};
    if (frame) frame.contentWindow.postMessage({transport: "serpens", request}, frameOrigin);
    else deliver(JSON.stringify(request));
  };
  const startReceiving = () => {
    if (receiving) return;
    receiving = true;
    poll();
  };
  const deliver = async (request) => {
    try {
      const reply = await call("receive", binding.token, request);
      if (binding && reply !== undefined) {
        dispatch(down, reply);
        poll();
      }
    } catch {
      // Navigation or frame teardown rejects the held native receive.
    }
  };
  document.addEventListener(up, ({detail}) => {
    if (frame && !frame.isConnected) revoke();
    if (binding && typeof detail === "string") call("send", binding.token, detail).catch(() => {});
  });
  document.addEventListener(listening, () => {
    pageListening = true;
    if (binding?.frameUrl === null) startReceiving();
  }, {once: true});
  window.addEventListener("message", (event) => {
    if (!binding || !frame || !event.isTrusted || event.origin !== frameOrigin ||
        event.source !== frame.contentWindow || !frameIntact()) return;
    const {transport, probe, initialized, session, envelope} = event.data ?? {};
    if (transport === "serpens-frame-claim") {
      call("frame_confirm", binding.token, probe).catch(() => {});
    } else if (transport === "serpens" && initialized && session === binding.session) {
      startReceiving();
    } else if (transport === "serpens-receive" && envelope?.session === binding.session) {
      deliver(JSON.stringify(envelope));
    }
  });

  Object.defineProperty(window, "serpensStart", {value: (session, token, url) => {
    if (binding) return false;
    binding = {session, token, frameUrl: url};
    if (url === null) {
      // WebKit's load notification can precede the SDK's message listener.
      if (pageListening) startReceiving();
      return true;
    }
    frame = document.createElement("iframe");
    frame.id = "serpens-isolation";
    frame.hidden = true;
    frame.setAttribute("sandbox", "allow-scripts allow-same-origin");
    frame.src = url;
    frame.addEventListener("load", (event) => {
      if (event.isTrusted && (++frameLoads !== 1 || !frameIntact())) revoke();
    });
    document.body.append(frame);
    observer = new MutationObserver((records) => {
      if (records.some((record) => record.type === "attributes" ||
          Array.from(record.removedNodes).some((node) => node.contains(frame)))) revoke();
    });
    observer.observe(document, {childList: true, subtree: true});
    observer.observe(frame, {attributes: true, attributeFilter: ["src", "srcdoc", "sandbox"]});
    return true;
  }});
})
