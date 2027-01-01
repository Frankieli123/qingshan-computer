# 晴山文件连接

通过 OpenAI 官方隧道，让已授权的 MCP 客户端在你选定的范围内访问 Mac 或 Windows。连接和确认均在本机进行。默认只读，停止共享或退出程序会撤销本次会话。

**[查看正式版和安装包](https://github.com/Frankieli123/qingshan-computer/releases/latest)** · [更新中心](https://frankieli123.github.io/qingshan-computer/) · [自动构建记录](https://github.com/Frankieli123/qingshan-computer/actions)

## 第一次使用

| 系统 | 安装方式 | 本机要求 |
|---|---|---|
| macOS 13 及以上 | 使用 Mac 的 .pkg 安装，在访达按 ⌘ ⇧ G 前往 ~/Applications/ | Apple 芯片或 Intel，Python 3.9+，已安装官方 tunnel-client |
| Windows 10 / 11 | 使用 Windows 的 Setup.exe，打开开始菜单中的「晴山文件连接」 | x64 或 ARM64，.NET Framework 4.7.2+，包内含官方隧道运行时 |

1. 先停止共享并退出旧版。Mac 从 4.4.1 起安装为 `~/Applications/晴山文件连接.app`。若该位置只有旧版「晴山文件连接 3.1」，可先在访达把它改名为「晴山文件连接」，再运行安装器覆盖升级。若两个都在，请打开不带版本号的新版。首次使用通用版需要在本机配置自己的隧道编号和受限运行密钥，Mac 和 Windows 使用不同隧道。[官方隧道说明](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
2. 先选一个测试文件夹，保留只读，执行本机自检。确认隧道只授权给可信工作区，再选择「连接 OpenAI」。保持窗口开启即可。
3. 在对应的 MCP 客户端刷新工具，使用 device_context 核对接入的设备、授权位置、版本和当前允许的操作。
4. Mac 的辅助功能和屏幕录制权限仅用于相应的窗口操作。备用服务只在 Mac 主动选用时连接，须自行部署兼容的只读网关。仓库没有默认服务器和个人连接参数。

安装包未使用发布者证书签名，Mac 应用使用临时签名，未经 Apple 公证。请保持系统安全检查开启。遇到来源警告时先核对来源和校验值。

## 以后如何升级

打开客户端的「软件更新」，可勾选启动时自动检查。客户端仅请求此仓库的 GitHub Releases 正式版信息，不发送隧道编号、密钥、共享目录或文件。发现新版后点击「下载并校验」。先停止共享，再确认「退出并安装」。应用会再次检查包的大小和 SHA-256，交给系统安装器完成升级。官网页面供首次下载和查看发布记录使用。

- 仅接受版本高于本机且文件名、下载位置和摘要匹配的正式包，跳过草稿和预发布版。
- 版本检查和安装仅由本机界面发起，MCP 不提供远程升级接口。更新依赖 GitHub 仓库和 HTTPS 的可信性，摘要不能代替独立的发布者签名。
- 旧版没有更新模块，需要手动安装一次。若网络不可用，可从发布记录获取两个平台的安装包和 SHA256SUMS.txt。

## 能力与边界

- Mac 有 24 个工具，Windows 有 22 个同名工具。Mac 另外支持对受支持的应用请求退出或强制退出。
- 文件工具支持检索、读写、Office 文字预览、批量移动、恢复、空间分析和跨盘目录续传。续传按文件核验，原件保留，单次目录最多 2000 项。
- 应用和单窗口操作须经过本机确认。Windows 仅支持部分系统记事本和计算器控件，Mac 以实际可识别的控件为准。网页打开或安装引导只算交接，必须另行核验。
- 静态项目支持基础检查、文本断言和 ZIP 构建。任务可按 after_job 和 flow_id 关联。只保留本次连接最近 32 个任务摘要，不执行任意远程命令。

完全读写可能立即覆盖普通文件或把文件移入恢复区。永久删除、应用卸载和窗口截图另需本机确认。请勿把密钥、授权截图、个人配置或真实工作文件提交到仓库、Issue 或聊天中。

## 构建和检查

- [macOS](macos) 使用 SwiftUI 和 Python。本机安装 Xcode 后运行 bash macos/build.sh，输出位于 macos/dist。构建包含双架构校验、更新策略测试和安装包解包比对。
- [Windows](windows) 使用 C# 和 NSIS。在 Linux 上安装 [构建所需依赖](windows/README.md) 后运行 bash windows/build.sh。以 python3 windows/verify.py 核对安装包、运行时和说明文件。
- [跨平台测试](tests) 在 Linux 运行 bash tests/verify.sh。所需系统依赖和 Python 测试依赖见 [构建流程](.github/workflows/build.yml)。样本使用临时目录和模拟授权，不能代替真实设备验收。
- 后续版本由维护者统一更新版本号后推送相应的版本标签。构建流程准备草稿，通过核对后发布正式版。普通源码提交不会推送更新。

## 许可

本仓库公开展示源代码，暂未授予开源许可，保留所有权利。第三方组件遵循各自许可证。Windows 构建下载并校验 [OpenAI 官方运行时](https://github.com/openai/tunnel-client/releases/tag/v0.0.23)，安装包保留相应许可文件。
