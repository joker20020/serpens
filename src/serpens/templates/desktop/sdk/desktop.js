import { Bridge } from "./bridge.js";

const bridge = new Bridge();
Object.defineProperty(window, "serpens", {
  value: Object.freeze({
    invoke: bridge.invoke.bind(bridge),
    listen: bridge.listen.bind(bridge),
  }),
});

const status = document.querySelector("#serpens-status");
if (status) {
  window.serpens.invoke("app.ping", { scope: "desktop", name: "Serpens" })
    .then(({ message }) => { status.textContent = message; })
    .catch((error) => { status.textContent = error.message; });
}
