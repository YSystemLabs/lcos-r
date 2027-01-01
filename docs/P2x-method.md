# P2 续验方法与复现

[结论](P2x.md) · [事前规则](P2x-protocol.md) · [任务生成器](../src/experiment/p2x_cases.py) · [实现快照](https://github.com/YSystemLabs/lcos-r/commit/b0d281a38ac7794cd3dfa62bc1bc5ddd44885afe) · [数据提交](https://github.com/YSystemLabs/lcos-r/commit/ca0c2913732b6b510d9a6ad785b1adba5e583cb8)

## 最小例子

在仓库根目录用 Python 3.12 或 3.13 运行。两项实验分别启用。

```python
from src.experiment.p2x_cases import routing, versions
from src.rewrite.routing import RoutingSession
from src.rewrite.versioned import VersionedPlanner

model, tasks = routing("dispatch", "free", 8)
obs = RoutingSession(model, "auto").plan(tasks[0], max_depth=12)
assert (obs.result.status, obs.route, obs.omitted) == ("unsolvable", "local", 8)

planner = VersionedPlanner("keep")
for i, (edit, model, tasks) in enumerate(versions(0)):
    change = planner.update(model)
    obs = planner.plan(tasks[4])
    if i in (12, 13, 15):
        print(i, edit, change.dropped, obs.result.status, obs.result.plan)
```

小例子只查询一个目标，作废数量与整条六目标实验流不同。`update` 成功后才切换版本。新模型不合法时抛出异常，旧会话仍有效，调用方必须处理异常。各实例供单用户顺序调用，没有磁盘持久化、并发协调或容量上限。

## A · 选择器与完整源遍历

[选择器](../src/rewrite/routing.py)只在主搜索返回 `exhausted` 时运行。从对象的类型及祖先求各类型域大小，按动作参数位置相乘并跨动作求和，再减去 `generated`。这里用过滤前的绑定数。差值只是估计值，不用于证明动作可以省略。低估或高估会改变耗时，也可能改变有限预算下的完成率。

[完整遍历](../src/core/prebound.py)用原始动作、别名和守卫生成所有类型合法的增删规则，不使用搜索侧筛选。先计一次每个绑定的生成成本，再计每个展开状态上检查每个绑定的成本。只有可能改变位置、手容量或其他状态不变量的效果需要再次检查不变量。以后若扩展 `Interpreter._invariants`，必须同步维护这份谓词集合。该实现与证书检查器共用源规则生成逻辑，因此另以[原始解释器](../src/core/reference.py)逐状态重新实例化动作核对。

`bound` 自己完整遍历。`local` 使用[原有的构造、检查和回退](P2-method.md)。`auto` 仅选择其一。预算不足返回未知，失败后映射重试仍扣除已用预算。有解只经源回放。每次请求重新选择，A 中不使用答案缓存。

## B · 为什么有些结论可以延续？

设原证明跟踪事实集 $F$，其状态集合 $Z$ 已经通过[独立核对](P2-method.md)。缓存键包含原任务的对象及类型、初始文字和目标文字。文字保留参数次序和正负号。任务显示名、文字排列顺序和手写答案不参与匹配。键匹配仍要先通过新版本任务校验和搜索。只在主搜索穷尽后，才允许使用当前版本认可的证据。缓存命中无需新建证明，证据来自曾经通过独立核验的结果。正例、超限、回退和检查失败都不会写入缓存。

[版本更新](../src/rewrite/versioned.py)使用前后两个经验证的私有模型。任一动作增加、删除、参数或内容修改，或守卫内容、适用对象变化，都把相关动作旧版和新版的全部增删效果纳入影响集合 $D$。先归一化别名，再按谓词名保守匹配。任意其他模型字段变化，包括类型、谓词、视图、查询定义或别名，整版作废。模型更新不接受外部指定的变更列表。

若任务相同、全局字段不变且 $D$ 与 $F$ 涉及的谓词不相交，则初始投影、目标与类型域不变。所有能改变 $F$ 的源动作及其前提和守卫也不变。其余步骤在 $F$ 上保持原状。因此原来的 $Z$ 仍包含投影初态、对转移封闭并排除目标。沿连续版本逐步应用此条件即可延续已核对结论。按谓词匹配可能多作废一些证明。若将来引入条件效果、隐式触发器或依赖外部状态的规则，需重新论证这个条件。

旧证书保留生成时的版本标识。直接把旧证书交给新会话的普通检查器，仍会因版本不符而拒绝。延续只在进程内部进行，版本间由经过验证的变更条件衔接。独立审计取出原始证书，保留其来源标识，在新模型的独立解释器上重查全部语义义务，计时中不做这次额外审计。

有符号写入索引使用另一条更新规则。[索引](../src/rewrite/locality.py)比较两版实际解析出的规划动作，删除旧效果对应的写入者，加入新写入者并更新前提。负守卫引起的互补效果变化也计入。未变化的条目可以共享。全局字段变化直接重建。索引核对按谓词、符号、写入者集合和动作前提与完整重建结果比较。搜索侧索引不能替代证明的源模型依赖检查。

## 复算与重新采集

读取已提交数据，不改变仓库内容。

```bash
python3 scripts/analyze_p2x.py results/p2x results/p2x/repeat313
python3 scripts/control_p2x.py results/p2x
python3 scripts/control_p2x.py results/p2x/repeat313
```

主判定输出依次为 A 整批通过、A 全部分组保护通过、B 总判定通过。当前结果为 `True, False, True`。如需复现当时的计时代码，可使用本页开头链接的实现快照。后续的外部兼容导出未纳入计时。重采样时按本机解释器路径替换命令，串行运行，原始计时不保证逐次一致。

```bash
python3 -m unittest discover -q
PYTHONHASHSEED=0 python3.12 scripts/run_p2x.py --out results/v2/x312
PYTHONHASHSEED=427 python3.13 scripts/run_p2x.py --out results/v2/x313
python3 scripts/analyze_p2x.py results/v2/x312 results/v2/x313
PYTHONHASHSEED=0 python3.12 scripts/control_p2x.py --run results/v2/x312
PYTHONHASHSEED=427 python3.13 scripts/control_p2x.py --run results/v2/x313
```

[主实验](../src/experiment/p2x.py)在[正确性审计](../src/experiment/p2x_audit.py)通过后运行。每一单元轮换三个实现的 6 种顺序。A 每格只创建一次模型会话，轮换四个任务的先后。B 每块每条流重置，按版本顺序测量首次创建、全部更新和请求。数据构造、离线审核、标签断言和输出不计时。独立源核对上限为 500 万次，实际新增负例最多用到 105,336 次。正例用原始源模型回放。三组相同的手写标签、搜索轨迹与预算要求在审计阶段逐例核对。新负例在主验证预算内全部完成。

### 原始数据字段

同一结构用于[主运行](../results/p2x/)和[复跑](../results/p2x/repeat313/)。时间为毫秒，`block`、`slot`、`version`、`job` 和 `lane` 从 0 起。检查量为次数，不能换算成等比例时间。`verify` 已包含在请求中，`diff`、`index` 已包含在初始化中。

| 文件 | 内容 |
|---|---|
| `environment.csv`、`prior.csv` | 运行环境和 415 例回归。`source` 为原始解释器检查数 |
| `cases.csv`、`history.csv` | A 的状态、步数、两种验证成本、自动去向。B 的逐版本变更、查询前失效、命中、独立复查和首次计算成本。`shadow_checks` 汇总两个复用组的额外核对 |
| `route_dispatch.csv`、`route_valve.csv`、`route_grip.csv` | 每格含初始化的 `total`，另记 `choice`、`fallback`、四个任务的单次请求时间等 |
| `updates.csv` | `width` 为额外标记数，`load` 为每版请求数。`carried` 为逐版延续量之和，`cross` 为后续版本首次命中，`same` 为该版再次命中。`dropped` 包含保守作废 |
| `memory.csv` | 单独使用 tracemalloc 测搬取任务 8 站点与每版 6 次请求的 Python 分配峰值，单位为字节，不代表整个进程驻留内存 |
| `control_prior.csv`、`control_churn.csv`、`control_peaks.csv` | 事后压力测试。`even` 或 `odd` 表示仅对偶数或奇数编号的目标更换任务对象名。`fixed` 保持对象名，`all` 全部更换 |

### 外部解析兼容性

安装与 [P0](P0.md) 相同的 Pyperplan 解析模块后，可额外运行以下命令。标准库实验无需此依赖。

```bash
python3 scripts/check_pddl_external.py
python3 scripts/check_pddl_external.py --p2x
```

仓库支持带否定目标的任务。外部解析模块在这类目标上把 `not` 当作谓词名。使用 `src.core.pddl_generator.generate_strips_pair(model, task)` 可同时导出配套的领域和问题，按本次目标加入互补事实，并在动作中同步维护。两份文件须成对使用。外部解析器只检查能否读入。另以本仓库完整 BFS 对该导出对做穷尽或最短长度检查，有解再回到原模型回放。这是单独的兼容性检查，使用深度 32 和 500 万次搜索检查上限，不计入 A、B 的预算或收益。
