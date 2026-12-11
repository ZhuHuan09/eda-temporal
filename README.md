# PCB self-evo workflow：自包含包（v1.3）

一个可以直接拷走的目录，包含教师 harness 搜索 + 学生蒸馏 + Teach-aware 自演化的**全部代码、题目、器件目录、验证器源码和一轮真实轨迹参考**。纯 Python 3.11+ 标准库即可运行代码与测试；真实采集需要 DeepSeek API key 和 Docker。学生训练、真实 tokenizer/mask 审计和固定评测由合作者执行，本包不含训练入口。

从本目录执行 `python -m harness_self_evo --help`。详细的 CLI 字段与 schema 见 [harness_self_evo/README.md](harness_self_evo/README.md)，设计见 [docs/pcb-self-evo-v1_3.md](docs/pcb-self-evo-v1_3.md)。

## 目录

```text
README.md / MANIFEST.json / check_package.py    本手册、逐文件 SHA256 清单、自检脚本
harness_self_evo/        主线代码（11 个 .py，约 4,800 行）
configs/                 v1.1 / v1.2 / v1.3 设计默认值 TOML、v1.4 协议配置
docs/                    v1.1–v1.3 方案与验收记录、v1.4 路线草案
tests/                   6 个测试文件（241 项通过，1 项既有失败见下文）
scripts/
  build_data.py          从包内 tasks.json 与 round-00 对话生成题面清单、指纹和规范化 episode（零模型调用）
  audit_self_evo_git.py  发布前的只读 Git 审计
  experiments/manual_f4/ 手改 F4 终稿策略（2026-11-23 对照实验的复现入口）
data/
  catalog/component.json               76 KB 器件目录，与 PCBBench upstream 一致
  pcbbench/tasks.json                  62 道 PCBBench 训练题（验证器原生格式）
  pcbbench/benchmark.tsv · tiers.json  upstream 原始题单与难度分层
  pcbbench/fit-tasks.json              {"data_role":"fit","tasks":[{task_id:"pcbb:N",public}]} × 62，collect 直接可用
  pcbbench/six-original-tasks.json · upstream-manifest.json   来源与逐文件校验
  ose/development-tasks.json           仅 45 道冻结 OSE 开发题 {task_id:"ose:N",public,family}
  ose/student-dev-episodes.json        round-00 学生开发对话，已转成 normalized episode schema
  ose/student-dev-provenance.json      上述 episode 的逐题判定、口径与计数
  fingerprints.json                    catalog_sha256 / fit_task_sha256 / search_task_sha256，填合同用
verifier/                PCBBench 验证器整包：Dockerfile、runner、gate、task_gate_v2、fixtures、符号库、upstream
examples/round-00/       2026-11-19 self-evo 第 0 轮真实轨迹（教师 310 episode、学生 45 对话、SFT 选样）
runs/                    自检与演示输出（check_package.py 自动创建）
```

## 自检

```powershell
python check_package.py
```

校验 MANIFEST 中每个文件的 SHA256，运行 `demo` / `demo-repair`（synthetic，零 API、零训练），重新执行 `build_data.py --check` 确认数据可复现，并跑 `pytest tests`。输出写到 `runs/check-<时间戳>/`。pytest 需已安装；没有则该项标记 skipped。

## 数据边界

| 集合 | 题号 | 用途 | 是否在包内 |
|---|---|---|---|
| PCBBench 训练集 | 62 题，ID 见 `data/pcbbench/fit-tasks.json` | 教师采集、失败状态库、SFT | ✅ `data/pcbbench/` |
| OSE 开发集 | 45 题，ID 见 `data/ose/development-tasks.json` | 学生诊断、提案反馈；**不进 SFT** | ✅ 仅题面与对话 |
| OSE 封存测试 | 120 题 | 最终独立评测 | ❌ 不在包内；`verifier/upstream/benchmarks/open_schematics/` 与 OSE 知识图谱已整体排除 |
| 学生 FIT 轨迹 | `pcbb:*` 的学生作答 | `build-failure-bank` 的输入 | ❌ 本地没有，见"已知限制" |

