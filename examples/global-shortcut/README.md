# 示例 · 用全局快捷键恢复托盘中的窗口

适用于 Windows 11 x64 的 0.4.0 开发版。先按照[全局快捷键指南](../../docs/global-shortcut.md)构建本地包，在新的 Vue 项目安装 Python 和 npm 插件。保留模板的 app.py、图标与 SDK。

1. 将本目录的 `main.ts`、`shortcuts.ts` 放入新项目的 `src/`，将 `capabilities.toml`、`verify_shortcuts.py` 放入 `src-serpens/`。已有项目请合并授权，保留自身业务设置。
2. 在现有 `src-serpens/serpens.toml` 的 `[app]` 表中加上 `minimize_to_tray = true`，并将原有 `verify` 改为 `"verify_shortcuts:verify"`。在文件末尾添加下表。

```toml
[plugins.shortcuts.options.bindings]
restore = "Ctrl+Alt+Shift+F8"
```

3. 在前端目录运行 `npm run serpens -- dev --mode brownfield`。确认界面显示已绑定的组合键。点击“最小化到托盘”，切换到其他应用，按组合键，确认原窗口恢复。点击“注销快捷键”，再次最小化并尝试相同按键，窗口应保持隐藏。使用托盘菜单恢复，再点击“注册快捷键”。
4. 退出应用，用 `npm run serpens -- dev --mode isolation` 重复验证。一次只启动一个示例实例。若界面显示 `UNAVAILABLE`，关闭占用该键的测试实例，或在配置与提示文字中换用另一组合键。

也可运行 `npm run serpens -- dev --mode isolation --verify`。自检会在模板渲染与权限检查后，查询主窗口是否成功注册 `restore`，报告应包含 `"shortcut": "registered"`。此项检查不会发送按键。

示例前端只用动作 ID 注册。恢复窗口与请求焦点由应用回调分别调用已授权的窗口接口。若没有对应授权，快捷键插件不能代替应用恢复窗口。
