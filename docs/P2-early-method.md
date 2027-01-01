# P2 提前筛选与搜索状态投影的实现条件

[结果](P2-early.md) · [主实验方案](https://github.com/YSystemLabs/lcos-r/commit/53204bb62cec47a1d01393473cf4cafdf658627b) · [主实验实现](https://github.com/YSystemLabs/lcos-r/commit/c2ae4a83472bee959da1b8a1b5893a6da4296e22) · [主实验记录](https://github.com/YSystemLabs/lcos-r/commit/9ffaae10ea61bd7d15d2fffc29515c9840e0d9b7) · [补充方案](https://github.com/YSystemLabs/lcos-r/commit/419056c84410616faa58d6a6ab0b44a815d3462f) · [补充实现和记录](https://github.com/YSystemLabs/lcos-r/commit/765cf4e65406bc2c14d65793fd6e2681a38d83cf)

## 可运行示例

在仓库根目录使用 Python 3.12 或 3.13。

```python
from src.experiment.early_cases import LIMITS, workload
from src.rewrite.early import CompactSession, EarlySession

model, tasks = workload("signal", 1000, 1373)
for solver in (EarlySession(model, "join"), EarlySession(model), CompactSession(model)):
    for task in tasks:
        o = solver.plan(task, **LIMITS)
        print(o.result.status, len(o.result.plan), o.generated, o.kept,
              o.initial_facts, o.search_facts, o.build_checks, o.primary_failure)
```

三组均应依次得到无解、7 步、无解、7 步、2 步。首项的静态连接保留 997 条动作，提前反查保留 7 条。最后一组还把传入搜索的初始事实数从 998 缩到 8。`EarlySession(model, "product")` 可复现枚举对照，本例会碰到实例预算。每次只复制任务名、对象、初态和目标。会话只服务一个私有模型版本，修改原模型后应创建新会话。

## 实例化之前能排除什么？

[规划侧](../src/rewrite/early.py)从已校验的规划域出发，将导出器引入的 `absent_` 前提还原为负条件，去掉辅助效果，保留原谓词的全部增删效果。在源标识符中这个前缀被保留。闭世界的初态不显式存储假项。每个动作同时维护原命题和互补命题，因而在无冲突的增删语义下，这个还原可按步骤归纳。外部 PDDL 导出接口不变。

三个新方案先按正负谓词选取动作模板。判断永久静态条件时，写入者取自**整个模型**，包括别名、视图和所有增删效果。只要某个谓词有任何写入者，就不能凭当前缺少一条事实或存在一个阻碍来排除动作。

1. 将正负目标放进待查集合。对正需求查找增加该事实的效果，对负需求查找删除它的效果。按实参位置匹配，检查重复变量、子类型和参数类型收窄。一个效果可以固定部分或全部形参。
2. 在每个静态正前提的初始关系中找匹配行，按已经固定的位置为本次任务建索引。匹配多个前提时传递同一个赋值。将仍未绑定的形参按完整类型域展开，例如没有出现在效果里的备用工具。永久为假的负条件在绑定完成后过滤。
3. 对每个保留实例追踪全部正负前提和守卫，包括初态已经满足的条件。一个实例被多个效果命中时只处理一次。需求不再增加后按动作名和实参排序。静态连接对照使用同一连接器，但从选中的全部模板开始，不带来自具体效果的实参限制。

对于任意能建立所需文字且通过静态检查的完整绑定，它的效果一定能与该文字匹配。它满足的每个静态正条件在当前关系中都有对应行，其余参数也一定在类型域内。因此上述步骤会枚举到它。反过来，每个保留的绑定都能建立某个需求，且通过相同的静态检查。按需求扩展的轮次归纳，可得到先全量生成再做[带符号裁剪](../src/rewrite/pass3_object_pruning.py)的同一组绑定。不同方案都可能提前触及预算，以上论证只适用于完成的选择过程。

[技术笔记第 3 节](../tech-note-0v3.md)列出了由此保持最短长度的假设。源模型若还包含只由解释器检查的状态不变量，单靠实例选择不能宣称对任意模型最优。一次合法回放只能证明该计划可执行。最短长度在本次任务上用另行构造的参照检查。

## 何时能安全缩小每个搜索状态？

仅对已选动作集合 $K$ 和当前目标 $G$ 考虑。记 $F$ 为去掉正负号后的目标事实和所有保留动作读写事实的并集，含守卫和负条件。传给搜索器的初态为 $I\cap F$。对任意保留动作 $a$，前提在 $s$ 与 $s\cap F$ 中真值相同，且

$$
((s\setminus Del_a)\cup Add_a)\cap F = ((s\cap F)\setminus Del_a)\cup Add_a.
$$

所有可达状态在 $F$ 之外保持初始值，故投影在**同一初态和同一批保留动作**生成的可达状态上是一一对应。目标判断、队列去重及顺序相同。只要预算没有提前终止，搜索会访问对应的状态并返回同一条计划。这里的论证只比较搜索状态表示，不扩大上一步的动作裁剪适用范围。

[源解释器](../src/core/reference.py)始终得到完整任务。有解就逐步回放。若搜索穷尽，[独立的局部验证器](../src/core/support.py)从源模型另行追踪所有相关增删效果，并枚举未固定的参数，不使用规划侧的筛选结果。局部验证不能确定时，使用剩余验证预算做完整遍历。发现错误穷尽或拒绝回放时，用完整初态和未裁剪的映射路径重试并保留第一次失败。预算耗尽属于未知。

## 记录与核验

| 字段 | 计量范围 |
|---|---|
| `generated`、`kept`、`objects` | 已计入实例预算的完整候选、最终动作和这些动作的不同实参数。未完成选择时不把部分列表视为可搜索结果 |
| `probes` | 连接时实际比较的静态关系行。建表、扫描输入和无匹配的索引查询另耗时间，不能用它估算全部工作 |
| `bindings`、`expanded` | BFS 检查的动作次数及展开状态数 |
| `build`、`proof`、`dfs` | 源侧验证时的绑定检查、投影转移检查、完整遍历检查。正例回放时间也计入 `verify` |
| `init`、`retained` | 补充实验每批第一项的完整初态、传给搜索的初态大小。耗时和搜索计数覆盖整批 |
| `total`、`setup`、`prepare`、`select`、`bfs`、`verify` | 单位毫秒。总时间从创建会话之前计到末项返回，包含状态投影等额外开销。各阶段分别取中位数后不宜相加 |
| `peak_bytes` | 首块单独用 `tracemalloc` 测得的批内峰值，包含会话创建，排除预生成的任务数据 |

[非计时审计](../src/experiment/early_audit.py)在旧任务、图和装箱上直接从源模型生成全部类型合法绑定，检查永久条件后用旧算法产生参照。1,000 站点按当前未阻断边构造完整传递实例。另用有向图最短距离独立检查站点答案，装箱根据适配且有电的非故障钥匙数、六个不能跳过的准备步骤和完成条件检查。负目标禁用站点的规则仅在这个信号只能增加的任务族成立。

[实例化测试](../tests/test_early.py)覆盖可修复的负守卫、可创建的正前提、多个静态条件、子类型、重复变量、零元命题、恢复已破坏的初始条件及错误穷尽注入。[投影测试](../tests/test_compact.py)保留没有写入者的目标、效果中的事实及回退使用的完整初态。

## 复算与重跑

只读复核已提交数据。

```bash
python3 scripts/analyze_early.py results/p2-early results/p2-early/repeat313
python3 scripts/analyze_state.py results/p2-state results/p2-state/repeat313
python3 -m unittest discover -q
```

要独立测量，依次运行以下命令。主实验的原始测量对应上方主实验实现提交。补充提交增加了默认返回原初态的搜索入口及两个事实计数器。在最新版本运行两套命令可复测当前实现。六个块用于配对比较，不承诺复现精确毫秒数。

```bash
PYTHONHASHSEED=0 python3.12 scripts/run_early.py --out results/pilot/early312
PYTHONHASHSEED=427 python3.13 scripts/run_early.py --out results/pilot/early313
python3 scripts/analyze_early.py results/pilot/early312 results/pilot/early313
PYTHONHASHSEED=0 python3.12 scripts/run_state.py --out results/pilot/state312
PYTHONHASHSEED=427 python3.13 scripts/run_state.py --out results/pilot/state313
python3 scripts/analyze_state.py results/pilot/state312 results/pilot/state313
```

各方案在同一块内使用相同的输入，每个方案重新创建会话。两轮同时改变了 Python 版本和哈希种子，可检验方向是否一致，不能分离两者各自贡献。实验复用同版模型的谓词索引，每个任务单独建立事实关系索引和验证证据。