`verifier/fixtures/` 里的人工正例/反例只用于验证器自测和验收，**禁止进入 SFT，禁止挂载到模型工作区**。

## 完整 workflow

控制器 `python -m harness_self_evo advance --run RUN` 每次只返回下一步动作，从不自行发起训练或 API 调用。所有真实调用都要显式 `--execute`，输出目录必须是全新路径。

### 0. 冻结合同

```powershell
python -m harness_self_evo contract-template > local-contract.json
```

填入真实值。本包直接提供：

- `catalog_sha256`、`fit_task_sha256`、`search_task_sha256` → 复制 `data/fingerprints.json` 对应字段
- `fit_task_ids` = `fit_task_sha256` 的 62 个键；`search_task_ids` = `search_task_sha256` 的 45 个键
- `fit_limits` 每题 `{per_call_tokens, episode_tokens}`；`fit_repeats`、`budget_tokens`（被 8 整除）、`seeds`（≥2）
- `collection_mode`：主线 `student_repair`（另填 `failure_bank_sha256`、`repair_policy`）或对照 `autonomous`（后两项为 null）
- 其余 `*_sha256`（S0 checkpoint、train_recipe、eval_contract、split_manifest、mask_template、curation_policy）、`student_model/revision`、`student_eval_limits` 由合作者提供；`synthetic=false` 时缺失即被拒绝

### 1. 失败状态库（仅 student_repair；零模型调用）

输入是合作者已有的 **fit** 学生轨迹（normalized 或 chat 格式）和 `local-collector.json`（模型/revision、诊断 checkpoint、runtime、tokenizer、额度、seed 的指纹）。字段见 [harness_self_evo/README.md §A](harness_self_evo/README.md)。

```powershell
python -m harness_self_evo build-failure-bank --records local-fit-rollouts.jsonl --tasks data/pcbbench/fit-tasks.json --collector local-collector.json --output experiments/failure-banks/common.json
python -m harness_self_evo check-failure-bank --input experiments/failure-banks/common.json --contract local-contract.json
```

只收录"实际执行的失败代码 + 真实下一次请求前缀 + 已知 token 用量 + 仍有剩余额度"的状态；其余计入排除统计。把 `bank["bank_sha256"]` 填回合同的 `failure_bank_sha256`。

### 2. 初始化搜索

```powershell
python -m harness_self_evo init --contract local-contract.json --output experiments/repair-search
python -m harness_self_evo advance --run experiments/repair-search      # → attach_failure_bank
python -m harness_self_evo attach-failure-bank --run experiments/repair-search --input experiments/failure-banks/common.json
python -m harness_self_evo candidate --output local-h0.json             # 默认 H0
```

`init` 把本包源码冻结到 `RUN/source/`，之后源码漂移即拒绝继续。

### 3. 教师采集（--execute；需要 Docker 镜像与 DEEPSEEK_API_KEY）

先构建验证器镜像（一次即可）：

```powershell
cd verifier
python build.py --upstream upstream --tag pcb-self-evo-verifier:local
docker image inspect --format "{{.Id}}" pcb-self-evo-verifier:local     # → sha256:... 写入合同 verifier_image
cd ..
```

`build.py` 会用 `requirements.lock.txt` 替换 Dockerfile 的 pip 行。ARM 机器构建时在 `docker build` 加 `--platform linux/amd64`。本地构建的 image ID 与历史冻结的 `sha256:74cc568e…` 不同，这是正常的——新合同用新 digest。

**主线 student_repair**（N ≥ 4 × 状态数 × fit_repeats）：

