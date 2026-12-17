import "./desktop.js";

const canvas = document.querySelector("canvas");
const status = document.querySelector("#status");
const cycles = document.querySelector("#cycles");
const buttons = document.querySelectorAll("button");
let rows = [];
let shape = "tide";
let request = 0;

function draw() {
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  canvas.width = w * devicePixelRatio;
  canvas.height = h * devicePixelRatio;
  const ctx = canvas.getContext("2d");
  ctx.scale(devicePixelRatio, devicePixelRatio);
  ctx.fillStyle = "#263545";
  for (let x = 12; x < w; x += 24) {
    for (let y = 12; y < h; y += 24) ctx.fillRect(x, y, 1.5, 1.5);
  }
  const color = ctx.createLinearGradient(0, 0, w, 0);
  color.addColorStop(0, "#41ac96");
  color.addColorStop(0.3, "#76ffcb");
  color.addColorStop(0.55, "#54dcff");
  color.addColorStop(0.8, "#ab91ff");
  color.addColorStop(1, "#dd93fb");
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.45;
  rows.forEach((row, i) => {
    const depth = i / (rows.length - 1);
    ctx.globalAlpha = 0.5 + depth * 0.5;
    ctx.beginPath();
    row.forEach((value, j) => {
      const x = j / (row.length - 1);
      ctx.lineTo(x * w, h * (0.35 + depth * 0.3 - value * 0.00265));
    });
    ctx.stroke();
  });
}

async function update() {
  const id = ++request;
  document.querySelector("#count").value = cycles.value;
  for (const button of buttons) button.setAttribute("aria-pressed", button.id === shape);
  try {
    const data = await window.serpens.invoke("wave.sample", {
      scope: "preview", shape, cycles: Number(cycles.value),
    });
    if (id !== request) return;
    rows = data;
    draw();
    canvas.dataset.shape = shape;
    status.classList.remove("error");
    status.textContent = "Connected";
  } catch (error) {
    if (id !== request) return;
    status.classList.add("error");
    status.textContent = error.message;
  }
}

for (const button of buttons) {
  button.onclick = () => { shape = button.id; update(); };
}
cycles.oninput = update;
new ResizeObserver(draw).observe(canvas);
update();
