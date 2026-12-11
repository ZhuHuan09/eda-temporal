PCB self-evo v1.3：训练侧学生失败状态与教师纠正采集

2026-11-13。用户负责 harness；合作者负责学生推理、真实 tokenizer/mask、SFT 和固定部署评测。操作及完整 schema 见 [README](../harness_self_evo/README.md)，默认值见 [TOML](../configs/pcb-self-evo-v1_3.toml)。旧 [v1.2](pcb-self-evo-v1_2.md) 保留，运行按各自源码/合同恢复。

**研究问题。** 在相同学生失败状态、教师调用预算、学生初始化与部署条件下，什么教师 harness 能生成更有助于蒸馏的纠正示范？主要终点仍为独立蒸馏后的学生开发结果与冻结后独立测试。纠正通过率、最小代码改动和提案解释均不能替代最终学习收益。

**两层干预。** 外层沿用 Teach-aware：父候选学生的公开开发失败→规则画像→教学缺口假设及竞争解释→预定单字段修改→完整学生测量与两 seed 确认。内层新增固定训练状态库：诊断学生在 fit 任务的真实失败前缀→候选教师 harness 私有工作流→真实执行最终纠正→学生原生接口最后动作样本。开发诊断不进入训练库。

**方法依据与改译。** GEPA 的轨迹/文字反馈和局部反思、Self-Harness 的 verifier-grounded 失败机制及最小修改支持外层；Harness-S 的互补 sibling 池支持保留不同教学策略。Harness-Zero 将私有 harness 指导转为学生接口可执行纠正，FPRT 按错误模式构造纠正并关注学生可达性，支持采集层设计。[GEPA](https://arxiv.org/html/2507.19457)、[Self-Harness](https://arxiv.org/html/2606.09498v3)、[Harness-S](https://arxiv.org/html/2611.04277v1)、[Harness-Zero](https://arxiv.org/html/2609.24974v1)、[FPRT](https://arxiv.org/html/2611.09042v1)

本版采用失败之后的续修，方便复用历史；Harness-Zero 原机制是在响应执行前拦截替换。本版没有实现其在线审查，也没有实现 FPRT 的局部分歧 likelihood 筛选。Harness-S 的当前策略 RL 不等同于本项目的固定黑盒教师 SFT，论文效果不自动迁移至 PCB。

**状态与可比性。** 状态库只读取显式 fit 来源及全部公开任务清单，绑定模型/revision、冻结诊断 checkpoint、runtime、tokenizer/模板、切分、seed、额度、原文件 SHA 与选择规则。优先复用合作者已有 fit rollout；没有则由合作者做一次冻结学生推理，不必额外训练。所有候选共用一个库，搜索期间不得刷新，避免将轨迹分布与父代学生谱系绑定。诊断 checkpoint 可为共同 S0 或已有 checkpoint，候选学生仍从 S0 独立训练。

只选实际执行代码的明确失败、真实下一次请求边界和已知剩余调用/token 额度；结束且没有后续前缀、额度耗尽、未知用量、仅提取未执行代码、未知/基础设施反馈均不能补造状态。后续请求必须保留真实历史/输出/公开观察。JSON 题面绑定避免仅依赖可重用数字 ID。既有日志缺失不以推测补齐。

**搜索空间。** 沿用 3 工作流×2审查×2上下文×2表达的 24 配置和三个有界角色 note。原因是复用已可执行搜索语法、保持调用数/接口/策展稳定，并让修复行为能由 notes.review/notes.revise、审查证据格式及工作流组织干预。采集模式、状态库、tokenizer、预算和质量门槛是冻结合同，不由 proposer 修改。候选池/九槽预排 scope/单字段编辑和晋级规则沿用 v1.2。

**真实执行与信息边界。** 每个 `(state_id, repeat)` 使用相同四调用教师 DAG 与最多三次 verifier，终点 F4/V4；教师以真实学生历史为公共证据，可私有规划、比较、审查及修复。生成完整代码，经既有隔离验证器执行；最终观察绑定实际代码 hash，不回选早先成功。所有槽位都交接，失败与不完整单列。未知调用先留档后停止，不自动重试。

**学生监督。** 样本只含学生原前缀和 F4 纠正动作。教师 JSON code 可确定性转换为冻结的学生 JSON/fence/raw 格式，保持与验证代码相同；不构造带旧观察的新代码历史，不将纠正的未来验证结果插入其输入。私有教师提示、计划、审查和中间代码不进样本。历史错误 assistant、工具和其余前缀全部 mask，只监督最后 assistant；目标消息索引和逐样本真实 token 回执显式校验。

**策展与预算。** 最终结构通过且现有 task_gate/accepted 未否决，才具有结构资格；该证据仍有电气范围限制。学生 tokenizer/模板、最大上下文和原生格式冻结。F4 生成上限受教师及剩余学生额度共同约束，但教师 API 的 token 数不冒充学生 token；合作者逐样本报告真实前缀/目标长度、mask 检查与选中 ID，本地拒绝超长、重复、非资格或非 fit 样本。精确 messages 去重，unique 监督 token 及最大四遍曝光门槛沿用；不足标 infeasible。

教师私有调用/输入输出、验证次数、源学生推理成本、学生训练 token 与 GPU 时间分别记录。库复用只摊销重复推理，不表示原始建库免费。包内 collection_usage 汇总新增教师/验证用量，bank.source 保留原始推理成本；未知为 null。

**最小实验。** 先固定 H0、S0、预算和部署，对比自主教师轨迹与失败状态纠正数据，明确各自策展变换；再在同一纠正模式下比较 H0、Teach-aware 和 Teach-blind，以区分采集模式与搜索收益。盲提案组也使用相同 fit 状态库，其限制是不能看到开发学生诊断。本版不混合普通示范、不按状态选择不同教师候选、不增加多修复采样/学生 forward 筛选，避免同时引入多个处理因素。Solve-blind 的工作链 fitness 保持独立解题定义。

**开发/测试。** 开发集可以反复反馈，但不是独立测试证据。封存 120 题、参考和成绩始终不进入搜索服务；最终冻结后由合作者单独评测。本实现不启动学生训练、下载权重或调用学生推理服务。

**Methods draft.** We optimize a teacher harness using development feedback from independently distilled students while freezing a common bank of training-side failure states. The bank contains public student histories at legal response boundaries, source checkpoint and deployment fingerprints, actual public observations, and measured remaining budgets. Each teacher candidate uses the same bounded private workflow to produce a correction executable through the fixed student interface. Only the final verified correction is eligible for supervision, conditioned on the original student-visible prefix; private teacher conditioning and all historical assistant/tool tokens are excluded from the loss. Student-tokenizer length and final-message masking are explicitly audited by the external training owner. All candidate students start independently from a common initialization, and full-budget paired confirmation remains the promotion criterion.