```powershell
python -m harness_self_evo collect-corrections --contract local-contract.json --failure-bank experiments/failure-banks/common.json --catalog data/catalog/component.json --candidate local-h0.json --image sha256:<IMAGE_ID> --max-calls N --output experiments/correction-runs/h0 --execute
$traceFiles = (Get-ChildItem experiments/correction-runs/h0/traces/*.json).FullName
python -m harness_self_evo bundle --contract local-contract.json --failure-bank experiments/failure-banks/common.json --traces $traceFiles --output experiments/correction-handoff/h0
python -m harness_self_evo attach-package --run experiments/repair-search --input experiments/correction-handoff/h0
```

**对照 autonomous**（62 题 × 3 重复 × 4 调用 = 744）：

```powershell
python -m harness_self_evo collect --contract local-contract.json --task data/pcbbench/fit-tasks.json --catalog data/catalog/component.json --candidate local-h0.json --image sha256:<IMAGE_ID> --repeats 3 --max-calls 744 --output experiments/h0-fit --execute
$traceFiles = (Get-ChildItem experiments/h0-fit/traces/*.json).FullName
python -m harness_self_evo bundle --contract local-contract.json --traces $traceFiles --output experiments/h0-package
python -m harness_self_evo attach-package --run experiments/repair-search --input experiments/h0-package
```

每个 `(task|state, repeat)` 槽走同一四调用教师 DAG（P1→G2→V2→C3→F4→V4 等），终点 F4/V4 固定，V4 用隔离 Docker 真实验证；失败槽也必须交齐。

### 4. 合作者策展 → 5. 学生蒸馏 → 6. 学生诊断

```powershell
python -m harness_self_evo import-curation --run experiments/repair-search --input curation.json
python -m harness_self_evo request --run experiments/repair-search --candidate CID --tier full --seed S --output request.json
#   合作者从共同 S0 训练并在 45 道 OSE 开发题上评测，回传 feedback.json
python -m harness_self_evo import-feedback --run experiments/repair-search --input feedback.json
python -m harness_self_evo advance --run experiments/repair-search      # → await_student_diagnostics
```

合作者导出该次评测的逐题对话后，转成诊断包（零模型调用）：

```powershell
# 运行器直接导出 normalized episode：
python -m harness_self_evo convert-diagnostics --contract local-contract.json --request request.json --feedback feedback.json --records new-episodes.json --format normalized --output diagnostics.json
# 或只有 role/content 聊天记录时（--tasks 用包内 45 题清单）：
python -m harness_self_evo convert-diagnostics --contract local-contract.json --request request.json --feedback feedback.json --records new-chat.jsonl --format chat --tasks data/ose/development-tasks.json --output diagnostics.json
python -m harness_self_evo import-diagnostics --run experiments/repair-search --input diagnostics.json
python -m harness_self_evo diagnose --run experiments/repair-search --candidate CID --output local-failure-report.json
```

`scripts/build_data.py` 里的 `build_development()` 是把运行器 `{messages, result}` 格式转成 normalized episode 的参考适配器；`data/ose/student-dev-episodes.json` 是它在 round-00 上的输出，可直接作为 `--records --format normalized` 的格式样例。注意 `convert-diagnostics` 会把 episode 与 request/feedback 的 checkpoint、seed、tier 和首/末结果交叉核对，所以它只能配合**同一次评测**的 request/feedback 使用；新搜索要用合作者的新导出。

### 7. 提案（单字段变异）→ 8. 晋级

```powershell
python -m harness_self_evo advance --run experiments/repair-search      # → propose
python -m harness_self_evo propose-packet --run experiments/repair-search > local-proposal-packet.json
#   修改器（DeepSeek 或人工）返回 {value, failure_pattern, evidence_ids, hypothesis, competing_explanations, predicted_effect, regression_risk, validation_plan} 或 {abstain:true}
python -m harness_self_evo submit-proposal --run experiments/repair-search --slot N --input local-proposal.json
python -m harness_self_evo review-note --run experiments/repair-search --slot N --reviewer NAME --accept   # 仅 notes.* 槽
python -m harness_self_evo export-candidate --run experiments/repair-search --candidate NEW_CID --output local-child.json
```

