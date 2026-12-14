# MyBench 本地 Web 管理面板

Python 3.10+，仅标准库，零 npm/pip 依赖。管理员在可信仓库执行：

    git pull origin main
    python tools/webpanel.py

Windows 也可直接双击仓库根目录的 Start-MyBench.cmd。浏览器自动打开 http://127.0.0.1:8765/ 。保留终端运行。已克隆旧版的管理员需先切到 main 并更新；全新安装见 [QUICKSTART.md](QUICKSTART.md)。

- 发起评测：选择图形 Agent、OpenCode 或预配置的 CLI。填写准确模型版本、推理配置和实际 harness。模型 ID 可通过“发现模型”查询已配置的 OpenCode。
- 图形 Agent：面板会展示单题目录和统一提示词。打开新的会话，点击开始计时后立即发送；答题结束后点击结束并收集。
- CLI：自动逐题调用独立进程，提供实时阶段与最近 40 KB 日志。停止按钮保留已生成答卷并暂停剩余题；可继续尚未开始的题，不重置已有尝试。
- 全部收集后独立评分并生成本地榜单；缺少私钥、Docker 或 Lean 时按原协议处理。可补齐后重评同一证据。
- 历史与榜单直接读取现有 runs/results，不创建虚假成绩。不同题库和 track 分组；未完整评分不排名。
- 每次只允许一个由面板管理的 runner。同一数据目录的多个面板由文件锁拦截；不要同时从外部命令行启动同一个数据目录的 runner。

## 配置

默认数据目录为管理员仓库父目录。可指定数据目录、端口、私钥位置及镜像：

    python tools/webpanel.py --home D:\MyBench --port 8765 --lean-image mybench-lean:fixed

默认私钥为数据目录 private/v0.1.json，需事先独立保存。C++ 镜像默认 gcc:14.2.0。环境检测只检查程序路径或配置存在，不保证 Docker 镜像、Lean 编译或 provider API 可用。实际安装、隔离配置见 [PROTOCOL.md](PROTOCOL.md)。网页不上传或读取私钥内容。

其他 CLI 使用可信本地 profile JSON，例如 D:\MyBench\profiles.json：

    {"my-agent":"agent-command.json"}

同目录的 agent-command.json 是 CLI 参数数组，如：

    ["your-agent-executable", "noninteractive-subcommand", "{prompt}"]

使用：

    python tools/webpanel.py --profiles D:\MyBench\profiles.json

浏览器仅选择已注册的配置名称，不接受任意 shell 命令或任意文件路径。模型凭据通过 CLI 自身的安全配置管理，不填写到面板。

## 安全、停止和恢复

面板仅绑定 127.0.0.1，检查 Host、同源 POST、每次启动随机 token，日志按文本渲染；不要代理到公网或交给参赛 Agent 操作。这不是多租户身份认证平台。工作区目录与提示词也不是 OS 沙箱，必须在 Agent 端限制目录及工具权限。CLI 超时只控制本地进程树；远程任务可能需要手动停止。GUI 模型停止必须由管理员确认。

关闭网页不会停止运行器；请保持面板终端开启。关闭面板终端时，若有活跃评测，可能留下脱离的 CLI 进程或使 GUI stdin 失效。重启检测到脱离记录将阻止发起新评测。先在系统进程管理器确认旧 runner 和 Agent 已停止，再使用：

    python tools/webpanel.py --clear-detached

已开始但未收集的题不得重置，需要人工审查。恢复或重评要求原 benchmark revision；更新仓库之前建议完成本次评测。面板不会自动推送主分支、公开答卷或上传日志。结果审核后按原协议提交 GitHub PR。

控制台文件：数据目录 dashboard/job.json 和 dashboard/logs/。原始计时及证据仍在 runs/，最终结果和榜单仍在管理员仓库。日志可能含敏感信息，不要随意发布。
