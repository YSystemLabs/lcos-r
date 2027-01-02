# LCOS-R · 面向机器人任务的局部语义编译与验证

**机器人积累了更多知识以后，完成一件熟悉的事，还需要处理多少知识？**

LCOS-R 用有限的机器人规划任务研究这个问题。系统保存完整的参考模型，根据本次目标反查可能有用的动作和前提，必要时再筛选具体对象上的动作。找到计划后，独立解释器用原模型逐步检查。全局重写保留为可选的对照方案。

**当前进度**　[P2 局部化任务相关性判断](docs/P2-trigger.md)已验证，在本轮受控更新中，规划和独立验证两端都可以只重查受影响的初始信号。上轮 64 个孤立信号的反例中，两端各自从 934 项降至 7 项。13 次请求总耗时较原限额方案降低约 89%，较按需方案降低约 9%。多条分支汇合时仍可能耗尽预算。新策略均需显式启用。[可运行示例与复现](docs/P2-trigger-method.md)

[研究动机](thinking-philosophy.md) · [理论与适用条件](tech-note-0v3.md) · [代码架构](docs/architecture.md) · [实验证据](docs/evidence.md) · [研究路线图](ROADMAP.md)

## 先看无解证明

给一台碰不到的目标设备通电。旁边另一台设备上有 12 种可独立执行的记录动作。完整源遍历需要 212,992 次检查。局部方案分别在构造和复核时枚举所有类型合法的动作绑定，确认旁侧设备的记录无法改变目标或前提，只需检查一个局部状态。两阶段共花 54 次检查。[证明条件和可运行示例](docs/P2-method.md)

## 从一个任务看局部编译

办公场景有 15 份文件。机器人需要打印其中指定的三份，粉碎另一份。把其余 11 份文件排除在本次搜索之外，会不会漏掉必要动作？

| 同一任务 | 仅按谓词依赖加载 | 再按具体对象裁剪 |
|---|---:|---:|
| 生成并通过静态过滤的动作实例 | 92 | 92 |
| 交给搜索器的动作实例 | 92 | 6 |
| 搜索中检查动作实例的次数 | 42,953 | 72 |
| 展开的状态数 | 467 | 12 |
| 源模型回放 | 4 步通过 | 4 步通过 |

这两组都先生成了 92 个实例。节省发生在后续搜索中。换成多把扫帚都能用的任务，可排除的选择很少，裁剪反而可能增加耗时。[逐例数据](results/p15/cases.csv)中的任务名为 `eval_print_batch_11`。

在仓库根目录用 Python 3.12 运行以下示例，仅需标准库。

```python
from src.experiment.p15 import source_model
from src.experiment.p15_cases import heldout
from src.rewrite.locality import LocalSession

model, _ = source_model()
task = next(t for t in heldout() if t["name"] == "eval_print_batch_11")
for strategy in ("indexed", "auto"):
    obs = LocalSession(model, strategy).plan(task)
    assert obs.result.status == "verified" and not obs.primary_failure
    print(strategy, obs.loaded, obs.kept, obs.result.bindings, obs.result.plan)
```

在同一版本上处理多次请求时，创建一次 `LocalSession` 后重复调用 `plan`。修改模型后新建会话。这里演示的是显式启用的实验入口，默认规划行为沿用 P0。

## 哪些结论影响了研究方向？

| 阶段 | 观察 | 决定 |
|---|---|---|
| [P0](docs/P0.md) | 活跃定义从 118 项降至 112 项，另存 6 个视图。两组导出的规划域相同 | 将表示规模、搜索工作量与总成本分开衡量 |
| [P1](docs/P1.md) | 相对按需加载，单独加入全局重写的配对耗时增加 20.0%，同时加入对象裁剪的完整方案增加 22.8% | 不要求知识每次扩展都进行全局重写 |
| [P1.5](docs/P1.5.md) | 原 71 例复用同一版本的校验信息后，两次运行的总耗时分别降低 79.4% 和 81.4%。无关动作增加时，搜索检查数不变，无解请求明显变慢 | 保留版本复用和依赖索引，优先研究可独立复核的局部无解证明 |
| [P2 首项](docs/P2.md) | 局部证明在无关扩展上通过收益标准，小任务未通过通用启用条件 | 保留完整源验证作为默认与回退，局部证明显式启用 |
| [P2 续验](docs/P2x.md) | 选择器在静态条件缺失时误判。增量收益集中在重复出现的昂贵证明 | 保留完整验证和完整重建对照，优先研究受限内存下的证据复用 |
| [P2 结构迁移](docs/P2-transfer.md) | 对象名称不同也能复用受保护的无解证据。获得证据和复用证据的成本不同 | 只在已核对完整双射和版本有效性时允许迁移 |
| [P2 局部迁移](docs/P2-local-transfer.md) | 对象总数可变时，重新核对新写入者后，未变化的局部证明可复用 | 优先减少无关工作量。昂贵的证明才更值得尝试复用 |
| [P2 提前筛选](docs/P2-early.md) | 目标反查可减少无关动作。搜索时保留无关事实仍会产生复制成本 | 拆开动作与状态的成本，继续验证输入和源侧检查的增量维护 |
| [P2 增量任务](docs/P2-incremental.md) | 规划输入和独立源索引均可随受控写入更新。合法计划也可能漏掉更短路径 | 维护权威版本，按需证明最短性。单条新增连接也可能引入大量依赖 |
| [P2 正向可达性](docs/P2-reach.md) | 排除没有初始来源的依赖后，无关活跃旁链仍可能使正向维护过慢 | 两端独立决定是否展开。保留孤立信号和预算耗尽的反例 |
| [P2 局部触发](docs/P2-trigger.md) | 静态必要条件能排除孤立起点，真正能传播的起点仍可能与目标无关 | 两端分别维护触发索引，继续检验多起点汇合与目标变化 |

