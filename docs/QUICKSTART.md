# MyBench 智能运行器（推荐）

管理员只需启动 runner，一次配置模型即可。题库仍为 v0.1，原有评分规则不变。

## 首次配置

在管理员终端：

    git clone https://github.com/Anchen0823/MyBench.git D:\MyBench\admin
    cd D:\MyBench\admin

Python 3.10+、Git 必需。将私有评分 key 保存为 D:\MyBench\private\v0.1.json。不要放进参赛工作区。Docker C++ 和 Lean 环境要求见 [PROTOCOL.md](PROTOCOL.md)。没有 key 也可以先答题，之后评分。

## A. CLI：完全自动调度

配置 OpenCode 的供应商账号与模型后，先运行 opencode models 确认实际 ID；必要时包含 #variant。不要猜测 ID。

    python tools/runner.py --mode opencode --model DeepSeek-1214 --opencode-model "YOUR_PROVIDER/YOUR_MODEL" --config "max; local tools; no web" --harness "OpenCode actual version"

每题一个新进程、新 Git 工作区，只提供一道题和统一规则，不使用 continue/session。默认每题 1800 秒，可用 --timeout 600 或 --timeout 0 调整。到时终止可控制的本地进程树并保存已生成的文件。实际模型版本和推理配置由管理员确认。

其他 CLI：创建 JSON 参数数组文件，根据本地 CLI 帮助配置；不要把 API key 写进参数文件。

    ["your-agent-executable", "noninteractive-subcommand", "{prompt}"]

    python tools/runner.py --mode custom --model "Actual model version" --command-file D:\MyBench\agent-command.json --config "max; local tools; no web" --harness "Actual harness version"

支持 {prompt}、{prompt_file}、{workspace}、{qid}。不通过 shell 拼接命令。先配置 Agent 能在题目工作区无交互写文件，并限制其他访问权限。Windows 若 npm .cmd shim 无法启动，请使用可执行文件或可信启动脚本。

## B. 图形界面：无须配置 CLI

    python tools/runner.py

填写模型版本、推理配置、软件版本。每道题只需：

1. 在图形 Agent 打开 runner 显示的题目目录，开启新会话。
2. 在管理员终端按 Enter 启动计时，立即发送 runner 显示的统一短提示。
3. 模型结束并保存文件后，在管理员终端按 Enter。

自动快照、进入下一题、评分、生成榜单。GUI 计时需要操作者确认，无法自动识别任意 Agent GUI 的结束状态，也不强制 CLI 的时间限制。

## 结果、恢复与发布

默认数据目录为管理员仓库的父目录，也可 --home 指定（必须在仓库外）。自动生成 Run ID，可通过 --run-id 自定义。

- workspaces/RUN_ID/Qxxx：独立题目工作区
- runs/RUN_ID/manifest.json、timings.json、runner.json：配置和计时
- runs/RUN_ID/Qxxx.log：CLI 日志（本地保留，可能含敏感信息）
- runs/RUN_ID/evidence：独立管理员 Git 仓库，只快照要求的答卷文件
- admin/results/RUN_ID.json、admin/LEADERBOARD.md、leaderboard.json：独立评测结果及榜单

中断后，已经成功快照的题不会重新执行：

    python tools/runner.py --resume RUN_ID

补齐 key 或 Lean 镜像后，直接重评原答卷：

    python tools/runner.py --grade-only RUN_ID --lean-image mybench-lean:fixed

必须使用原管理员 benchmark revision。如果 CLI 异常退出，检查日志后才重评；已开始未快照的题拒绝自动重置。重试使用新 Run ID。Lean 未配置仍为 pending。

自动榜单首先留在本地。检查结果和模型身份后按 [PROTOCOL.md](PROTOCOL.md) 提交管理员结果 PR；不自动公开答卷或推送主分支。证据仓库可在所有模型结束后上传到各自私有仓库。

**隔离边界：** 单题目录不含标准答案、工具和其他题，但不是操作系统沙箱。必须在 Agent 端限制工作区外访问、联网检索和其他模型工具；推理所需 API 连接仍应正常。远程/独立后台进程可能需要手动终止。自动评分不代替数学证明审查。
