# Basic harness PCBBench 采集入口

本接口使用独立管理的 `../../benchmark/pcbbench/upstream` 中全部 62 道原始任务，联合生成完整 SKiDL，最多三轮生成/反馈修订。官方 verifier 不变；六题的一致性 gate 单列，其他任务未评估一致性。不会自动生成 SFT。

在 WSL/Linux、Docker 可用的环境执行。以下命令从 Basic harness 根目录运行：

```bash
python3 harness.py pcbbench tasks
python3 harness.py pcbbench plan --output /path/to/new-pcb-run --repeats 5 --repeat-start 0 --workers 24
python3 harness.py pcbbench check --run /path/to/new-pcb-run
python3 harness.py pcbbench collect --run /path/to/new-pcb-run
# 上一条只做预演。仅明确需要付费采样时，先安全设置 DEEPSEEK_API_KEY，然后执行：
python3 harness.py pcbbench collect --run /path/to/new-pcb-run --execute
```

也可使用统一采集工具前缀：`python3 tools/collect_trajectories.py --benchmark pcbbench plan ...`。未指定该前缀时保留原生 CircuitIR 流程。

`plan` 不调用 API，但检查 Docker 镜像并锁定不可变 image ID；默认 `ai4eda-pcbbench:0.2.1-rescore`，可传 `--image`。缺镜像时先运行 `python3 benchmarks/pcbbench/build.py`。可传 `--upstream`、重复 `--task-id`、`--model`、`--endpoint`、`--credential-env`。默认温度 1、reasoning_effort low、普通题每次16K/总24K，Hard 每次32K/总64K；verifier 并发4。适配器面向支持该 API 参数的 DeepSeek，其他服务需另验兼容性。

每个计划快照包含原题、器件库、独立采集器、HTTP transport 和所需 Basic src，启动检查全部指纹。无需读取任何 experiment 目录或 HEG 密钥文件。环境变量只在模型宿主读取，不传入 verifier 容器。Docker 无网络、只读根、资源限额及受限 SKiDL 检查沿用现有验收接口。

`runs/collection-001` 已存在则拒绝重跑，不会自动重放中断的可能计费请求。锁按计划目录隔离。不同计划的并发由操作者统一管理，24 是每个计划的上限。冻结后的配置不应修改；重新规划会形成新协议。

离线验证单个工件（不调用 API）：

```bash
python3 harness.py pcbbench verify --run /path/to/new-pcb-run --task-id 1 --candidate benchmarks/pcbbench/fixtures/p1-positive.py --output /path/to/new-verification
python3 benchmarks/pcbbench/test_collection.py
```

成功退出表示官方通过且已实现 gate 未失败；其他56题 gate 未评估，不能解释为电气功能已验证。验收 fixtures 只用于测试，不应进入教师提示或 SFT。

输出保留每次 request、response、candidate、score、工具日志和终局 trace。它是 PCB 专用轨迹格式，尚未接入原生 CircuitIR `export-sft`，不能将该导出器用于 PCB 数据。当前未推断训练/测试划分。

本次接入不改变此前310槽位的冻结实验，不冒称新入口已完成在线验证；验证包括离线计划与预演、4项模拟模型回归，以及新入口的真实 Docker 正反例。

## 2026-11-09评分修复

AST逐语句序列化修复import后同一行代码被注释的问题；校验声明Part与提取Part多重集，拒绝空电路。原始代码不改写。10题有定向正反例验证的有界静态合同（P1/P3/P5/P14/P28/P33/P37/P41/P42/P43）；其余题执行必要条件检查，满足后仍为unverified。采集遇到该状态终止为needs_spec_review，不把它当成功或反复请求模型补救验证器覆盖不足。旧六题白名单覆盖分支已删除。旧实验快照不改动，新入口属于不同评分协议。

0.2.1补充REF3033串联RC输入滤波等价拓扑；70个Docker正反例通过。全62题仅有必要条件检查，10题具备有界合同验收证据。不得用此宣称全benchmark功能准确率。
