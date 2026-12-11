PCB self-evo v1.2：学生感知提案为主线

2026-11-13。实现位于 harness_self_evo；主线为 objective=teach、feedback_mode=student_aware，Teach-blind 与 Solve-blind 为对照。操作、交换 schema 和复用已有轨迹的方法见 [README](../harness_self_evo/README.md)。[v1.1](pcb-self-evo-v1_1.md) 与 [v1.2 设计草案](pcb-student-aware-proposer-v1_2-draft.md)保留，不原地改变旧运行。

**研究问题。** 在固定教师、工作流语法、公开任务/目录、工具、C_star、S0、训练配方、预算 B、学生部署与晋级规则下，学生开发失败提供的诊断信息，能否使提案比仅依据教师证据更有利于蒸馏？终点仍是子候选独立蒸馏后的完整开发/封存测试表现；一份有说服力的诊断不是教学效果证明。

**与 v1.1 的变化。**

| 项目 | v1.2 |
| --- | --- |
| 默认反馈 | Teach-aware 读取父候选已完成开发评测的公开诊断；缺失时等待，绝不静默降级 |
| 盲对照 | 使用同提案结构与预算，但 context 无学生案例、失败模式或监督构成 |
| 主动变化 | 24 个结构配置 + 三个有界角色 note；保留预排 scope 和每次单字段修改 |
| 提案合同 | 可引用证据、失败类别、教学假设、竞争解释、预测、回退风险、验证计划，或 abstain |
| 输入额度 | 两模式同为 98304 UTF-8 字节；摘录显式标省略并保留原 hash |
| 输出额度 | 每槽最多一次 proposer 模型调用、2048 completion token；变更单独计费 |
| 数据角色 | OSE 开发集明确用于优化反馈；仅公开输入/学生行为/公开观察。封存 120 题及隐藏参考不接入 |
| 身份和恢复 | 独立诊断包绑定 request、候选、checkpoint、seed、训练档位、Hs/评分/切分与公开任务 hash；源码与合同冻结 |

工作流仍四次教师调用、至多三次公共 verifier，F4/V4 固定终点；上下文隔离、完整代码接口、共同策展及学生从同一 S0 独立训练保持不变。开发失败只用于提出通用 harness 修改，不自动加入 fit，不把采集改为在线学生状态纠正。

**证据链。** 合作者复用评测期间的实际消息、输出、执行代码、公开工具反馈、用量和逐题结果；规范化 exporter 或聊天轨迹转换器均不调用模型/评测。缺失用量为 null，中间未知结果为 unknown。聊天转换器仅能从已有回执恢复首/末结构标签，scope 明确标 reported_structural_endpoint，不能伪装为重新验证。只有汇总成绩时，软件不会合成原始失败轨迹。

导入时检查完整开发覆盖、原始任务/家族 hash、每轮真实前缀、代码 hash、首末结果与回执一致、运行额度、公开字段、重复与源指纹。数值 feedback 维持严格独立接口，不接受夹带 test_results。checkpoint/hash 提供一致性，训练真实性和原评测记录由合作者负责审计。

**从证据形成方向。** 确定性规则先分组：反馈后代码未变、已观察修复退化、相对父候选丢题、截断、公开格式错误、一般未解题及基础设施问题。报告来源任务/家族数、配对测量定位及单题/跨题强度；没有将错误归因于教师数据。LLM 在有界视图中结合教师 fit 样本与监督构成，提出一种教学缺口解释及竞争解释，再只改当前允许字段。例如“反馈后未改变连接”可支持尝试 evidence_bound/修复角色规则；是否改善仍靠后续训练验证。

保留成功对照，优先覆盖不同失败类别；真正送给 proposer 的 case ID 和 context hash 被记录。无法支持当前 scope、无失败或只有执行故障时应 abstain。初版不开放额外模型、工具、训练策略或自适应 scope 选择；这些若开放，需在两组统一或另作干预。

这一方向借鉴学生错误画像及学生访问状态的纠正，但将它们用作 harness 变异信号是本项目的设计扩展，不能继承原论文的效果结论。[FPRT](https://arxiv.org/html/2611.09042v1)、[Harness-Zero](https://arxiv.org/html/2609.24974v1)

**三组对照。** Solve-blind 与 Teach-blind 共用盲提案机制，区分选择目标；Teach-aware 与 Teach-blind 共用学生选择、语法、scope、槽数及训练合同，区分直接诊断反馈。并非完整 2×2；若研究提案反馈与选择目标交互，再增加 aware+teacher selector，并报告额外学生评测成本。

开发集反馈反复暴露会增加适应性，45 题不作为独立效果证据。冻结最终候选后再由合作者单独执行封存测试；测试题、参考和成绩不导入搜索 DB，不根据其结果改提案。

**预算与晋级。** 继续默认 full。校准/screen 沿用六锚点两 seed、B/8→B/2→B、近分保留和随机淘汰审计；正式父代与冠军仅有完整测量资格。主 proposer 只读父代 full/首 seed 的诊断，其他档诊断可留作带档位的分析。首 seed 净增两题才确认，第二 seed 正增益且合计至少四题才晋级。诊断包优先复用原评测，不新增 SFT；额外导出/转换/输入 token 成本独立报告。

**实现与限制。** 已实现诊断包、身份/数据角色校验、纯离线转换器、失败画像、配对退化、受限学生证据视图、绑定证据的提案校验、默认 aware 调度及 blind 隔离。尚无本次新协议的真实学生蒸馏或收益结果。现有本地仅找到 PCB 学生汇总，未取得 OSE 原始 rollout；复用转换器的真实接入仍需合作者提供已存在的评测记录，不因此启动重训。

**Methods draft.** We separate feedback used to propose harness edits from fitness used to select candidates. In the primary Teach-aware arm, the proposer receives bounded public development rollouts from the independently distilled parent student, conservative failure profiles, teacher training-side evidence, and supervision composition. Each proposal links exposed evidence to a teaching hypothesis, alternative explanations, one typed edit, a predicted effect, and a regression check. The blind control uses the same grammar, scope schedule, model-call and input/output caps while withholding student evidence.

Diagnostic artifacts are bound to the training request, student checkpoint, seed, fidelity, deployment and data contracts, and public task fingerprints. Existing evaluations are reused rather than rerun. Student failures guide general harness changes but never enter the fit corpus automatically. All children are independently trained from a common initialization; full-budget, paired confirmation remains the promotion criterion. Sealed test material is excluded from proposal and selection services.
