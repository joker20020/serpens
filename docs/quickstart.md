# Quickstart · 用 Serpens 做一个文本统计器

在桌面窗口第一行输入 `Serpens`，第二行输入 `你好`。点击 **统计**，Python 会计算字符数和行数，按钮下方会显示 **9 个字符，2 行**。

本教程使用 npm 和 PyPI 上的 Serpens 分发版，无需克隆框架仓库。主线使用 Vue，选 React 时只需换一条创建命令和一个组件。只想用 Python 和 HTML 的读者可以直接从[原生 HTML 模板](#原生-html-模板)开始。

## 1. 准备开发环境

本教程面向 Serpens 0.5.0。安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)、Python 3.11 或更高版本，以及 Node.js 24 和 npm。原生 HTML 模板可以省略 Node.js 和 npm。开发调试阶段可以先不装 C 编译器。

- **Windows 11 x64**　Python 包已包含 WebView2 Loader。首次运行时，Serpens 会检测 WebView2 Runtime，缺少时联网安装。准备默认原生构建时，请在 Visual Studio Installer 中安装“使用 C++ 的桌面开发”，勾选 MSVC x64 和 Windows SDK。
- **Ubuntu 24.04 x86_64**　Wayland 和 X11 都需要下列系统包。后续用系统 Python 3.12 创建环境，以便加载 GI 绑定。
- **macOS**　桌面支持仍处于实验阶段，环境要求见 [macOS 实验宿主](development.md#macos-实验宿主)。

```bash
# 仅 Ubuntu
sudo apt-get install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0 build-essential python3-dev
```

## 2. 创建项目并启动模板

在准备存放项目的目录里运行以下命令。使用 React 时，把第一行末尾的 `vue` 换成 `react`。如果 npm 提示安装 `create-serpens`，确认即可。

```bash
npm create serpens@latest text-counter -- --template vue
cd text-counter
npm install
cd src-serpens
```

脚手架写入了 `pyproject.toml`，项目的 Python 环境由你在 `src-serpens/` 中创建。**仅 Ubuntu** 在第一次同步前执行这一行。

```bash
uv venv --python /usr/bin/python3 --system-site-packages
```

所有平台继续执行以下命令。

```bash
uv sync
cd ..
npm run serpens dev
```

看到桌面窗口中的 Vite 示例页后，关闭窗口。接下来一直在项目根目录 `text-counter/` 操作。你只需要改三个文件。

| 文件 | 本次改动 |
| --- | --- |
| `src-serpens/app.py` | 注册 Python 命令 `app.count` |
| `src-serpens/capabilities.toml` | 允许主窗口调用这条命令 |
| `src/App.vue` 或 `src/App.tsx` | 收集输入、调用命令、展示返回值 |

`src-serpens/serpens.toml` 已把入口指向 `app:create_app`，并声明了 `main` 窗口。Vue 和 React 的桌面资源由 CLI 在构建时生成，直接编辑 `src/` 下的组件即可。

## 3. 添加 Python 命令

打开 `src-serpens/app.py`，把下面的代码插入 `create_app()` 内的 **`return app` 之前**，保留开头的四个空格。保留模板原有的 `app.ping` 和 `verify_roundtrip()`，启动自检会用到它们。

```python
    @app.command(
        "app.count",
        permission="app:count",
        scope="scope",
        params={"scope": str, "text": str},
    )
    def count(*, scope, text):
        lines = text.splitlines()
        return {"characters": sum(len(line) for line in lines), "lines": len(lines)}
```

这里用 Python 的 `len()` 统计每一行，空格计入字符数，换行符不计入。空输入返回 0 个字符、0 行。命令要求前端传入两个字符串，`text` 是输入内容，`scope` 是供权限检查使用的作用域。

## 4. 只授权主窗口

在新项目的 `src-serpens/capabilities.toml` **末尾追加**以下内容，保留原来的 `app:ping` 授权。

```toml
[[capabilities.grants]]
permission = "app:count"
allow = ["editor"]
```

模板现有的 `[[capabilities]]` 规则匹配 `main` 窗口和应用自身页面。追加的授权只允许它在 `editor` 作用域调用统计命令。注意三处名称的对应关系。

| 用途 | 值 | 出现位置 |
| --- | --- | --- |
| 命令名 | `app.count` | Python 装饰器和前端 `invoke` |
| 权限名 | `app:count` | Python 装饰器和 TOML 的 `permission` |
| 作用域 | `editor` | TOML 的 `allow` 和前端参数 `scope` |

## 5. 替换前端组件

下面两个版本任选一个。模板已经安装 `@serpens-app/api`，无需修改 `main.ts` 或 `main.tsx`。

### Vue

将 `src/App.vue` 的内容全部替换为以下代码。

```vue
<script setup lang="ts">
import { ref } from 'vue'
import { invoke } from '@serpens-app/api/core'

type Stats = { characters: number; lines: number }
const text = ref('Serpens\n你好')
const result = ref('点击统计，交给 Python 计算')

async function count() {
  try {
    const stats = await invoke<Stats>('app.count', { scope: 'editor', text: text.value })
    result.value = `${stats.characters} 个字符，${stats.lines} 行`
  } catch (error) {
    result.value = String(error)
  }
}
</script>

<template>
  <main>
    <h1>文本统计器</h1>
    <textarea v-model="text" aria-label="待统计文本" rows="5" cols="32"></textarea>
    <p><button @click="count">统计</button></p>
    <output aria-live="polite">{{ result }}</output>
  </main>
</template>
```

### React

将 `src/App.tsx` 的内容全部替换为以下代码。

```tsx
import { useState } from 'react'
import { invoke } from '@serpens-app/api/core'

type Stats = { characters: number; lines: number }

export default function App() {
  const [text, setText] = useState('Serpens\n你好')
  const [result, setResult] = useState('点击统计，交给 Python 计算')

  async function count() {
    try {
      const stats = await invoke<Stats>('app.count', { scope: 'editor', text })
      setResult(`${stats.characters} 个字符，${stats.lines} 行`)
    } catch (error) {
      setResult(String(error))
    }
  }

  return (
    <main>
      <h1>文本统计器</h1>
      <textarea aria-label="待统计文本" rows={5} cols={32}
        value={text} onChange={event => setText(event.target.value)} />
      <p><button onClick={count}>统计</button></p>
      <output aria-live="polite">{result}</output>
    </main>
  )
}
```

## 6. 验证一次成功和一次拒绝

在项目根目录重新运行 `npm run serpens dev`。每次改完代码，先关闭原窗口再重新运行这条命令。

1. 保留预填的两行文字，点击 **统计**，应显示 **9 个字符，2 行**。清空输入再点击，应显示 **0 个字符，0 行**。
2. 关闭窗口，在前端把 `scope: 'editor'` 临时改成 `scope: 'other'`。重新启动后点击 **统计**，结果区应包含 `PERMISSION_DENIED`。Python 宿主在执行命令前拒绝了这次调用。
3. 关闭窗口，将作用域改回 `editor`。运行下面的命令切换到 Isolation，点击 **统计**，应再次看到 **9 个字符，2 行**。默认的 Brownfield 和 Isolation 使用相同的命令及授权。

```bash
npm run serpens -- dev --mode isolation
```

## 7. 打包并运行

关闭开发窗口，在项目根目录检查 `compiler.available` 是否为 `true`。模板已通过 `uv sync` 安装 Cython 和 setuptools。默认构建会编译应用后端，目录包包含 Python 运行时和运行依赖，无需 NSIS。

```bash
npm run serpens doctor
npm run serpens -- build --format bundle
```

上一步的 `--mode isolation` 只对那次启动生效。默认构建会生成 `.artifacts/dist/text-counter-0.1.0-brownfield/`。若想打包 Isolation 版，在构建命令末尾也加上 `--mode isolation`。

如果自动探测失败，可用 `--compiler` [指定位置](release.md#检查和选择编译器)。暂时没有编译器时，Windows 或 Ubuntu 可用 `npm run serpens -- build --format bundle --python-mode source` 保留源码进行验证。两种模式都可以在产物的 `manifest.json` 中检查 `python_build.mode`。

进入终端打印的产物目录，用包内的 Python 启动应用。点击 **统计**，确认结果与开发时一致。

| 平台 | 在产物目录中运行 |
| --- | --- |
| Windows PowerShell | `.\runtime\python.exe -I -B launch.py` |
| Ubuntu | `./runtime/bin/python3 -I -B launch.py` |

需要 Windows 安装器或 Ubuntu deb 时，按[构建前准备](release.md#构建前准备)安装 NSIS 或 `dpkg-deb`，再回到项目根目录运行 `npm run serpens build`。

把 `package-lock.json` 和 `src-serpens/uv.lock` 提交到应用仓库。其他开发者可以在项目根目录用 `npm ci` 还原前端依赖，在 `src-serpens/` 中用 `uv sync --locked` 还原 Python 环境。

## 原生 HTML 模板

不使用 Node.js 时，先按第 1 步准备系统依赖，再用 uv 从 PyPI 运行脚手架。以下是独立的创建流程，使用新目录即可。

```bash
uv tool run --refresh-package serpens-desktop --from serpens-desktop serpens init text-counter --template vanilla
cd text-counter/src-serpens
# 仅 Ubuntu 先执行 uv venv --python /usr/bin/python3 --system-site-packages
uv sync
uv run --no-sync serpens dev
```

`--refresh-package serpens-desktop` 让 uv 在创建项目时重新检查框架版本，避免沿用本机缓存的旧模板。创建后，项目使用 `pyproject.toml` 指定的版本。已有独立工具环境的用户也可以用 `python -m pip install --upgrade serpens-desktop` 安装后运行 `serpens init text-counter --template vanilla`。

看到 **Hello, Serpens!** 后关闭窗口。保持在 `src-serpens/` 下，按第 3、4 步修改当前目录的 `app.py` 和 `capabilities.toml`。然后在 `brownfield/index.html` 和 `isolation/index.html` 中各自替换整个 `<main id="app">…</main>`，保留两份文件原有的启动页和安全策略。

```html
<main id="app">
  <h1>文本统计器</h1>
  <textarea aria-label="待统计文本" rows="5" cols="32">Serpens
你好</textarea>
  <p><button>统计</button></p>
  <output aria-live="polite">点击统计，交给 Python 计算</output>
</main>
```

在两个 HTML 文件末尾的模块脚本标签中，只把文件名 `desktop.js` 改为 `counter.js`。新建共享文件 `sdk/counter.js`，先加载模板原来的桌面桥接模块，再绑定按钮。

```js
import './desktop.js'

const input = document.querySelector('textarea')
const output = document.querySelector('output')
document.querySelector('button').addEventListener('click', async () => {
  try {
    const stats = await window.serpens.invoke('app.count', { scope: 'editor', text: input.value })
    output.textContent = `${stats.characters} 个字符，${stats.lines} 行`
  } catch (error) {
    output.textContent = String(error)
  }
})
```

在 `src-serpens/` 中分别运行下列命令。每次启动后按第 6 步检查结果，再关闭窗口执行下一条命令。

```bash
uv run --no-sync serpens dev
uv run --no-sync serpens dev --mode isolation
uv run --no-sync serpens doctor
uv run --no-sync serpens build --format bundle
```

## 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 创建项目时 uv 提示找不到 `serpens-desktop==0.5.0` | 若 [PyPI 已有该版本](https://pypi.org/project/serpens-desktop/0.5.0/)，检查当前镜像是否已同步，再按下方命令刷新框架索引 |
| 新参数不识别或旧版提示 `Invalid build setting` | 先按[升级指南](release.md#从-04x-升级)同步项目里的 Python 框架和 npm 包 |
| Windows 找不到 `cl.exe` 或 `rc.exe` | 在 Visual Studio Installer 补装 MSVC x64 和 Windows SDK，重新打开终端运行 `npm run serpens doctor` |
| Vue 构建提示 TypeScript 未导出 `./lib/tsc` | Vue 模板使用与 `vue-tsc` 兼容的 TypeScript 6。若已升级到 7，可运行 `npm install -D typescript@~6.0.3` 后重新构建 |
| CLI 提示缺少 `.venv` 或 `uv.lock` | 进入 `src-serpens/` 执行 `uv sync`，Vue 和 React 项目再回到根目录启动 |
| 点击按钮显示 `SERPENS_UNAVAILABLE` | `npm run dev` 只启动浏览器预览。用 `npm run serpens dev` 打开桌面窗口 |
| 显示 `PERMISSION_DENIED` | 对照第 4 步核对窗口、权限和作用域，确认保存了 TOML 并重启桌面应用 |
| 需要检查当前环境 | Vue 和 React 在根目录运行 `npm run serpens doctor`，HTML 在 `src-serpens/` 运行 `uv run --no-sync serpens doctor` |

如果脚手架在创建目录前因本机索引过旧而失败，可直接调用与 npm 脚手架同版的 Python 入口。选择尚不存在的目录，将 `react` 换成 `vue` 也可以。生成后继续第 2 步的 `npm install` 和 `uv sync`。

```bash
uv tool run --refresh-package serpens-desktop --from "serpens-desktop==0.5.0" serpens init text-counter --template react
```

已有项目若在同步时遇到同样的问题，进入 `src-serpens/` 执行 `uv sync --refresh-package serpens-desktop`，保留现有代码和配置。

接下来可以了解[项目目录和开发流程](development.md#推荐项目结构)、[窗口与托盘](windows-and-tray.md)、[IPC 与权限](ipc-security.md)和[插件安装](plugins.md#通过-cli-安装)。
