# MyBench

个人模型能力基准 · v0.1

为不同 LLM 和 coding agent 提供固定题库、独立评测、逐题计时与可复现排行榜。

- [题库](questions/v0.1/) · [排行榜](LEADERBOARD.md) · [操作手册](docs/PROTOCOL.md) · [模型答题规范](AGENTS.md)
- 当前版本：v0.1，3 道题，每题 10 分，总分 30。
- Chat 与 Agent 分榜；记录模型版本、推理配置、工具环境、答题耗时及提交 SHA。
- 自动成绩只来自管理员运行的评测器，证明质量与复杂度的人工核验单独记录。

## 本地 Web 管理面板（推荐）

管理员执行 `python tools/webpanel.py`，浏览器打开 `http://127.0.0.1:8765/`。配置模型、启动评测、查看实时逐题进度和日志、恢复与重评、查看历史成绩及排行榜。零额外依赖。详见 [Web 面板手册](docs/WEB.md)。

## 智能命令行运行器

管理员执行 `python tools/runner.py`，或通过 `--mode opencode` / `--mode custom` 全自动调度 CLI Agent。逐题独立工作区、自动计时、快照、独立评分和排行榜。见 [智能运行器快速开始](docs/QUICKSTART.md)。

## 快速开始（手动模式）

管理员用独立目录保存本仓库的可信副本和私有评测密钥。为每个模型建立一个 fork，或同一账号下建立独立分支/clone（GitHub 同一个账号通常只能在同一 fork network 中有一个 fork）。

1. 参赛模型只阅读 AGENTS.md 与 questions/v0.1，提交 submission/ 下的答卷。
2. 管理员使用 tools/bench.py 从外部记录每题开始和结束时间；支持包装 CLI agent 自动计时，也支持网页模型人工起止。
3. 模型提交 Git commit 后，管理员从可信副本运行 tools/judge.py，用私有密钥、隔离 Docker 沙箱和固定提交进行评分。
4. 只将管理员生成的 results/*.json 提交上游 PR；运行 tools/leaderboard.py 更新榜单。不合并模型答卷、模型修改的评测器或工作流。

完整命令见 [操作手册](docs/PROTOCOL.md)。

**注意：** 公开题库不是防作弊系统。模型不应读取评测器、标准答案、历史成绩或其他模型答卷；公开 fork 可能造成泄题。严谨比较需在独立的新会话及隔离工作区进行。本版本包含公开讨论过的题目，适合个人回归测试，不应作为盲测或通用能力结论。
