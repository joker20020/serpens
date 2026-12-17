"""Sample a family of waves in Python. The WebView draws the returned heights."""
from math import exp, sin, tau

from serpens import App


def create_app() -> App:
    app = App()

    @app.command("wave.sample", permission="wave:sample", scope="scope",
                 params={"scope": str, "cycles": int, "shape": str})
    def sample(*, scope, cycles, shape):
        if not 1 <= cycles <= 8 or shape not in {"tide", "pulse", "echo"}:
            raise ValueError("Unknown waveform or cycle count")

        def height(x, depth):
            phase = tau * (cycles * x - depth * 0.68)
            if shape == "pulse":
                value = sin(phase) ** 7
            elif shape == "echo":
                value = sin(phase) * sin(phase * 1.6 + depth * 3)
            else:
                value = sin(phase + 1.4 * sin(tau * x + depth)) + 0.26 * sin(2 * phase + depth)
            return round(100 * exp(-7 * (x - 0.5) ** 2) * value)

        return [[height(i / 192, row / 43) for i in range(193)] for row in range(44)]

    return app


def verify(host):
    window = host.windows["main"]
    host.wait(lambda: window.evaluate("document.querySelector('#status').textContent === 'Connected'"),
              "initial Python render")
    window.evaluate("document.querySelector('#pulse').click()")
    host.wait(lambda: window.evaluate("document.querySelector('canvas').dataset.shape === 'pulse'"),
              "waveform change")
    denied = window.run("""await window.serpens.invoke('wave.sample',
        {scope:'other', cycles:3, shape:'tide'}).catch(error => error.message)""")
    if denied != "PERMISSION_DENIED":
        raise RuntimeError("The demo accepted a call outside the preview scope")
    return {"wave": "pulse", "denied": denied}
