# Wave Lab

[Serpens](../../README.md) · [English quick start](../../README.en.md#quick-start)

拖动 **Cycles**，切换 **Tide / Pulse / Echo**，看看同一个 Python 命令怎样改变窗口里的曲线。波形由 Python 标准库计算，界面用原生 HTML 与 Canvas 绘制，无需 Node.js。这个示例只绘图，不播放声音。

Drag **Cycles** or choose a waveform. Python samples 44 curves and the WebView draws them on a canvas. This visualizer uses no audio devices or Node.js dependencies.

## 运行 / Run

在仓库根目录运行，使用 Python 3.11+ 和 uv。Ubuntu 24.04 先按[平台说明](../../README.md#快速开始)安装 GTK 和 WebKitGTK，再在仓库根目录创建可访问系统包的环境。

Run the commands from the repository root with Python 3.11+ and uv. On Ubuntu, install the [system packages](../../README.en.md#quick-start) first, then create the environment with access to system bindings.

```bash
# Ubuntu 24.04 only, before the first run
uv venv --python /usr/bin/python3 --system-site-packages
```

```bash
uv run --locked python examples/wave-lab/run.py
```

退出窗口后，换用 Isolation 模式，或者执行自动验证。

Close the window to try Isolation or run the checks.

```bash
uv run --locked python examples/wave-lab/run.py --mode isolation
uv run --locked python examples/wave-lab/run.py --verify
uv run --locked python examples/wave-lab/run.py --mode isolation --verify
```

## 试着改一行 / Try one edit

在 [app.py](app.py) 中把 `0.26 * sin(2 * phase + depth)` 改成 `0.5 * sin(2 * phase + depth)`，重新运行。观察 Tide 曲线的变化，再切换到 Pulse 对比。

In [app.py](app.py), change `0.26 * sin(2 * phase + depth)` to `0.5 * sin(2 * phase + depth)` and restart. The second harmonic changes the shape of Tide. Pulse stays the same.

| 文件 / File | 作用 / Role |
| --- | --- |
| [wave.js](wave.js) · [view.html](view.html) · [wave.css](wave.css) | 发送参数并绘制最新结果。Send the shape and cycle count to Python and draw the latest reply. |
| [capabilities.toml](capabilities.toml) | 仅授权主窗口使用 `preview` 作用域。Grant the main window access to the preview scope only. |
| [app.py](app.py) | 注册 `wave.sample` 并验证切换波形和越权拒绝。Register the command and verify waveform changes and scope rejection. |
| [run.py](run.py) | 从当前仓库的 HTML 模板生成临时项目，沿用仓库环境。Stage a temporary project with the current HTML starter and reuse the repository environment. |
