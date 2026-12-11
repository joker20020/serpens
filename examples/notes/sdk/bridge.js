const isolationOrigin = "https://isolation.serpens.invalid";

export class Bridge {
  #native = window.chrome.webview;
  #session;
  #frame;
  #next = 0;
  #pending = new Map();
  #listeners = new Map();
  #onReady;
  #ready = new Promise((resolve) => { this.#onReady = resolve; });

  constructor() {
    this.#native.addEventListener("message", ({ data }) => {
      if (data?.type === "bootstrap" && !this.#session) {
        this.#start(data.session);
        return;
      }
      if (data?.session !== this.#session) return;
      if (data.type === "ready") this.#onReady();
      if (data.type === "event") this.#listeners.get(data.subscription)?.(data.payload);
      const request = this.#pending.get(data.id);
      if (data.type === "result") request?.resolve(data.value);
      if (data.type === "error") request?.reject(new Error(data.error.code));
    });
    window.addEventListener("message", (event) => {
      const frame = document.querySelector("#serpens-isolation");
      if (event.origin !== isolationOrigin || !frame || event.source !== frame.contentWindow
          || event.data?.transport !== "serpens") return;
      const { initialized, session, denied, failed, envelope } = event.data;
      if (initialized && !this.#session) {
        this.#frame = event.source;
        this.#start(session);
      } else if (envelope?.session === this.#session && this.#frame === event.source) {
        this.#native.postMessage(envelope);
      } else if (session === this.#session && this.#frame === event.source) {
        if (denied) this.#pending.get(denied)?.reject(new Error("ISOLATION_DENIED"));
        if (failed) {
          for (const request of this.#pending.values()) request.reject(new Error("ISOLATION_FAILED"));
        }
      }
    });
  }

  #start(session) {
    this.#session = session;
    this.#send({ type: "hello" });
  }

  #send(data) {
    const request = { ...data, v: 1, session: this.#session };
    if (this.#frame) this.#frame.postMessage({ transport: "serpens", request }, isolationOrigin);
    else this.#native.postMessage(request);
  }

  async #request(message, onResult, options = {}) {
    const { signal, timeoutMs = 5000 } = options;
    if (signal?.aborted) throw new Error("CANCELLED");
    await this.#ready;
    if (signal?.aborted) throw new Error("CANCELLED");
    const id = String(++this.#next);
    return new Promise((resolve, reject) => {
      const abort = () => this.#send({ type: "cancel", id });
      const settle = (callback, value) => {
        clearTimeout(timeout);
        signal?.removeEventListener("abort", abort);
        this.#pending.delete(id);
        callback(value);
      };
      const timeout = setTimeout(() => {
        if (message.type === "invoke") abort();
        settle(reject, new Error("IPC_TIMEOUT"));
      }, timeoutMs);
      signal?.addEventListener("abort", abort, { once: true });
      this.#pending.set(id, {
        resolve: (value) => {
          onResult?.(value);
          settle(resolve, value);
        },
        reject: (error) => settle(reject, error),
      });
      this.#send({ ...message, id });
    });
  }

  invoke(command, args, options) {
    return this.#request({ type: "invoke", command, args }, undefined, options);
  }

  async listen(topic, filter, callback) {
    const { subscription } = await this.#request({ type: "subscribe", topic, filter },
      (value) => this.#listeners.set(value.subscription, callback));
    return () => this.#request({ type: "unsubscribe", subscription }, () => this.#listeners.delete(subscription));
  }
}
