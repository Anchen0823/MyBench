# MyBench v0.1 操作手册

## 1. 组织方式

主仓库只放题目、评分协议、评测工具、管理员审核后的结果。每个模型/配置/重复试验使用独立工作区和唯一 run ID，例如 deepseek-1214-agent-r1。GitHub 同一个账号通常只能 fork 同一上游网络一次：同账号多模型可以用不同分支和独立 clone，或在不同账号/组织中 fork。分支不会自动隔离可见性；严谨评测建议独立本地 clone，评测完成后再推送答卷。

固定题库为 questions/v0.1。未来新增题目应创建新版本，不能默默修改旧题或同榜混算。模型版本、推理强度、工具预算、硬件、harness 必须记录；不同 track 分榜。每题新会话，禁止读取历史答案或评分反馈。建议预先固定重复次数、时间预算和工具限制；所有尝试（包括失败）均保留，不能只公布最佳结果。

## 2. 环境

管理员：Python 3.10+、Git、Docker（C++ 和 Lean 评测），可信副本与私有 key 在模型工作区之外。C++ 镜像默认 gcc:14.2.0，需要预先 pull：

    docker pull gcc:14.2.0

Lean 需管理员提供可信本地 Docker 镜像，包含固定版本 Lean、Mathlib 和已构建缓存，项目目录为 /mathlib；镜像内 lake env lean 可用，工具链和项目对 UID 65534 可读。记录镜像 digest/ID，预先验证，不在评测过程中下载依赖。v0.1 不自带 Lean 镜像，未配置的 Lean 评测为 pending。两类评测镜像都应来自可信构建，不能由参赛模型提供。

管理员保存私有评测密钥 JSON，包含 suite、Q001（字符串）、Q002_seed（字符串）。不要把密钥提交到 Git、发给模型、放入模型工作区，或传给第三方评测容器。它由管理员在可信本地评分器中使用。

## 3. 计时

在管理员的可信 MyBench clone 中运行。这里使用 ../mybench-runs/deepseek-1214-r1 保存记录，../model-workspace 是参赛模型自己的 clone：

    python tools/bench.py init --run ../mybench-runs/deepseek-1214-r1 --model DeepSeek-V4.1-Flash-1214 --track agent --config "max; local tools; no web" --harness "CLI; specify version"

网页模型：发送题目之前 start，收到最终答卷后 finish。每题从新会话开始。记录的是管理员实际观察的墙钟耗时，不是模型推理 token 耗时：

    python tools/bench.py start --run ../mybench-runs/deepseek-1214-r1 --question Q001
    python tools/bench.py finish --run ../mybench-runs/deepseek-1214-r1 --question Q001

CLI 模型：将实际调用 agent 的命令替换 YOUR_AGENT_COMMAND。计时从子进程启动到结束，包含工具调用、编译及等待，不含后续独立评分：

    python tools/bench.py time --run ../mybench-runs/deepseek-1214-r1 --question Q002 --cwd ../model-workspace -- YOUR_AGENT_COMMAND

Q003 同理。管理员负责保持计时日志不被模型访问或修改；起止需要同一台机器、同一次系统启动。缺失时间保留为空，不从 Git 提交时间伪造耗时。计时不允许同题重置；重试创建新 run。

## 4. 自动评分

先让模型提交答案文件到自己的 Git commit。评测器只读取该 clone 的 HEAD 中指定文件，不读取工作区未提交修改，不执行模型的评测工具或工作流。以下命令在可信上游 clone 中执行：

    python tools/judge.py --run ../mybench-runs/deepseek-1214-r1 --checkout ../model-workspace --key ../mybench-private/v0.1.json --source-url https://github.com/OWNER/FORK --cpp-image gcc:14.2.0 --lean-image mybench-lean:fixed

未安装 Docker 或未提供 Lean 镜像时相应题目为 pending（如果没有提交答卷则为 0）。安装环境后可用 --replace 重新生成同一 run 的结果；这不是重新答题。C++ 每个隐藏测试在无网络、无特权、限内存/CPU/进程数的容器中执行，编译限 90 秒、每个测试限 8 秒（包括容器启动）；Lean 检查限 300 秒。Docker 是基本隔离措施，并非对抗恶意提交的安全沙箱。运行陌生提交请使用隔离虚拟机，不要把个人目录、凭据、Docker socket 或评测 key 挂入容器。

自动分数每题 0 或 10；缺失评分为 pending。Q001 仅验证整数，Q002 仅验证测试输出；两题的证明及复杂度由管理员另行人工核验。Q003 检查可信模块中的类型与传递公理依赖。代码编译失败不等同于环境缺失，后者单独记录 pending。

生成 results/RUN_ID.json。结果含模型配置、track、基准 revision、答卷 commit、各题分数、时间、镜像 ID 和检查证据。模型身份和计时来源由管理员保证，不能从文件本身防伪。请核查 fork 公开内容是否会泄题，提交结果时不要包含私钥或答案。

## 5. 排行榜

    python tools/leaderboard.py

只把管理员生成的 results/*.json 和 LEADERBOARD.md、leaderboard.json 提交上游 PR；不要合并参赛模型对题库或工具的修改。排行榜按 suite + track 分组，总分降序；同分且总耗时完整时按耗时升序，缺失耗时排在同分的已记录结果之后。pending 不排名。所有重复尝试保留，注明运行条件；耗时受机器、harness 和网络影响，不能当作严格的纯推理速度。

若 GitHub Actions 未启用或机器人无主分支写权限，使用上述本地生成命令提交 PR。不要为排行榜绕过主分支保护。