新候选回到步骤 3。三轮九槽；冠军只在完整预算下被挑战：首 seed 净增 ≥ 2 题、第二 seed 正增益且两 seed 合计 ≥ 4 题才替换。九槽耗尽后 `advance` 返回 `search_complete_freeze_finalists`，由合作者单独派封存 120 题评测，测试结果永不进入控制器。`python -m harness_self_evo status --run RUN` 随时查看状态。

## 零依赖演示

```powershell
python -m harness_self_evo demo --output runs/demo
python -m harness_self_evo demo-repair --output runs/demo-repair
python -m pytest -q tests --basetemp=runs/pytest
python scripts/build_data.py            # 重新生成 data/ 下的清单与 episode；--check 只校验
```

`demo-repair` 用 synthetic 失败状态库把步骤 1–8 完整走一遍（`api_calls=0`、`training_runs=0`）。

## examples/round-00 内容

2026-11-19 self-evo 第 0 轮（v0，H0 教师自主采集），`archive-manifest.json` 含 1,287 个文件的 SHA256。

| 子目录 | 内容 |
|---|---|
| `teacher/episodes/pcbb-<题号>-r<重复>/` | 310 个教师 episode（62 题 × 5 重复）：`trace.json`（harness_self_evo 原生格式）、`result.json`、`state.json`、合格时 `sample.json` |
| `student-dev/episodes/sft-ose<题号>/` | 45 道 OSE 开发题的学生对话：`trace.json`（`{messages, result}`）、`EPISODE_COMPLETE.json`；汇总在 `student-dev/per-episode-results.json` |
| `sft/selection.json` · `dataset-manifest.json` | 实际入训的 54 行选样与 65,536 监督 token 的分布，不含权重 |

不含模型权重、凭据、HTTP 原始记录和 120 道封存题。这些轨迹的 `source_sha256=b82210f8…` 与本包源码（`9cfe91a5…`）不同，`bundle` / `attach-package` 会按设计拒绝——它们是格式与分析参考，不能挂接到新 run。离线分析可直接读 `trace.json`。

## 已知限制

1. **学生 FIT 轨迹不在包内**。`build-failure-bank` 需要 `pcbb:*` 的学生作答；本地归档只有 OSE 开发题对话。补齐方式：合作者导出 fit 轨迹（schema 见 README §A），或做一次冻结学生推理。
2. **历史轨迹不能挂接**（源码指纹不同，见上）。
3. **Docker 镜像需自行构建**；本包不含镜像。
4. **pytest 有 1 项既有失败**：`test_student_corrections.py::test_live_correction_preflight_uses_existing_backends_with_bounded_calls`，测试夹具缺少 `teacher_provider` 属性，在源仓库中同样失败；`check_package.py` 将其列为已知项。
5. **学生开发对话的口径**：代码为 `extracted`（归档没有运行器实际执行的代码），`finish_reason` 为 `unknown`；首/末轮 `structural_pass` 取运行器记录的 `first_pass` / `nonempty_official_pass`（官方通过且电路非空）。题 221、222 官方通过但电路为空，详见 `data/ose/student-dev-provenance.json`。
6. **没有训练入口**。学生 SFT、真实 Qwen tokenizer/mask 审计和固定评测由合作者执行；本地只校验其回执的一致性。
7. `.gitignore` 提示：源仓库的发布脚本默认忽略 `*.json` / `*.jsonl`；若把本包纳入 Git，需为 `data/` 显式加白名单，`examples/` 与 `runs/` 建议继续忽略。

## 来源与校验

`MANIFEST.json` 记录每个文件的 SHA256、字节数和源路径（`E:\ai4eda-harness` 内相对路径，生成文件标 `generated`）。PCBBench upstream 的 commit 与逐文件校验在 `data/pcbbench/upstream-manifest.json`；round-00 轨迹的校验在 `examples/round-00/archive-manifest.json`。重新打包：`python scripts/package_workflow.py --dest <目录>`（位于源仓库 `E:\ai4eda-harness\scripts\`）。
