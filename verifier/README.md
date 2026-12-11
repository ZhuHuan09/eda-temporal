# PCBBench 六题离线验收

原题 P1/P3/P5/P14/P37/P42，保留原始 `run_rex.verify_code` v2 评分；`gate.py` 为独立补强判据。无教师采样、无训练、无GPU。`fixtures/` 是人工验收工件，**禁止进入SFT或教师示例**。

## 运行

在 Linux/WSL 和 Docker 下：

```bash
cd "/mnt/e/ai4eda-harness/basic_harness v0.1/benchmarks/pcbbench"
python3 make_fixtures.py
python3 test_gate.py
python3 build.py  # default: project benchmark/pcbbench/upstream
python3 run_acceptance.py --output results/run-001
```

输出目录必须不存在，避免覆盖历史。每个工件独立容器：无网络、只读根目录、只读候选、无宿主凭据、2CPU/1GiB、90秒上限。`official.reward`、`official.passed` 与 `task_gate.passed` 分开保存；联合通过不能称为官方成绩。

仅使用上游附带的六题所需符号库，SKiDL 2.2.0执行及ERC；不声称运行KiCad CLI或完成实板功能验收。上游runner导入时构造OpenAI客户端，适配器只给无效占位字符串，调用路径仅限verify_code，容器无网络。

## 范围和接口

任务原文以项目 `benchmark/pcbbench/upstream/benchmarks/pcbbench/benchmark.tsv` 为准。输入为完整SKiDL代码；当前允许声明式直线程序（Part、Net、赋值、引脚连接），不允许任意Python、属性访问或外部库。上游原文不因此改动；这是本地验收接口限制。

外部端口使用原题名称；缺省电源端口约定：GND、P3的VDD、P37的VCC。内部网络、元件位号、顺序和无极性无源端子可改名/交换。P3限定四电阻差分放大器，P1限定两电阻分压器。其他合法拓扑未覆盖时应记为不支持，而不能宣称电气错误。

具体规则、判据来源与局限见 `protocol.json`、`gate.py`。P1的1%是明确声明的本地验收容差；P5输出电容下限来自TLV1117资料，不是上游题目新增文字。后续用于训练前必须披露这些附加合同，不能仅在隐藏评分侧悄悄增加要求。

官方自动把未接引脚设NC、按名字作器件fallback等行为原样保留。独立gate通过实际引脚数字与拓扑检查必需连接。官方实现存在漏判时报告原成绩，不修改官方源码抬高验收数字。

## 来源与许可

上游：https://github.com/HZou9/PCBSchemaGen_v2 ，commit见protocol。代码、数据和符号库分别沿用上游LICENSE、LICENSE-DATA、library/LICENSE.md；本包保留所有许可。正式任务存储与脚本交付位置见项目交付报告。

## 规则来源

| 题 | 原题硬要求 | 独立补充/局限 |
|---|---|---|
| P1 | VIN60V、VSENSE3.3V、电阻分压 | 两电阻拓扑；1%是本地公开容差；未检查封装耐压 |
| P3 | 单OPA328、四电阻匹配、VREF1.65V、差分±2V、输出0..3V | 理想闭环增益计算，未替代器件动态仿真 |
| P5 | TLV1117-33、12V到3.3V | 输入去耦与输出>=10uF；ESR/负载/热仍待检查 |
| P14 | UCC27211、HO/LO、bootstrap、门电阻、无额外bootstrap二极管或功率MOS | 显式连接与独立门电阻，未模拟时序 |
| P37 | SN65HVD230、120Ω、100nF、RS接地、TXD/RXD、CANH/L | 逐引脚核对；不依赖上游KG的TX/RX角色命名推断引脚 |
| P42 | W25Q64JV、SPI、CS上拉、HOLD/WP、去耦 | 单SPI模式HOLD/WP高电平；四线模式等不在范围 |

器件资料：
- https://www.ti.com/lit/ds/symlink/tlv1117.pdf
- https://www.ti.com/lit/ds/symlink/ucc27211.pdf

这些限制只用于本轮可执行验收；未验收的合法替代设计不能据此判为物理错误。官方通过率和本地合同通过率须分别报告。

## 环境复现

`requirements.lock.txt`记录本次镜像实际安装的完整版本，`results/*/environment.json`记录镜像ID与运行源码指纹。Dockerfile保留首次实际构建命令；build.py发现lock后会在临时构建目录将依赖安装步骤改为精确安装lock。版本变化时不得混用验收结果。镜像使用上游自带符号库，不依赖本机KiCad标准库。

## 本次实测结果

| 原题 | 正例及等价变体联合通过 | 反例被补强后拒绝 | 官方放行的反例 |
|---|---:|---:|---:|
| P1 | 2/2 | 6/6 | 6/6 |
| P3 | 2/2 | 6/6 | 5/6 |
| P5 | 2/2 | 6/6 | 3/6 |
| P14 | 2/2 | 6/6 | 4/6 |
| P37 | 2/2 | 6/6 | 4/6 |
| P42 | 2/2 | 6/6 | 4/6 |

原始证据：[汇总](results/acceptance-001/summary.json)、[环境](results/acceptance-001/environment.json)。定向反例比例不代表真实模型输出错误率。没有API、训练或GPU。

## 通用采集接入

现已接入 Basic harness：`python3 harness.py pcbbench ...`。参见 [采集说明](COLLECTION.md)。
