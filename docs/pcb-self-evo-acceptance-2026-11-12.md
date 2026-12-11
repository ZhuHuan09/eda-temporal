PCB self-evo v1.1 交付验收记录

2026-11-12。本记录只总结代码/接口验证；没有学生训练或 self-evo 学生收益结论。方案见 [v1.1](pcb-self-evo-v1_1.md)，命令和合作者 schema 见 [README](../harness_self_evo/README.md)。

**离线验证。** 在 E:/CommitmentDistill 执行 `python -m pytest -q tests --basetemp=reports/self-evo-release-pytest-20261112-c --tb=short`，131 项通过，其中新增 self-evo 63 项，历史 CPU 测试 68 项。覆盖 24 种配置、祖先/独立分支隔离、最后工件固定、预算与未知执行、原始前缀样本/阶段资格、包与源码漂移、错包/seed/预算/初始化、完整恢复、重复及进度回执、禁止测试扩展字段、代理校准/并列保留/审计、目标隔离、两 seed 晋级、以及 full/screen 两种三轮九槽闭环。

演示和测试中的训练回执是 synthetic，API/SFT 调用为零。它们不证明真实训练器恢复、GPU 调度、token mask 或泛化效果。实际交付目录的独立测试及 Git 复查见本地最终验收报告。

**真实 LLM + Docker 烟测。** 冻结记录位于 `E:/CommitmentDistill/experiments/self-evo-live-20261112-02/`。单题 PCBBench P37、H0 plan_then_repair / evidence_bound / all_allowed_ancestors / concise；官方 deepseek-flash、temperature=1、reasoning_effort=low。

- 四次模型生成调用，completion tokens 合计 3359，低于每次 2048/合计 6144 的上限；无自动重试。
- 两次实际 Docker verifier；首稿和最终官方结构检查通过，最终 P37 有界 task_gate/accepted 也通过。
- 凭据元数据探测一次，不计作模型生成；密钥只在内存/请求认证中使用，没有复制或回显。供应商私有 reasoning_content 不归档。
- 不运行 SFT，不启动 GPU 作业，不访问 OSE 封存测试。
- 该次冻结源码 SHA256：`9685ac9649536c4aee0591af7fea70c4bf350c2ea825bf09cf779cfe25dbdb7b`。原始公开请求/响应、用量、代码和 verifier 证据留在被忽略的本地实验目录。

首次目录 `self-evo-live-20261112-01` 在凭据解析预检失败，生成调用为零；其原始快照和失败摘要保留，未与成功重测合成一个协议。成功烟测之后新增的控制器/导出/校准接口由上述离线测试覆盖；没有为这些不改变教师工作流提示的后续变更追加付费重测。

**Git 交付。** 使用 `scripts/deliver_self_evo.py` 按明确白名单同步源码、人工文档、TOML 和测试至 E:/ai4eda-harness。JSON/JSONL、日志、SQLite、运行目录、模型和快照不在白名单，且添加 ignore。未 stage、commit 或 push。

首次目标仓库审计为 15 个新增可见文件、2 个修改文件，无新增可见运行产物；随后增加本条人工验收文档。仓库历史已有 377 个被当前规则分类为运行产物的跟踪文件，未改动或批量删除。新增 ignore 不会自动取消旧跟踪；`audit_self_evo_git.py` 拒绝暂存中的运行产物/大文件和超过 80 个新增或修改的暂存路径，防止后续误发布。

**外部依赖边界。** 正式学生搜索仍需合作者填写真实学生 revision/S0、C_star 数据与模板 mask、训练配方、完整预算、OSE ID/去重与固定部署合同，并在需要 screen 时验证完整续训。当前 PCBBench Docker 适配器不冒充 OSE 评分器。没有这些合同不能将模板或 smoke 当作正式实验结果。
