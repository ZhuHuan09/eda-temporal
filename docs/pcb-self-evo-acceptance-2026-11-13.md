PCB self-evo v1.2 验收记录

2026-11-13。交付学生感知修改器，默认 Teach-aware；保留 Teach-blind、Solve-blind。方案见 [v1.2](pcb-self-evo-v1_2.md)，交换 schema/命令见 [README](../harness_self_evo/README.md)。没有启动正式搜索、学生训练、GPU 作业或付费 LLM 调用。

**实现范围。**

- 独立诊断包，绑定 request/候选/checkpoint/seed/档位/预算/部署/切分和开发公开输入 hash。
- 从已有规范化 episode 或逐题 text role/content 聊天记录离线转换；保留实际前缀和代码，缺失用量为 null，中间未知结果为 unknown，首末来自回执时标明其 scope。
- 开发集可用于提案，封存测试及隐藏参考不能接入；ID、题面、家族、来源角色、公开字段和端点一致性均校验。学生案例不自动进入 SFT。
- 确定性失败画像、可比父代测量的配对退化、有界学生/教师证据和成功对照，记录实际证据暴露。
- 单字段提案必须包含证据、失败类别、假设、竞争解释、预测、回退风险及验证计划；禁止未展示引用和越界合同字段，允许 abstain。
- Teach-aware 缺少父代 full/首 seed 诊断时等待回传；盲模式输入不含学生案例、画像或监督构成。训练/选择/晋级规则未因诊断改变。
- 冻结源码与合同，保留旧 v1.1 运行副本。新包版本明确为 1.2，不原地升级旧 DB。

**验证。** 工作区运行 `python -m pytest -q tests --basetemp=reports/self-evo-v12-release-pytest-e --tb=short`，202 项通过：self-evo/诊断 134 项，保留 CPU 核心 68 项。

覆盖：默认 aware 等待且不重训、完整 aware 三轮九槽、full/screen 原调度、短训诊断不代替 full、盲模式即使存有诊断也不读取、身份/档位/回执/公开任务错配、测试/私有字段拒绝、冲突与漂移、逐题端点、未知 token 不伪造、JSONL/聊天转换零网络调用、有证据的假设及无证据拒绝、UTF-8 字节预算与显式摘录、未展示 ID 拒绝、mock 的单次 live-proposer CLI 接线，以及自定义运行目录内源码快照的 Git 审计。

所有模型结果均为 synthetic 夹具；mock live-proposer 不是实际 API 测试。CLI demo 显式 api_calls=0/training_runs=0，演示轨迹→诊断→证据提案与晋级。上一版 2026-11-12 的四调用 P37 烟测保留原快照，不当成本版学生感知提案的真实实验。

**现有数据边界。** 本地发现 PCB Base/V1/V2 的开发汇总，未找到可复用的 OSE 原始学生 rollout；找到的旧 evaluate_student.py 属于模拟电路分支，不误当 PCB 轨迹适配器。聊天转换器与规范化 exporter 已通过离线夹具，但尚未在合作者的真实 PCB 日志上验证。合作者应导出现有运行记录；只有汇总时不补造失败过程，也不自动重评。

**Git。** 仅按白名单交付 .py、人工 Markdown、TOML 和测试；diagnostics、JSON/JSONL、SQLite、日志、运行目录、模型及 source/harness_self_evo 快照继续忽略。审计额外检查自定义目录中的 frozen-contract/state.sqlite 标记，防止源码运行副本误发布。历史已跟踪产物保留，不批量删除，不 stage/commit/push。实际目标仓库复测、文件计数及源码一致性结果保存在本地最终交付报告。
