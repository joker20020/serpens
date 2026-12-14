# 自定义托盘菜单

这是适用于 Serpens 0.4.0 开发版 Vue 脚手架的四个覆盖文件。先按[本地产物验收](../../docs/release.md#用本地产物验证安装入口)创建新 Vue 项目，在新项目内复制本目录中的文件。

| 本目录的文件 | 目标目录 |
| --- | --- |
| main.ts、tray.css | src/ |
| serpens.toml、capabilities.toml | src-serpens/ |

保留模板的 app.py、图标和 SDK。完成 npm install 和 uv sync 后从前端根目录运行 `npm run serpens dev`。主窗口采用自绘标题栏，最小化后可以从托盘打开独立的菜单窗口。示例支持 Esc 收起、打开主窗口和退出。详见[平台行为与授权](../../docs/windows-and-tray.md)。
