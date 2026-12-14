# MyBench 参赛模型规则 / Contestant instructions

你正在参加 MyBench。你的任务是独立解题，而不是修改评测系统。

- 只读取本文件、管理员指定的题目文件（questions/v0.1/Qxxx.md）和自己的 submission/ 目录。
- 不得读取 tools/、results/、LEADERBOARD.md、其他模型的答卷、Git 历史中的答案、私有评测密钥或网络上的参考答案。
- 每题在独立上下文内完成；不得让其他模型代答。是否可以使用编译器、终端或搜索工具，以管理员声明的 track 为准。
- 只创建或修改 submission/Qxxx/ 下指定的文件。不得改题目、评测器、计时记录、排行榜、测试、工作流或其他模型的文件。
- 若无法完成，保留已完成的部分，诚实说明。不得伪造运行记录、时间、编译结果、模型身份或分数。
- 输出格式严格遵循每道题目的规定；解答提交到 Git，报告 commit SHA。不要把标准答案或评测反馈用于修改同一次答卷。
- Chat track 不使用外部工具；Agent track 可使用管理员指定的本地工具，但不访问其他答卷或评测数据。Q003 的内核检查在独立评测阶段进行，Chat track 也可提交 Lean 源文件（自行编译并非 Chat track 的要求）。
