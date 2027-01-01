# 正向可达性与反向需求的实现及复现

[结论与反例](P2-reach.md) · [增量任务接口](P2-incremental-method.md) · [技术笔记](../tech-note-0v3.md)

## 一个可直接运行的例子

在仓库根目录执行。给无信号旁链接上目标，接成环，再加入、撤回信号和备用入口。这里刻意启用持续增量维护，便于观察撤销范围。

```python
from src.experiment.reach_cases import BUDGETS, sequence
from src.rewrite.reachability import ReachabilitySession

model, frames = sequence("ring", 1000, 3691)
session = ReachabilitySession(model, "delta")
for i, frame in enumerate(frames):
    token = session.apply(token, **frame.update) if i else session.load(frame.task)
    obs = session.plan(token, **BUDGETS)
    assert obs.result.status == frame.expected()["expected_status"]
    assert len(obs.result.plan) == (frame.length or 0)
    assert not obs.primary_failure
    if i == 1:
        assert (obs.generated, obs.kept, obs.proof_rules) == (8, 7, 7)
    if frame.label == "lose_entry":
        assert obs.forward_removed == 991
        assert obs.forward_facts == obs.source_forward_facts == 8
    print(frame.label, obs.result.status, len(obs.result.plan),
          obs.kept, obs.proof_rules, obs.proof_status)
```

[会话](../src/rewrite/reachability.py)复用 `load / apply / plan / invalidate`。模型固定，调用者持有本会话的最新版本。每次 `apply` 执行实际写入。外部新快照用 `load`，丢失更新时先 `invalidate`。会话不缓存最终答案或证明。启用本实验入口时默认 `require_shortest=True`，上一轮 `IncrementalSession` 的默认值不变。

| 配置 | 做的工作 |
|---|---|
| `IncrementalSession(model, require_shortest=True)` | 基线 `backward`，维护输入和源索引，每次从目标反查 |
| `ReachabilitySession(model, "rebuild")` | 两端每次分别从头计算正向范围 |
| `"delta"` | 两端各自更新正向范围。反向范围每次重算 |
| `"plan_only"` 或 `"source_only"` | 只在一端增加正向分析，用于分离贡献 |
| `"auto"` | 每端先独立尝试短反查，超限再计算正向范围 |
| `"bounded"` | 同样的短反查，另建两份种子索引，正向预算每端最多 64 |

## 什么时候可以安全地排除动作？

给定有限对象、确定性动作、无条件效果和合取前提。将动作守卫视作额外前提，先规范化别名。把初态中的真事实放入集合。每次找到正前提已经包含在集合中、所有静态负前提均成立的实例，就加入它的正效果，直到集合不再变化。没有任何动作能写入的谓词才是静态的。允许动作删除的负条件可以被修复，因此在这个近似里不作排除依据。删除效果也不缩小这个集合。

对真实执行轨迹归纳，任何一步后为真的事实都包含在这个最小闭包中。因此，完整闭包缺失的正前提可以阻止实例进入反向追踪。闭包内的事实未必能同时成立。实际搜索和源验收仍保留删除、负条件、所有守卫和目标。装箱反例中，闭包允许同一资源被多次占用，任务仍然可能无解。

### 两端怎样分别计算和失效？

- [规划端](../src/rewrite/forward.py)按编译后的动作、正前提和静态负条件建立索引。给每个可增加的事实保存一份有限推导及其反向依赖。删除前提或使静态负条件失效时，先撤销所有依赖的推导，再用仍在初态的事实、其余入口和新增事实重新推导。先清除后补回，使没有外部入口的环不能靠自身存活。
- [源端](../src/core/reachable_source.py)另从原始动作、效果与守卫出发，使用[独立初态、类型和关系表](../src/core/indexed_source.py)。它记录已采用推导用到的正条件与静态负条件。当一次写入可能破坏已有推导时，就从当前源记录重算。否则由新事实及解除的阻断继续传播。它没有读取规划端保留的动作、推导或可达集合。
- [反向追踪](../src/rewrite/early.py)按正负需求选择写入者。[源侧投影](../src/core/support.py)独立追踪能添加或删除相关事实的所有可用写入者。未影响投影的真实步骤在投影中可以省略。对投影穷尽仍无解，才能支持源无解。正例先回放，再[检查严格更短的路径](../src/core/minimum.py)。较短的投影解须经完整回放，预算不足或回放失败均不授予最短证明。
- 两端共享已校验的模型版本、权威写入、规范化语义和若干底层工具。验证器没有单独获取现实世界状态。遗漏的外部写入、共同的模型错误或相同的语义误解均可能同时影响两端。

### 工作预算和回退

