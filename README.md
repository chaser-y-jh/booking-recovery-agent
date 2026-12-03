# Booking Recovery Agent · 预订超时恢复实验

6 个人要用会议室。日历已经写入 A 室的预订，但回执丢了。此时直接换订 B 室，可能让一个团队占用两间房。这个项目用 LangGraph 编排查询、选房、写入和回查，用 SQLite 模拟可独立核验的日历服务。你可以制造一次超时，观察程序依据哪条记录决定重试、确认或转人工。

## 三分钟演示

需要 Python 3.11 或更高版本。在已激活的虚拟环境中，从仓库根目录执行：

```bash
python -m pip install .
python -m booking_agent book --request-id demo-01 --seats 6 --scenario timeout_after_commit
python -m booking_agent book --request-id demo-01 --seats 6
```

第一次在新的日历数据库上运行时，最后两条事件应当是 `reserve A (attempt 1): uncertain` 和 `lookup: confirmed A`。第二次使用相同的请求编号，只需 `lookup: confirmed A` 即可结束。两次命令共享工作目录中的 `booking.sqlite3`，可用 `--db` 指定其他实验库。复现实验的首轮故障时，请使用新的数据库路径。

## 运行机制

1. 用业务请求编号查历史预订。人数或时段与旧记录冲突时，返回 `conflict`。
2. 按时段和人数筛选房间。默认从可用列表取第一间，可选的本地模型根据自然语言偏好在候选中选择。程序校验选房结果后才调用写入工具。
3. 若房间已被他人抢订，就从剩余候选继续选择。若写入结果未知，先查账。只有权威查询确认记录缺失，才允许沿用同一请求编号和房间重试，每次运行最多尝试写入三次。
4. 回查确认了同一请求、时段与人数，返回 `confirmed` 和实际房间。查询服务不可用时返回 `needs_review`。恢复后可以用原请求编号重新运行。

本地日历有 A 室（6 座）和 B 室（8 座）。时段是离散标识，相同标识代表同一时间块。每笔成功预订都受请求编号唯一约束和「房间、时段」联合唯一约束保护。这里假设回查读取同一个强一致数据库。接入最终一致的外部日历时，要另外处理写入已生效但短时间内读不到的问题。

## 如何验证结果

```bash
python -m unittest discover -s tests -v
python -m booking_agent eval
```

评测覆盖正常预订、写入前超时、写入后丢回执、回查失败、房间被抢、容量不足、请求编号误用以及两个请求抢同一时段。每个案例分别检查首次返回值、独立 SQL 查询读到的账本、重新打开日历后的运行结果和重放前后的账本。JSON 报告保留每一步动作，任一案例失败时命令返回非零退出码。这些指标衡量模拟场景下的工作流行为。

工作流在 [`workflow.py`](booking_agent/workflow.py)，持久化工具在 [`calendar.py`](booking_agent/calendar.py)，评测标准在 [`evals.py`](booking_agent/evals.py)。

## 可选的模型选房

默认演示和回归测试可以离线运行，无需模型密钥。若本机已有 Ollama 服务和支持结构化输出的模型，可用 `ollama list` 查看模型名，再运行：

```bash
python -m booking_agent book --db model-demo.sqlite3 --request-id pref-01 --seats 6 --model YOUR_MODEL --preference "希望多两个空座"
```

模型接收人数、偏好和候选列表。它可以选房，写入、重试和确认条件由工作流控制。自动测试会检查请求格式、无效响应和越界选择；真实模型对偏好的理解需要单独评测。[Ollama 结构化输出](https://docs.ollama.com/capabilities/structured-outputs)

## 两周动手计划

- **第 1–2 天 · 看懂一次失败。** 各跑一次 `timeout_before_commit` 和 `timeout_after_commit`，用不同的数据库路径。先预测写入次数，再用 trace 逐步核对。验收时用一分钟解释“超时”究竟告诉了你什么。
- **第 3–5 天 · 亲手扩充评测。** 在 `CASES` 加入一个 7 人请求，只能预订 B 室。先写下期望账本，再跑评测，用自己的第一个提交解释这个案例能发现哪类回归。
- **第 6–9 天 · 衡量模型决策。** 连接一个本地模型，编写 10 条带预期房间的偏好，对固定策略和模型使用相同输入。每次使用全新日历，记录选择正确数、耗时和一条失败轨迹。
- **第 10–14 天 · 演示与开源。** 录一段两分钟演示，展示错误、回查、账本和重放。阅读 LangGraph 已合并的 [PR #9991](https://github.com/langchain-ai/langgraph/pull/9991)，了解运行编号与消息编号的区别。如果练习时发现可复现的上游问题，先查重，再整理最小示例和回归测试，按[上游贡献指南](https://docs.langchain.com/oss/python/contributing/overview)提交。

选题对照了百度 AI Agent 开发实习岗位提到的 Python、工具调用、trace 排错与评测。第一版适合展示工作流和工具可靠性，模型偏好对比是下一阶段的练习。[岗位能力样本](https://talent.baidu.com/jobs/detail/INTERN/162291c8-43e8-4cc0-9c96-3fb0a7ebb720) · [LangGraph](https://github.com/langchain-ai/langgraph)
