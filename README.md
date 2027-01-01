# 晴山客户端 5.1.0 · 独立预览

基于晴山文件连接 4.5.0 的独立测试版。Mac 和 Windows 每台设备运行一份客户端。使用者在本机选择本次会话能访问的内容。此分支仅用于测试，不更新正式版。安装包尚未完成 Apple 公证或 Windows 发布者签名。

## 5.1 新增的本机工具

连接时请选带「账号」或「工作区」的类型。5.0 原有三个选项保持单目标只读。选择多个账号后，用 center-list 获取本次的 resource_id；工作区用 list_profiles 取得 target_id。调用使用本机当前配置。程序不读取既有 ChatGPT 插件的令牌，也不连接自建中转。

| 类型 | 工具 | 准备工作 |
| --- | --- | --- |
| 阿里云 Core 与 ECS | 15 项官方 Core 转发 + 1 项本机 ECS 快捷查询 | 官方 aliyun CLI 3.5.0 以上。填入已登录的本机配置名、地域、自己选定的 ECS 和仅监听 127.0.0.1 的官方代理地址。浏览器授权的 Core 身份和 CLI 身份需分别确认。|
| 腾讯云账号 | 39 项，含 16 项变更 | 使用支持所选产品的 tccli，可用 `tccli auth login --profile work` 登录后填写 work。账号模式会访问所选配置可用的多个地域。 |
| SSH 工作区 | 5 项，含固定检查、文本读写与版本核对 | 本机已验证的 SSH 别名，目标 Linux 主机已安装 /usr/bin/python3，非 root 用户独占的 0700 目录，如 /srv/qingshan。文本上限 128 KiB。|

在本机运行官方代理时，将 work 换为自己的本机配置名，将引号中的整段路径换为阿里云控制台中自己账号的 Core 服务路径。确认浏览器授权时请核对身份。不要将代理绑定到公网或局域网，其他本机程序也可能访问该端口。

```
aliyun utils mcp-proxy --host 127.0.0.1 --port 8088 --profile work --allowed-servers "/accounts/ACCOUNT/id/SERVICE/mcp"
```

将官方 Core 地址的主机部分替换为本机代理。仅接受 http://127.0.0.1:端口/accounts/数字账号/id/服务ID/mcp 格式。产品级端点不能代替 Core。每次调用核对上游目录。只在云端执行受保护的 Core 操作，不接受本机任意命令。匹配的 OSS 签名链接仅在本机弹窗显示。需自行完成传输。单次上传签名若附带可用的文件引用，聊天仅得到临时 upload_ref。本人确认上传后可在同一会话、同一资源上将它作为 RunIaC 的 presignToken 参数提交一次计划。不要提供真实令牌。也可使用内联计划及已有任务。腾讯云变更以本机确认为准，回执在本次授权内有效，成功提交不代表任务完成。Makers 等服务需要 tccli 提供相应产品及版本。CLI 安装与浏览器授权仍由用户在本机完成。

[阿里云代理说明](https://help.aliyun.com/zh/openapi/use-aliyun-mcp-proxy-agent-openapi-mcp-server) · [腾讯云 CLI 登录](https://cloud.tencent.com/document/product/440/111345)

## 第一次试用

1. 打开「晴山客户端预览版」。使用有权接入 ChatGPT 工作区的独立测试隧道。同一个隧道 ID 不要同时运行两个客户端。程序不会从正式版导入隧道设置。只有在客户端本机填写 OpenAI 运行凭据，切勿发到聊天或保存到资源列表。
2. 选「云与 SSH」，只添加自己已配置好的本机配置名或 SSH 别名。用「本机自检」检查会话与工具目录。自检不访问云账号或目标主机，无法证明云登录、网络和 SSH 已就绪。
3. 在本机确认连接。在 ChatGPT 网页版为测试隧道添加自定义 MCP 连接，或在对应的现有连接中刷新工具。实际可用入口取决于工作区功能和访问权限。无需为每项资源分别安装插件。
4. 先对 ChatGPT 说「用晴山的 center-list 列出本次授权的资源，再查其中一台的状态」。只会列出主动添加的目标。连接中断后先重新列出，不能沿用以前的资源编号。
5. 使用完毕后在本机停止连接。切换回「文件与桌面」需要另选范围、重新连接并在 ChatGPT 刷新工具。请勿授权包含凭据、私钥或工具配置的目录。

## 两种会话

- 云与 SSH 共用一条官方隧道，不经过自建中转。最多 32 项，最长 24 小时，不自动延长。服务器端拒绝所有文件或桌面工具及旧版别名。正式版的云连接和 SSH 配置不会自动同步。Mac 可选记住清单，Windows 关掉程序后清单清空。
- 文件与桌面保留原来的文件校验、权限和本机确认。Mac 的原有备用线路只适用于受限文件模式。预览版仍只支持部分应用和控件，不能任意操控整个桌面。

## 本机依赖

Mac 支持 macOS 13 以上、Apple 芯片或 Intel，需 Python 3.9 以上及官方 tunnel-client，使用 /opt/homebrew/bin 或 /usr/local/bin。Windows 10/11 需要 .NET Framework 4.7.2 或更新版本，安装包已包含两个架构的隧道运行时。

| 类型 | 在本机准备 | 仅选单目标时的工具 |
| --- | --- | --- |
| 阿里云 | 已完成登录的 aliyun 配置名、地域、ECS 实例 ID | center-aliyun 只返回名称、状态与地域 |
| 腾讯云 | 已完成登录的 tccli 配置名、地域、CVM 实例 ID | center-tencent 只返回名称、状态与地域 |
| SSH | 已设好并确认主机指纹的 OpenSSH 别名，需支持免交互登录 | center-ssh 执行固定 uptime，仅返回运行时长 |

只查询时建议用只读账号。不要将不同账号复用同一配置名。配置名、SSH 别名与凭据绑定由本机管理。改动配置或切换账号前先停止会话，重新确认目标。本版不提供云账号登录向导，不保证授权持续有效，不支持自定义远程命令。SSH 通过系统客户端读取本机受信任的配置，不自动接受主机指纹。加载密钥需要交互的主机可能无法连接。

Mac 在 /opt/homebrew/bin、/usr/local/bin 或 /usr/bin 查找云 CLI；SSH 使用 /usr/bin/ssh。Windows 只识别 Program Files 或 Program Files (x86) 下 QingshanCLI、aliyun、tccli 或对应厂商 CLI 目录中的 aliyun.exe 或 tccli.exe，并使用系统 OpenSSH。不会使用随意指定的路径或批处理脚本。云 CLI 和 SSH 只在实际查询时启动，缺少某一种不影响其他模块。

## 构建和验证

- macOS 在有 Xcode 命令行工具的 Mac 上运行 `bash macos/build.sh`。
- Windows 交叉构建见 windows/README.md。在配置了 Mono、NSIS 和 Office 测试依赖的 Linux 上运行 `bash tests/verify.sh`。
- 账号模块在 core 目录，新增测试为 core/test_*.py 和 tests/test_full_session.py。基础资源会话离线测试使用 `python3 -IB tests/test_resource_session.py`，云和 SSH 回包为本地样本。实际接入还需分别验证工作区、隧道、CLI 授权和目标主机是否可达。
- [官方隧道说明](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [官方客户端](https://github.com/openai/tunnel-client)