`auto` 和 `bounded` 每次先尝试 16 个完整规划候选和 32 次源构造检查。该端反查完成时直接使用其完整结果，清除过时的正向视图。若中途停止，部分结果作废，已花的检查仍计费。`probe_generated` 已含在 `generated` 中，`probe_checks` 和 `source_forward_checks` 已含在 `build_checks` 中。

`forward_limit` 默认为 40,000。源侧正向分析同时受剩余验证预算的三分之一限制。`bounded` 额外取与 64 的较小值。两份种子表仅索引初态中可以由动作增加的事实，其他初始条件仍在完整关系表中核对。索引的构造、更新和同步均计时。

`forward_mode` 与 `source_forward_mode` 各自记录 `backward`、`rebuild`、`delta`、`repeat` 或 `bypass`。最后一种表示未完成正向闭包，已丢弃该端部分结果并退回完整反查。仅 `bounded` 的正常测量允许发生这一情况。完整反查仍受总预算约束。上限限制的是计费点数，不能限制所有关系遍历、域排序、状态搜索、首次建表或总耗时。上限耗尽不能用作无解或最短证明。

旧版本、跳过中间版本和显式断流单列为[恢复流](../results/p2-reach/recovery.csv)。每块 4 次有效请求、3 次拒绝，包含 3 次重新建立正向范围。两轮总时间中位数 94.385 / 81.584 毫秒。首次载入、恢复和大范围真实激活都可能随总对象数增长。

## 如何复核数字？

三次计时分别使用 Linux x86-64 的 Python 3.12.16、哈希种子 0 和 Python 3.13.5、哈希种子 427。同一项实验的两套环境依次运行，计时未隔离操作系统调度和其他进程的影响。每批从构造会话开始，到最后一次 `plan` 返回结束。输入生成、独立离线检查和写盘另计。首块另开 `tracemalloc` 重跑，报告 Python 分配峰值，未测整个进程的常驻内存。运行顺序轮换和对象重命名用于检查敏感性，六个块不能代表六个独立领域。

[离线核对](../src/experiment/reach_audit.py)先枚举合法候选，再用未满足正前提计数计算全量闭包。千站点传递模型直接枚举所有未被阻断的边，避免构造稠密笛卡尔积。另核对规划切片、源侧事实与投影规则，分别用图距离或资源条件检查流式标签。后两次试验复核最终状态、长度、回放、证明和预算。允许跳过正向分析的请求不要求存在缓存的完整闭包。

### 只读复算

```bash
python3 scripts/analyze_reach.py results/p2-reach results/p2-reach/repeat313
python3 scripts/analyze_reach_switch.py results/p2-reach-switch results/p2-reach-switch/repeat313
python3 scripts/analyze_reach_budget.py results/p2-reach-budget results/p2-reach-budget/repeat313
python3 -m unittest discover -q
```

### 在新目录重新运行

```bash
set -e
for suffix in reach reach_switch reach_budget
do
    dir="results/pilot/$suffix"
    PYTHONHASHSEED=0 python3.12 "scripts/run_$suffix.py" --out "$dir/run312"
    PYTHONHASHSEED=427 python3.13 "scripts/run_$suffix.py" --out "$dir/run313"
    python3.12 "scripts/analyze_$suffix.py" "$dir/run312" "$dir/run313"
done
```

三个阶段按顺序增加功能。要复原当时的路径和计费，请使用相应提交。最终代码已复核主实验的离线记录。新机器上的计时和峰值可能变化。

| 阶段 | 方案与输入 | 实现和原始记录 |
|---|---|---|
| 正向与反向 | [89fbf30](https://github.com/YSystemLabs/lcos-r/commit/89fbf308b8cf24586fa92780a815332edebc92bd) | [实现](https://github.com/YSystemLabs/lcos-r/commit/ae61037d12ebce32fcc2babccbd6bd8b34173d95) · [数据](https://github.com/YSystemLabs/lcos-r/commit/59549892b7c51730c68226bec5f2cda07c0af9ee) |
| 按需试验 | [a2238f6](https://github.com/YSystemLabs/lcos-r/commit/a2238f64cab0611d44cb853f5823b32312eefa7c) | [实现与数据](https://github.com/YSystemLabs/lcos-r/commit/46f9518ce7b23d3b5e831dce8bd14fa492963558) |
| 正向限额 | [69cdbbf](https://github.com/YSystemLabs/lcos-r/commit/69cdbbf031b4809f26d79ed52aa56594020759cc) | [实现与数据](https://github.com/YSystemLabs/lcos-r/commit/8b1fd49d575c8b731ec1e548234526d9f0a07169) |
