# 增量接口、可信边界与复现

[实验结论](P2-incremental.md) · [主方案提交](https://github.com/YSystemLabs/lcos-r/commit/9ef8daddc6263486517e2a41af4eb74f8fd310af) · [主实验实现](https://github.com/YSystemLabs/lcos-r/commit/13e42c8841f865a7c7e24a7a3831b47997d84938) · [主实验数据](https://github.com/YSystemLabs/lcos-r/commit/8e1f60cdd9ba2bb55315f7ab33181f4397d112a8) · [补充方案](https://github.com/YSystemLabs/lcos-r/commit/34d7e9fa7e5fdc845d1314255f15b586fa5baa47) · [最短性实现和数据](https://github.com/YSystemLabs/lcos-r/commit/9f5b13a849910584fba5d290f16cba04f67b55c9)

## 最小示例

在仓库根目录执行。起初信号只能经 b 到达 d，但目标禁止经过 b。一次提交建立经 c 的替代路线。

```python
from src.core import SemanticSignature
from src.core.task_stream import StaleRevision
from src.experiment.p1_cases import atoms, case
from src.experiment.transfer_cases import _signal
from src.rewrite.incremental import IncrementalSession

model = SemanticSignature(S_t={"object": None})
_signal(model)
task = case("query", "", "a:site b:site c:site d:site",
            "seen a, link a b, link b d", "arrived d, !seen b", None)
solver = IncrementalSession(model, require_shortest=True)
first = solver.load(task)
assert solver.plan(first).result.status == "unsolvable"

second = solver.apply(first, add=atoms("link a c, link c d"))
obs = solver.plan(second)
assert obs.route == "delta" and obs.proof_status == "minimum_proved"
assert obs.result.plan == ("relay(a, c)", "relay(c, d)")

try:
    solver.plan(first)
except StaleRevision:
    pass
else:
    raise AssertionError("stale revision accepted")

third = solver.apply(second, remove=atoms("link c d"))
assert solver.plan(third).result.status == "unsolvable"
solver.invalidate()
current = solver.load(task, hint={})
assert solver.plan(current).route == "snapshot"
```

`case` 和 `_signal` 只用于组装示例。接口接收原有签名和任务格式，仅使用 `name`、`objects`、`init` 和 `goal`。不读取期望答案。默认 `mode="both"`，还可用 `"input"` 或 `"source"` 作单项对照。默认 `require_shortest=False`。上一轮的 `CompactSession` 和其他公开入口仍然可用。

## 哪个版本有权回答？

[任务存储](../src/core/task_stream.py)在进程内持有一份权威记录。对同一会话，加载、写入、规划和失效操作都由同一把锁串行执行。每次提交返回新的版本对象。仅本流当前对象能读写，数值相同的另一个对象也会被拒绝。这是本地版本一致性机制，不提供跨进程的消息鉴权。外部系统必须自行确定上游数据是否完整可信。

- `load(task, hint=None)` 读取并验证完整任务，忽略提示。对象增删、同名改类型用完整加载。模型变化需要新会话。重同步失败后原版本已失效。
- `apply(revision, add=(), remove=(), goal=None)` 直接对当前任务执行一次写操作。检查类型、记录存在性和重复条目。`goal` 给出时整体替换目标。一次事务的全部检查在提交前完成。普通提交被拒绝后，原任务未变。
- 仅在初态由正的基础谓词组成，且本次修改不涉及状态不变量或初态推导时，才直接更新事实表。存在初态别名、视图、显式负事实，或本次修改涉及持有、可达、手容量等约束时，重新校验完整候选任务并重建索引。
- `plan(revision)` 对当前版本重新搜索并验收。仅保留最近一笔差异。已准备的版本恰为直接前驱时应用该差异。若跳过中间查询则从当前权威快照重建。重复查询复用索引，但不复用答案。
- `invalidate()` 用于已知断流或权威性丢失。重新完整加载之前拒绝读写。若外部变化从未报告，也没有任何断流信号，进程内版本无法感知它。不要将第三方的差异提示直接当作实际写操作。

`route` 的 `snapshot`、`delta`、`gap`、`repeat` 分别代表完整装载、应用一笔变更、缺少可连续应用的变更而重建、同版重查。输入检查和索引同步失败不得留下可复用的半更新结果。发现错误计划、错误穷尽或经独立证明纠正了较差计划时，丢弃派生索引。下次从权威记录恢复。

## 如何保持规划与验证独立？

[规划侧](../src/rewrite/incremental.py)保留类型域、每个初始事实及静态正前提的列索引。收到新需求时重新反查当前的具体增删效果，按已绑定列寻找候选，完整检查其他列与重复变量。当前新增的静态关系也会立即成为候选。依赖闭包、可用动作和搜索状态全部重新计算。

[源侧](../src/core/indexed_source.py)从原始签名和权威记录单独构造解释器、类型域、初态和静态关系表。没有调用规划侧的连接器或使用搜索的绑定列表。模型与权威写入仍是共享前提。这种独立性用于发现规划侧错误，无法抵御同时损坏两个视图的底层数据错误。

**初始化与更新。** 全量建立时源解释器自行解析别名并推导初态。一次可增量应用的写入只改变基础原子，不能改变类型域、派生初态和约束。两侧各自将同一记录插入或删除于本地集合及对应索引。按连续提交次数归纳，各表与从头读取当前记录得到的表一致。不满足前提时回到完整路径。

**正例回放。** 源解释器重新解析计划中的动作名、实参和类型，独立选出目标及这些动作的全部前提、守卫和增删效果所涉及的事实，逐步检查可执行性及最终目标。由于选中计划的所有读写均在这个范围内，限制初态不改变该计划的验收。若模型含解释器额外检查的状态角色，保留完整回放。

**负例检查。** 源验证仍追踪相关事实的所有增删写入者。对于一个写入模板，选一项必要的静态正条件，枚举符合已经固定的位置的索引记录。如果有多个静态条件，选择较小的候选表。任何合法绑定一定出现于所选必要条件的记录中。其余形参仍完整枚举。重复变量、子类型、正负前提、守卫及其他静态条件均需满足原检查。没有静态正条件就按原方法枚举。每条检查的索引行和完整绑定各计一次预算。最后按[原源侧规则](../src/core/support.py)重新计算封闭状态集。无法证明时用剩余预算做完整源检查。

**可选最短性。** 设已回放候选长度为 $L$。源投影包含全部目标，以及能改变这些事实的动作和它们的前提，递归至不动点。任意合法源轨迹投影后，每一步要么由一条投影规则覆盖，要么不改变投影状态。删去后一类步骤，长度不会增加。放宽额外不变量可能带来虚假的短计划，但不会漏掉真实短计划。

[最短性检查器](../src/core/minimum.py)按层搜索独立源投影中严格小于 $L$ 的深度。若没有更短路径，则候选最短。若找到第一条较短路径，其长度给出真实最短长度的下界。再从完整权威任务回放，成功时同时取得这个长度的上界，所以可纠正原计划。回放失败返回 `uncertified`，预算耗尽返回 `verification_limit`。两种情况都不交付最短计划。单位代价、确定性和当前有限动作表示是必要前提。

## 结果字段与预算

- 有解且通过源验收返回 `verified`。启用最短性时另检查 `proof_status` 为 `minimum_proved` 或 `minimum_repaired`。后一种还保留 `primary_failure` 以标记首次遗漏。只有负例证据或完整源遍历支持时才返回 `unsolvable`。任何限制都不能当成无解。
- 主计时的 `total` 从创建会话前计到第十三次返回。`cold` 包含首次创建、加载和规划。`hot` 是剩下十二次的平均。`writes` 是写入耗时，`prepare` 还包含查询时同步索引。各阶段取值不能重复相加。`build` 和 `proof` 分别为构造和验证转移的检查计数。首块的 `peak_bytes` 来自单独的 `tracemalloc` 测量。
- 公开 `plan` 沿用原预算，默认深度 8。实验显式使用深度 14，实例和搜索各 50,000，验证 200,000，规划的选择及搜索期限为 30 秒。验证按检查计数约束。外层加载、更新和验证都计入整批时间。该期限不等于外层端到端的硬实时保证。

## 复算与复跑

只读复算和单元测试。

```bash
python3 scripts/analyze_incremental.py results/p2-incremental results/p2-incremental/repeat313
python3 scripts/analyze_minimum.py results/p2-minimum results/p2-minimum/repeat313
python3 -m unittest discover -q
```

在新的输出目录依次重跑，不覆盖已提交的数据。

```bash
PYTHONHASHSEED=0 python3.12 scripts/run_incremental.py --out results/pilot/inc312
PYTHONHASHSEED=427 python3.13 scripts/run_incremental.py --out results/pilot/inc313
python3 scripts/analyze_incremental.py results/pilot/inc312 results/pilot/inc313
PYTHONHASHSEED=0 python3.12 scripts/run_minimum.py --out results/pilot/min312
PYTHONHASHSEED=427 python3.13 scripts/run_minimum.py --out results/pilot/min313
python3 scripts/analyze_minimum.py results/pilot/min312 results/pilot/min313
PYTHONHASHSEED=0 python3.12 scripts/check_incremental_boundary.py --out results/pilot/inc312
PYTHONHASHSEED=427 python3.13 scripts/check_incremental_boundary.py --out results/pilot/inc313
```

原始五组数据对应主实验实现提交，后续补充了可选最短性验收和发现错误后丢弃索引的保护。两个环境同时改变了 Python 版本与哈希种子，不能将时间差单独归因于版本。计时采用合成任务，尚未测量网络传输、跨进程存储、并行吞吐或真实机器人的消息完整性。
