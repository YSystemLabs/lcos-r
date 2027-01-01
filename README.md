# LCOS-R · 面向机器人任务的局部语义编译与验证

**机器人积累了更多知识以后，完成一件熟悉的事，还需要处理多少知识？**

LCOS-R 用有限的机器人规划任务研究这个问题。系统保存完整的参考模型，根据本次目标反查可能有用的动作和前提，必要时再筛选具体对象上的动作。找到计划后，独立解释器用原模型逐步检查。全局重写保留为可选的对照方案。

**当前进度**　P1.5 已完成。实验支持在同一模型版本内复用校验结果，在已测范围内，增加无关动作没有增加规划器的搜索工作量。确认无解时，验证器仍可能遍历大量无关状态。P2 将先研究这个缺口，尚未实施。

[研究动机](thinking-philosophy.md) · [理论与适用条件](tech-note-0v3.md) · [代码架构](docs/architecture.md) · [实验证据](docs/evidence.md) · [研究路线图](ROADMAP.md)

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

这里的模型由人工给定，任务分类参考 [AgiBot World](https://huggingface.co/agibot-world)。实验覆盖有限对象、确定性动作和单位代价搜索。自动选择已有动作与从交互中学习新概念是两个问题。后者以及物理机器人执行均未验证。

## 如何复核

```bash
python3 -m unittest discover -q
PYTHONHASHSEED=0 python3 scripts/run_p15.py --out results/v2/repeat15
python3 scripts/analyze_p15.py --out results/v2/repeat15
```

上述命令将新计时写到独立目录。只想从已提交的数据复算结论，可用[证据索引中的只读复算命令](docs/evidence.md)。P1 与 P1.5 使用不同的排序和计时口径，比较时请使用各自的对照组。

| 阶段 | 方案与方法 | 数据 |
|---|---|---|
| P0 | [模型和验收](docs/P0.md) · [小世界规格](tests/test_world.py) | [回归结果](results/p0-regression.json) |
| P1 | [事前方案](docs/P1-protocol.md) · [复现](docs/P1-method.md) | [原始记录](results/p1/) |
| P1.5 | [事前方案](docs/P1.5-protocol.md) · [复现](docs/P1.5-method.md) | [主实验](results/p15/) · [跨版本复跑](results/p15/repeat313/) |

早期的 Phase 1、Phase 2 属于 v0.1 的历史实验，请按版本区分它们和当前的 P1、P2。[版本沿革与旧资料](docs/evidence.md)说明了当时的假设、修正原因及复现入口。
