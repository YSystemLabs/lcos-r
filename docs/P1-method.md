# P1 实现与复现说明

[测试方案](P1-protocol.md)和评估输入先固定在 [f4360ba](https://github.com/YSystemLabs/lcos-r/commit/f4360ba603c2aafb3f18132d0e72dac7376d13dd)。各组仅在规划使用哪些动作实例、是否先编译视图上有区别。都用同一版五域知识、对象、初态、动作、守卫、目标和单位代价 BFS。没有外部学习或测试集拟合。

## 1. 为什么这个裁剪可以保留计划

[实现](../src/rewrite/pass3_object_pruning.py)使用两次反向追踪。按需加载只看到带正负号的谓词名。Pass 3 进一步看到包含对象名的事实。举例来说，目标是给三台指定电器通电。按需加载会保留通电动作的所有可行绑定，Pass 3 只保留能影响这三台电器或其他所需条件的绑定。

对每个正目标找出所有可添加它的动作，对每个负目标找出所有可删除它的动作。把保留动作的全部正负前提加入待查集，直到不再出现新依赖。守卫在导出时已成为前提。即使某个前提现在为真，也要追踪其实现动作，因为执行中它可能被破坏。静态过滤只剔除没有任何写入者且从初态就不成立的条件所对应的绑定。

选择器只能返回原动作索引。独立扫描重新从目标和保留动作读出所需的正负事实，拒绝遗漏任何可能支持它们的动作。保留的动作按原顺序取回，前提、效果和参数均不变。源模型、初始事实、完整对象表、硬约束、查询接口始终保留。本文的裁剪对象是搜索可用的 **具体动作绑定**，不声称减少公共类型、源对象或永久存储量。

在确定性、无条件增删效果、合取目标的有限模型内，把一条原计划中省略的动作全部去掉。对每个保留步骤，原先为真的所需文字在较短轨迹中仍然为真。因为若一个省略动作能建立该文字，它必然已被反查选中。相同的保留动作对同一个文字有相同的增删效果，可逐步归纳到最终目标。反向包含由保留动作原封不动得到。因此在此规划子集上，可达性和单位代价的最短长度保持。这里没有保证固定搜索预算下的求解率相同，也没有涵盖时序条件、条件效果或任意外部不变量。

[任务会话](../src/rewrite/planner.py)通过 P0 源解释器检查每个计划的全部步骤、不变量与原目标。候选报穷尽时另用源模型 DFS。若依赖核对失败、回放拒绝或报告假无解，则重试未裁剪的规划视图，保留首轮失败、累计实例化和 BFS 绑定次数、计入重试时间。正常回归将这类恢复也视为失败。超限仍标记未知。全局编译在每个模型版本做一次结构检查，阶段任务用于同等条件下的端到端验收。没有先按每个任务求解再把答案交给选择器。

## 2. 复现

从仓库根目录运行。核心实验不依赖第三方包。可指定单独目录以免覆盖此次提交的机器相关计时。

```bash
python3 -m unittest discover -v
PYTHONHASHSEED=0 python3 scripts/run_p1.py --out results/v2/repeat
python3 scripts/analyze_p1.py --out results/v2/repeat
# 可选的事后检查，调整排序并复核超限个案
PYTHONHASHSEED=0 python3 scripts/p1_order_sensitivity.py --out results/v2/repeat
```

也可单独执行 `--part check`、`time`、`stress`、`memory` 或 `recovery`。分析器不带参数时直接从 [已提交 CSV](../results/p1/) 重算汇总。领域顺序的缩写使用 r（零售）、i（工业）、c（餐饮）、o（办公），家居作为共同基础。

```python
from src.experiment.p1_cases import heldout
from src.experiment.systems import ExpandOnly, load_sigma_0, load_deltas
from src.rewrite.planner import PlannerSession

model = ExpandOnly().setup(4, load_sigma_0(), load_deltas())
session = PlannerSession(model, "slice")
obs = session.plan(heldout()[0])
assert obs.result.status == "verified" and not obs.primary_failure
print(obs.result.plan, obs.generated, obs.kept, obs.result.bindings)
```

## 3. 数据字典

| 文件 | 内容 |
|---|---|
| [correctness.csv](../results/p1/correctness.csv) | 每种领域顺序和每组的累计检查。old_rechecks 只计先前阶段已出现的任务 |
| [s4.csv](../results/p1/s4.csv) | 五域齐备后每任务各组工作量、完整组的具体计划。合并前核对该组 24 种顺序的结果一致 |
| [timings.csv](../results/p1/timings.csv) | 冷启动扩展与固定模型复用的全部配对记录。block 和 slot 是重复轮次和组别位置 |
| [stress.csv](../results/p1/stress.csv) | 按家族、干扰物数量、组别与重复轮次记录。超限耗时不参与完成时间比较 |
| [memory.csv](../results/p1/memory.csv) | 单独使用 tracemalloc 记录 Python 分配的峰值字节，不等同于进程常驻内存 |
| [recovery.csv](../results/p1/recovery.csv) | 故意清空具体动作选择后，核对失败和重试结果。恢复耗时是总时间的一部分 |
| [summary.json](../results/p1/summary.json) | 跨顺序计数、时间分项中位数、配对成本比和事先约定的决策 |

逐次计划、状态和工作量的完整轨迹在执行 check 时写入 `results/v2/p1-trace.jsonl`，不跟踪提交。每行依次为领域顺序、阶段、组名、任务、状态、计划、BFS 绑定次数、展开状态、生成绑定数、保留绑定数与首轮失败。

计时包含模型合并、全局重写、冻结、域导出与解析、每任务输入检查和问题导出、选择、BFS、回放或无解验证、自然回滚与少量统计开销。setup_ms 是合并和阶段初始化。prepare_ms 包含每个任务重新检查签名、冻结任务和生成解析问题的成本。select_ms 包含实例化、静态过滤和相关性核对。总时间按实际经过时间计算，各分项的中位数通常不相加。复用只缓存阶段域，不缓存计划。压力测试单独报告热域的每任务成本。计时受运行环境影响，轮次和领域顺序之间共享任务，不做独立样本显著性推断。