这里的模型由人工给定，任务分类参考 [AgiBot World](https://huggingface.co/agibot-world)。实验覆盖有限对象、确定性动作和单位代价搜索。自动选择已有动作与从交互中学习新概念是两个问题。后者以及物理机器人执行均未验证。

## 如何复核

```bash
python3 -m unittest discover -q
python3 scripts/analyze_trigger.py results/p2-trigger results/p2-trigger/repeat313
python3 scripts/analyze_terminal.py results/p2-terminal results/p2-terminal/repeat313
python3 scripts/confirm_trigger.py results/p2-trigger/confirm312.csv results/p2-trigger/confirm313.csv
python3 scripts/analyze_reach.py results/p2-reach results/p2-reach/repeat313
python3 scripts/analyze_reach_switch.py results/p2-reach-switch results/p2-reach-switch/repeat313
python3 scripts/analyze_reach_budget.py results/p2-reach-budget results/p2-reach-budget/repeat313
python3 scripts/analyze_incremental.py results/p2-incremental results/p2-incremental/repeat313
python3 scripts/analyze_minimum.py results/p2-minimum results/p2-minimum/repeat313
python3 scripts/analyze_early.py results/p2-early results/p2-early/repeat313
python3 scripts/analyze_state.py results/p2-state results/p2-state/repeat313
python3 scripts/analyze_partial_transfer.py results/p2-local-transfer results/p2-local-transfer/repeat313
python3 scripts/analyze_transfer.py results/p2-transfer results/p2-transfer/repeat313
python3 scripts/analyze_p2x.py results/p2x results/p2x/repeat313
PYTHONHASHSEED=0 python3 scripts/run_p2.py --out results/v2/repeat2
python3 scripts/analyze_p2.py --out results/v2/repeat2
```

单元测试后的十三条复算命令读取各自的实验记录，后两条将首项计时和判定写到独立目录。只想从已提交的数据复算结论，可用 [P1 和 P1.5 只读复算命令](docs/evidence.md)或 [P2 只读复算命令](docs/P2-method.md)。P1 与 P1.5 使用不同的排序和计时口径，比较时请使用各自的对照组。

| 阶段 | 方案与方法 | 数据 |
|---|---|---|
| P0 | [模型和验收](docs/P0.md) · [小世界规格](tests/test_world.py) | [回归结果](results/p0-regression.json) |
| P1 | [事前方案](docs/P1-protocol.md) · [复现](docs/P1-method.md) | [原始记录](results/p1/) |
| P1.5 | [事前方案](docs/P1.5-protocol.md) · [复现](docs/P1.5-method.md) | [主实验](results/p15/) · [跨版本复跑](results/p15/repeat313/) |
| P2 首项 | [事前方案](docs/P2-protocol.md) · [复现](docs/P2-method.md) | [主实验](results/p2/) · [跨版本复跑](results/p2/repeat313/) |
| P2 续验 | [事前方案](docs/P2x-protocol.md) · [复现](docs/P2x-method.md) | [主实验](results/p2x/) · [复跑](results/p2x/repeat313/) |
| P2 结构迁移 | [事前方案](docs/P2-transfer-protocol.md) · [复现](docs/P2-transfer-method.md) | [主实验](results/p2-transfer/) · [复跑](results/p2-transfer/repeat313/) |
| P2 局部迁移 | [事前方案](docs/P2-local-transfer-protocol.md) · [复现](docs/P2-local-transfer-method.md) | [主实验](results/p2-local-transfer/) · [复跑](results/p2-local-transfer/repeat313/) |
| P2 提前筛选 | [主方案](docs/P2-early-protocol.md) · [状态投影补充方案](docs/P2-state-protocol.md) · [复现](docs/P2-early-method.md) | [实例化](results/p2-early/) · [状态投影](results/p2-state/) |
| P2 增量任务 | [主方案](docs/P2-incremental-protocol.md) · [最短性](docs/P2-minimum-protocol.md) · [复现](docs/P2-incremental-method.md) | [增量任务](results/p2-incremental/) · [最短性](results/p2-minimum/) |
| P2 正向可达性 | [主方案](docs/P2-reach-protocol.md) · [按需试验](docs/P2-reach-switch-protocol.md) · [限额试验](docs/P2-reach-budget-protocol.md) · [复现](docs/P2-reach-method.md) | [主实验](results/p2-reach/) · [按需](results/p2-reach-switch/) · [限额](results/p2-reach-budget/) |
| P2 局部触发 | [主方案](docs/P2-trigger-protocol.md) · [末端判断](docs/P2-terminal-protocol.md) · [复现](docs/P2-trigger-method.md) | [五组计时与复跑](results/p2-trigger/) · [末端试验](results/p2-terminal/) |

早期的 Phase 1、Phase 2 属于 v0.1 的历史实验，请按版本区分它们和当前的 P1、P2。[版本沿革与旧资料](docs/evidence.md)说明了当时的假设、修正原因及复现入口。
