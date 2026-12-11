import { Bridge } from "./bridge.js";

const bridge = new Bridge();
const pendingEvents = [];
let stop;

async function read(collection, id = "42", options) {
  return bridge.invoke("notes.read", { collection, id }, options).catch((error) => error.message);
}

window.test = {
  read,
  async subscribe(collection) {
    try {
      stop = await bridge.listen("notes.changed", { collection }, (event) => pendingEvents.push(event));
      return true;
    } catch (error) {
      return error.message;
    }
  },
  nextEvent() {
    return pendingEvents.shift();
  },
  async unsubscribe() {
    await stop();
    return true;
  },
};

document.querySelector("#read").addEventListener("click", async () => {
  const result = await read("personal");
  document.querySelector("#result").textContent = result.title ?? result;
});
