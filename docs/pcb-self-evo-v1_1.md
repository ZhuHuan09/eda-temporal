PCB self-evo v1.1：蒸馏感知搜索与合作者交接协议

2026-11-13：当前默认实现已更新为 [v1.2 Teach-aware](pcb-self-evo-v1_2.md)。本页保留 v1.1 盲修改器设计；旧 run 使用各自冻结源码恢复，不原地改变权限。

2026-11-12。取代旧 v1 中关于搜索空间、预算筛选和交接实现的设计条款；旧文件保留作为高保真参考。这里交付的是可执行 harness 与外部训练协调器，未交付或启动学生训练器。当前 PCB 学生依据合作者记录为 Qwen3.5-9B；不沿用旧模拟电路分支的 27B 配置。实际模型 ID、revision、数据切分和训练合同由合作者冻结后填入本地 run contract。

**研究问题与干预。** 固定黑盒教师、公开题面/目录、工具、质量合同、学生 S0、共同策展 C_star、训练配方和学生部署，比较按教师终局 StructuralPass 选择与按完整蒸馏后学生 StructuralPass 选择的教师 harness。短训是预算分配策略，独立报告其错淘汰与成本，不把它叫作真实教学终点。测试集不进入控制器。

| 蒸馏杠杆 | v1.1 决策 | 原因与论文依据 |
| --- | --- | --- |
| 方案探索与反馈修复结构 | 搜索：规划后修复 / 独立候选比较 / 顺序反馈修复 | 改变产生何种决策和修复状态，沿用已运行四调用基础 |
| 过程证据表示 | 搜索：narrative / evidence_bound | 让工具证据、错误与动作有可观察关联；动作监督动机见 [HAD](https://arxiv.org/html/2610.02858v1) |
| 后续决策依赖的历史 | 搜索：完整允许祖先 / 当前相关工件 | 检验上下文负担与信息损失，保持真实前缀 |
| 教学表达粒度 | 新增搜索：concise / diagnostic | 改变教师实际公开输出的冗余和诊断细节；受 [Gen-SSD](https://arxiv.org/html/2604.02819v1) 启发，未照搬分块多采样 |
| 角色规则 | 搜索：design/review/revise 各一个有界英文 note | 允许训练证据驱动局部变化；自然语言的语义越界须审阅 |
| 策展、代码/过程 loss、token mask、数据曝光 | 每个主搜索固定 | 不混入训练配方差异。先独立做共同任务/终点的监督构成消融，再冻结 C_star |
| 学生似然/隐状态兼容性选择 | v1.1 仅诊断，不自动按该分数淘汰 harness | [SCAS](https://arxiv.org/html/2605.26872v5) 是样本选择证据；[Capacity-Dependent Effects](https://arxiv.org/html/2608.13721v1) 提醒早期易学可能长训反转 |
| 学生失败状态纠正、动作偏好 | 后续独立变体，未混入主空间 | [FPRT](https://arxiv.org/html/2611.09042v1)、[Harness-Zero](https://arxiv.org/html/2609.24974v1) 有依据，但会改变采集状态分布或训练目标 |
| 继承父候选学生权重、合并多候选数据 | 主比较禁止 | 改变独立候选教学效应；[HERD](https://arxiv.org/html/2610.31401v1) 是累计学习近邻 |

空间为 3×2×2×2=24 个结构配置，加三处有界 note，并非只有 24 个完整候选。note 各最多 128 词/2048 UTF-8 字节，一次只改一个字段。静态检查不是任意英文指令的安全或任务无关性证明；真实采集前，对 note 做有归属的语义审阅，CLI 会将其放入 review_pending。此项是共享研究处理边界，不需要对普通代码修改逐项审批。

保持四次教师调用、至多三次公共 verifier、F4/V4 固定终点。独立 G2 看不到 G1/V1；focused 的 F4 只保留被选候选及反馈，非法选择按最近有效代码回退，绝不按隐藏分数回选。首稿成功也执行后续阶段，最终失败仍记失败。格式错误进入后续可见反馈，不补免费调用。编译源码、有效提示、输入、目录和请求都做指纹。

**搜索与候选池。** 三轮各三提案，共九槽：skeleton 两次、teaching_style 两次、review/context 各一次、三种 note 各一次，按 search seed 打乱。proposer 每槽至多一次 API 调用、1024 completion token，只看到父候选的至多八份 fit 证据，不看到 OSE/学生分数或任意文件系统。非法、重复、abstain 和传输未知均消耗槽位。

所有候选归档；父池只含已有完整目标测量的候选，最多三个：当前冠军、首 seed 目标领先者、补充未解任务最多的候选。普通分支确定性轮换父池，RandomParent-Teach 对同池均匀抽样；两者 proposer、scope 和权限一致。短训候选不能进入正式父池或成为冠军。Teach 分支不能用教师通过率淘汰候选。

**短训与晋级。** 默认 fidelity=full；calibrate 模式为所有候选收集 B/8、B/2、B 的结果，不淘汰。screen 模式只有校准证据通过后才可淘汰。它们共享同一目标学生、S0、全 B 学习率进度及固定部署，每个候选/seed 从同一 S0 独立开始；只允许同一候选/seed 内的精确续训。

校准最低要求六个不同锚点，覆盖三种图和每个二值轴；两个 seed 均有三个预算档的真实逐题结果。对锚点所有三候选组合模拟筛选，完整预算赢家保留率至少 95%，最差遗憾至多一题。这只是工程准入，相关组合不是独立统计样本，六个锚点也不能证明跨域泛化。失败则不用 screen；先验文献相关性不能代替本任务校准。[TuneAhead](https://arxiv.org/html/2606.17660v1)、[ASHA](https://arxiv.org/abs/1810.05934)

`init-calibration` 登记六个固定锚点，独立于九槽正式搜索且不进入父池；若正式提案命中同一 genome，可显式登记并复用同合同缓存。校准计算单独记账，不因重用而从总成本中消失。

每轮先所有候选训至 B/8，名义保留两名；再训至 B/2，名义保留一名。每档以终局通过题数排序，保留 cutoff 以下一题以内的所有候选，含所有同分；早期全零时全部保留。实际保留数可以超过名义配额，成本也会随之增大。未完成、基础设施失败和未达 B 是状态，不是零分。

搜索开始时按 seed 预选一轮，从该轮所有被淘汰候选中均匀抽一名训满。没有淘汰则无审计；审计候选比保留者完整预算最好成绩高至少两题时，暂停筛选，补齐所有已提案但未训满的可行候选，并将以后各轮训满。审计结果和额外费用分列。当前规则只审计一个预选轮，不能声称穷尽检测所有错淘汰。

冠军挑战仅使用完整预算 B（Solve 使用完整教师测量）。首 seed 比当前冠军净增至少两题才进入确认；第二 seed 候选和冠军都测，第二 seed 必须正增益，两个 seed 合计净增至少四题才替换。同分或确认反转保留冠军。每个候选挑战一次，等待回执不重新发训练。H0 先取得完整 seed A 测量作为初始冠军；确认时若缺其 seed B，才追加请求。三个训练 seed 的最终封存测试在搜索结束并冻结候选后另行派发，测试结果不导入搜索 DB。

若名义 3→2→1、无近分保留且精确续训，每轮用 1.625B，三轮 4.875B；一名 B/8 淘汰候选审计再加 0.875B，共 5.75B，对照为九次 B。若无法恢复完整状态，每层从头训则每轮 2.375B。H0、校准、确认 seeds、所有推理/采集/评测另计，不是端到端省算承诺。

**你交给合作者。** 训练包只含 fit 轨迹，包含真实请求前缀、原始公开响应、阶段角色、代码/观测、终局质量范围、槽位和源码指纹。包含失败轨迹是为了留证和策展，不表示所有响应都可作正监督。当前官方结构通过与有限的任务电气验收分列；未检查的过程不能因末稿通过而自动合格。工具观测只能作上下文。

合作者先返回 curation receipt，冻结 dataset URI/hash、唯一监督 token、角色 token 构成、合格任务覆盖、C_star 和真实模板/mask hash、过程目标独立审阅或排除状态。固定 max_dataset_passes=4，若唯一监督量小于 B/4，候选标记 infeasible。增加重复次数不能伪装为增加唯一数据。

v1.1 的共同策展默认 C_star-native-verified：只保留真实完整 assistant 目标及真实请求前缀；代码目标必须在自身阶段官方结构检查通过，已有 task_gate 明确失败则排除，无完整电气验收时保留范围标签；过程目标必须另行审阅，没有审阅则排除。按完整 messages 的内容 hash 去掉精确重复，以冻结顺序构造数据；不按学生 loss、教师终局排名或 search 成绩挑样本。不截断代码来适配长度，超长样本排除并报告。助手目标 token 等权 NLL，题面/工具/前缀不计目标 loss；不搜索角色权重、动态课程或偏好 loss。真实 tokenizer、模板和优化器数值由合作者冻结，但必须遵守这一共同策略。`inspection.jsonl` 提供真实样本与逐阶段资格提示，绝不自行把未知过程批准为正例。

控制器随后给 training request：candidate/package/curation/dataset/合同 hash、seed、当前档 token 目标、完整 B 与学习率 horizon、共同 S0、训练与部署指纹，以及同候选续训 checkpoint。request_id 内容寻址；重复请求返回原 ID，不创建第二个学生作业。请求只是交接记录，不是已启动的训练。

**合作者返回。** 完整字段和例子见 [接口 README](../harness_self_evo/README.md)。核心是实际监督/处理 token、实际曝光、GPU 小时、checkpoint 和恢复状态 hash，以及覆盖全部冻结 OSE search ID 的逐题首答/最终二元结果。completed 才能计分；incomplete 可单调更新为 completed，终局回执不可覆盖。错包、错 seed、错初始权重、错训练/部署/切分、混入 test ID 和重复冲突均拒绝。checksum 提供一致性核验，不是远程执行真实性或签名认证证明；实际训练仍须由合作者审计。

恢复必须明确 optimizer、scheduler、RNG、数据游标、token 计数和梯度累计均已还原，并回报实际加载的 checkpoint hash。当前旧本地蒸馏脚本不支持 resume；在合作者证实能力前用 full 模式。全项目训练/前向/评测同时最多四 GPU，控制器只记录此合同，不宣称已经替合作者实施 GPU 调度。

**实现范围。** `harness_self_evo` 是纯标准库包，可直接运行；SQLite 保存控制器状态，JSON/JSONL 只作为本地交换格式。已实现工作流、隔离路由、轨迹冻结、策展/训练回执核验、三目标选择、父池、三轮调度、短训校准与审计、确认晋级和预算有限的 DeepSeek 适配器。Docker 适配器只接 PCBBench；OSE 评分器由现有 OSE 运行方通过冻结回执或 Python verifier 回调接入，不能把 PCBBench 数字题号规则套给 OSE。

实际实验就绪仍需要真实切分/去重、C_star、目标模型 revision、S0、训练与 Hs 指纹及合作者资源安排。模板缺失值会被拒绝，离线 demo 标明 synthetic，不能导入真实搜索。代码可运行不等于已有 self-evo 学生增益结果。

**Methods 草稿。** We optimize a bounded teacher harness over three execution graphs, two review representations, two context-routing policies, and two public explanation styles, together with bounded role-policy edits. These variables intervene on exploration, evidence-to-action correspondence, history dependence, and supervision density. The teacher, public inputs, verifier, common curation policy, student initialization, training recipe, full supervision budget, and deployment runtime are held fixed. Native request prefixes and per-stage quality evidence are preserved; tool observations are never assistant targets.

We distinguish candidate archiving, parent eligibility, budget allocation, and champion promotion. A shared objective-blind proposer reads only training-side evidence. The selection service uses either teacher execution outcomes or independently distilled student outcomes. Short-training measurements may allocate resources only after an empirical calibration gate; ties and near ties are retained, and a prespecified random audit evaluates an eliminated candidate at full budget. Calibration and audit costs are included in the search cost.

Only complete full-budget measurements can challenge the incumbent, and promotion requires improvement under a second matched seed. Each candidate starts from the same student checkpoint; continuation is permitted only within the same candidate and seed with complete training-state restoration. Final held-out evaluation is performed separately after freezing the selected candidates. We report bounded structural/task acceptance, coverage, supervision composition, paired gains and regressions, proxy selection errors, and actual computation rather than equating token budgets with GPU hours.
