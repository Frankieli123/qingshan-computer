# 晴山文件连接 4.5.3 Windows 版

安装和使用见 Guide.txt。此目录为维护源码，包含 C# 6 客户端、文件与应用服务、NSIS 安装脚本、图标、测试和打包脚本。运行密钥与个人目录不打包。

## 构建

Linux 上准备 Mono 6.12 与 .NET Framework 4.7.2 引用程序集、System.Web.Extensions、System.Xml.Linq、System.IO.Compression、System.Windows.Forms、System.Drawing、System.Security、libgdiplus、中文字体、Xvfb、ImageMagick 6、NSIS 3.11 Unicode、curl、Python 3.10 或更新版本。运行 `bash build.sh`。可用 `bash build.sh --test-only` 只做测试和程序编译。无显示器时用 xvfb-run 测试窗口。文件操作只用临时样本。

payload.py 从官方 v0.0.23 发行版下载两份 runtime ZIP，校验 SHA-256 后仅提取客户端、许可、通知及依赖许可清单。可预先放在 cache 文件夹，或用 QS_CACHE 指定缓存位置。主程序使用 AnyCPU，按 Windows 原生处理器选择发行版，并在每次启动前核对二进制散列。生产包只含安装脚本指定的文件，测试代码不会进入产品。

## 边界和测试

前台 UI 独占本次授权。关闭时释放仅管理当前隧道及子进程的作业对象。仅同一用户、同一作业对象下的特定 stdio 子进程可通过随机命名管道交换 MCP 消息。无远程命令执行接口。原厂卸载程序不接受聊天传入的路径或参数。官方客户端的健康服务只监听本机，只有首次成功轮询后才开放文件操作。已观察到的断线会阻止后续确认。程序不会主动清理应用工作区。

测试涵盖独立的临时文件、模拟注册信息和批准、MCP 协议分帧、版本冲突、取消/超时/断开、UI 默认按键和运行时校验。Mono 环境不能替代 Windows 设备验收。发布前另在真实 Windows 上确认安装与卸载、NTFS 句柄和重解析点、DPAPI、运行密钥、命名管道、作业对象、双架构、系统权限与签名校验。先选择临时测试目录，验证普通读写、普通删除、恢复、取消及确认永久删除，再逐步扩大范围。请勿拿真实笔记作测试。


4.5.1 新增备用版本清单、备用下载与分阶段错误提示，沿用原安装路径和设置。支持目录续传、批量整理、跨应用步骤关联、静态项目测试和可重复构建。WindowTools.cs 使用系统窗口句柄、单窗口捕获与可选的 UI Automation，只向明确支持的计算器按钮或记事本正文提交操作。原生窗口操作仍需 Windows 真机测试。支持 Office 文字预览、最近任务摘要、可选的会话与请求标识、复制进度及本机控制。本机手动暂停优先。运行独立跨平台 Office 兼容性测试的说明见维护包中的 tests 目录。

4.5.3 与 Mac 共用扩展项目验收用例。完全读写支持直接保存 UTF-8 源码和扩展清单。项目构建识别 Manifest V2 和 V3，检查本地资源后生成 ZIP，不执行源码。原生 Windows 测试和 Mono 测试都运行 tests/test_projects.py，检查清单、版本、恢复和压缩包内容。
