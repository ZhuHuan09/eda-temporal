PCB self-evo v1.3 验收记录

2026-11-13。验收对象是 harness 实现和交换合同，不是蒸馏效果。

**交付。** 新增 failure_states.py 与 corrections.py：只从明确 fit 来源提取真实失败后的合法请求前缀，冻结共同诊断学生、部署/切分/tokenizer/seed/额度及输入指纹；复用四调用教师 DAG 与既有隔离 verifier，形成最终动作纠正样本。CLI、包校验、状态库挂接、合作者 token/mask 回执与现有 Teach-aware 控制器已连通。自主采集保留为独立对照。

**数据边界。** 开发诊断只用于提案，不进入状态库或 SFT；封存测试不接入。源码/合同/状态库漂移拒绝继续原 run；旧 v1.1/v1.2 从其冻结源码恢复。历史错误 assistant、工具观察和教师私有过程均不作为纠正目标，最后消息索引和 prefix mask 必须由真实 tokenizer 回执确认。

**实际检查。** 工作区全量 CPU 测试 299/299（原 self-evo 134、新纠正 97、其他 CPU 68）；命令为 `.venv/Scripts/python.exe -m pytest -q --basetemp=experiments/pytest-v13-final`。覆盖：

- 显式 fit 清单及题面绑定、开发/封存/隐藏字段拒绝、来源 hash、已执行代码和真实下一次前缀。
- 未知用量/额度耗尽/无后续前缀排除，24 个教师配置在相同状态上的纠正与 F4/V4 终点。
- 动作/观察 hash 绑定，最后失败不回选旧成功，私有 verifier 内容不泄漏，未知传输留档且不重试。
- 三种学生原生格式、私有教师上下文剥离、只监督最后 assistant、历史失败/工具全 mask、学生 token/context 审计。
- 多状态多重复与乱序输入、精确去重、全部槽位交接、零选中样本标 infeasible。
- 接入原 Teach-aware、开发诊断复用、提案与完整两 seed 确认；真实后端接口以 mock 验证，未调用付费 API。

随后补充两个完整三轮/九槽纠正搜索测试（Teach-aware、Teach-blind），单独执行 2/2 通过；确认所有候选共用同一库、提案反馈权限分离且无挂起训练请求。累计已验证 301 项 CPU 测试，新纠正测试共 99 项。源码在这些检查间未再修改。

`experiments/self-evo-v13-acceptance-demo` 已通过 synthetic 端到端演示：状态库→教师纠正→策展回执→四个模拟训练请求/诊断→提案与两 seed 晋级。真实 API/学生推理/SFT/GPU 调用均为零。CLI help、合同模板及 v1.3 TOML 解析通过。

**使用前仍需真实交接。** 当前本地没有合作者实际 fit 学生 rollout、完整冻结模型/训练合同及真实 Qwen token mask 验证。本版不合成缺失轨迹；优先让合作者导出已有记录。模板缺失值和不匹配来源会被拒绝。结构资格不代表完整电气正确，收益需后续蒸馏与冻结后独立测试确认。

**Git。** 仅白名单源码、Markdown、TOML 与测试交付；运行 JSON/JSONL、状态库、日志、SQLite、源码运行快照及模型排除。历史已跟踪运行文件保持不动，不自动 stage/commit/push。

27 个白名单文件已同步至 E:/ai4eda-harness，首次字节比较无差异。Git 审计：暂存 0、新可见运行文件 0，377 个历史已跟踪运行文件保持原状。实际交付目录复测 231/231；首次 pytest 初始化因未创建被 Git 忽略的 experiments 父目录产生 129 个 setup 错误，建立目录后复测通过，README 已明确建目录步骤。

最终补充测试在交付目录同样 2/2 通过，累计 233 项 CPU 检查通过（231 项全套 + 2 项新增完整搜索）。27/27 白名单文件字节一致，最后 Git 审计仍为暂存 0、新可见运行文件 0。
