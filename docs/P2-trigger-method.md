# 局部判断的接口、正确性条件和复现

[实验结论](P2-trigger.md) · [输入与独立验证](P2-incremental-method.md) · [上轮正向分析](P2-reach-method.md)

## 运行一次接通与断开

在仓库根目录执行。任务开始时有 193 个信号。只有主链的信号可以继续传递，但那条链经过禁用站点。第一条新边使另一个信号获得通路。

```python
from src.experiment.trigger_cases import pulse
from src.experiment.reach_cases import BUDGETS
from src.rewrite.reachability import ReachabilitySession

model, frames = pulse(1201, 6823, 192)
s = ReachabilitySession(model, "trigger")
for i, frame in enumerate(frames):
    token = s.apply(token, **frame.update) if i else s.load(frame.task)
    o = s.plan(token, **BUDGETS)
    assert not o.primary_failure
    assert o.result.status == frame.expected()["expected_status"]
    assert len(o.result.plan) == (frame.length or 0)
    if i:
        assert max(o.trigger_reviewed, o.source_trigger_reviewed) <= 1
    print(frame.label, o.starts, o.source_starts, o.result.status, len(o.result.plan))
```

[会话](../src/rewrite/reachability.py)保留旧版本接口和旧策略。`trigger` 按变更维护，`rescan` 每个新版本重扫所有种子，`terminal` 在受限语义下再查一步。三种入口均继承基础限额方案，默认要求最短性。`apply` 完成权威写入，两端在该版本第一次 `plan` 前同步，所以计时必须覆盖两次调用。相同版本再次查询不更新索引，仍重新求解和验证。跨版本漏读、外部新快照或写入类型不适合增量处理时重建。已知断流后必须重新加载。

## 起点判定

种子指初态中为真、且谓词存在正写入者的事实。只有能产生正效果的动作需要参与正向推导。对每个种子谓词，枚举它在这些动作的正前提和正守卫中出现的全部位置。两端分别编译。

1. 从静态正条件中寻找能绑定该种子全部参数的关系行。仅检查同时能由行绑定、且能从变更行反查到完整种子的其他静态条件。相同参数必须取同一个对象，类型必须允许，别名先规范化。任何动作能写入的条件都不能作为静态阻断。
2. 如果某个位置无法安全筛选，或者可能匹配的索引列超过 16 行，就保留种子。能够绑定完整元组时直接查表。没有覆盖完整组合键的点查询时，多变量种子保守保留。若某个位置找到合法的静态组合，也保留种子。只有每个位置都能排除，才不从它开始传播。
3. [规划端](../src/rewrite/trigger_index.py)从编译动作预先记录参数位置和反查列。[源端](../src/core/source_triggers.py)从原始声明和守卫重新匹配，可以选相同变量集上更短的索引列。更新时各自对已经提交的批次提取受影响的种子，去重后读取最终状态。新种子、被删除的种子和静态关系行推导出的种子都在范围内。两端计算可以有不同的保守余量。
4. 留在集合外的初始事实仍在各自的完整初态中。查询正前提时检查完整初态或已推导事实。新建静态边、解除静态阻断也会触发对应动作。其他动态条件后来变真时同样触发。删除旧支撑的撤销和源侧重算沿用上一轮实现。

**覆盖性。** 如果某个实例在放宽删除和动态负条件后确实可以触发，它的每项静态条件必然通过。只要某个初始前提需要为这个实例启动传播，它在这个位置就不可能被排除。没有可增加正前提的动作仍独立启动。按有限推导的长度归纳，可以得到与全量正向闭包相同的逻辑事实集合。集合表示要把完整初始种子与已推导事实取并集。最终搜索和独立验证始终保留原动作的消耗、负条件和守卫。

**每次更新的范围。** 单变量种子从用于判定的同一列取得变更键。多变量点查询由变更行确定完整键。无参数条件影响相应的零元种子。若一个键涉及多个动作位置，需要逐一核对。16 行上限作用于每个可检查位置。它不限制单次写入数、谓词消费者数量、首次建表、后续推导、搜索或验收的总时间。

## 只看一步的受限末端判断

两端独立识别仅含一个传播动作的模型。该动作只有一个正效果，沿静态二元关系把同一一元谓词从不同的起点变量传给终点变量。没有删除效果和动态负条件。额外静态条件只会使合法边更少。任一端不能识别时，该端使用原触发判定。

若一个初始信号的所有候选后继都没有出边，且都不出现在当前正负目标中，它们不能成为任何可用动作的正前提，也无法改变目标。跳过从该信号出发的正向推导，仅可能遗漏与当前目标无关的末端事实。因此该模式不提供完整的可达事实列表。反向选择仍检查写入者，来源信号仍然为真。终点被列为新目标或获得第一条出边后，先前依据已经改变。只要该端先前省略了末端，新版本就重新评估其正向范围。同一版本可复用。检查的每条后继行都消耗正向预算。未完成时丢弃部分结果，退回原反查。

## 计数与成本

| 字段 | 含义 |
|---|---|
| `starts`、`source_starts` | 静态筛选后有机会启动的初始信号数，尚未扣除末端尝试 |
| `trigger_reviewed`、`source_trigger_reviewed` | 本次输入维护重新判定的不同种子数，含删除的键 |
| `trigger_rows`、`source_trigger_rows` | 候选行检查或直接查询次数。空列查找、模型匹配等成本另体现在时间中 |
| `trigger_overflow`、`source_trigger_overflow` | 因超过单位置 16 行而保留的次数 |
| `trigger_ms`、`source_trigger_ms` | 输入索引的维护时间，已计入 `prepare_ms` 和总时间 |
| `terminal_rows`、`source_terminal_rows` | 已计入各自 64 次正向上限的末端检查行数 |
| `terminal_skips`、`source_terminal_skips` | 尝试中识别的末端起点数。发生 `bypass` 后不得用这次尝试裁剪 |

维护起点索引与维护原始关系列表同属输入准备，按实际时间和独立操作量报告。正向推导次数另计，其中源侧仍占用验证预算。分配峰值用 `tracemalloc` 另测首块，未测整个进程的常驻内存。所有计时均在 Linux x86-64 上完成。测试用例共享模型与生成规则，执行顺序和重命名不足以代表跨领域泛化。

## 审计与修正记录

[主核对程序](../src/experiment/trigger_audit.py)比较完整初态、两端的集合和各自重建结果，并用图距离、能量移动距离、资源条件或独立手工预期检查答案。小模型核对临时关闭短反查并调高正向检查上限，确保真的执行筛选，计时仍遵守原预算。全量核对按独立枚举和计数得到闭包，逐项对照动作及源投影。[末端核对](../scripts/audit_terminal.py)另外检查被省略的事实必须没有出边且不属于目标，比较动作与规则，保留 64 次上限。连续更新不一定走到省略路径，因此还单独用完整重载覆盖该分支。

**计时后的两项复查。**

- 当两个变量已经完全确定时，旧实现曾按单列候选数判断是否超过 16 行。不相关的第 17 行会让重扫变得保守，增量更新却可能没有触及相应组合键。重复参数的非对角行同样可能影响列长度。两例的最终答案一致，内部选择存在差异。[修正](https://github.com/YSystemLabs/lcos-r/commit/253e6de46da7b140a0bac333aefb742d4e008c9c)改用完整元组点查询，部分绑定时统一读取列和反查列，无法精确定位时保守保留。[回归测试](../tests/test_trigger_index.py)覆盖加入和撤回。
- 修正后保留正式计时，另用相同的十个块重跑五组。3.12 的 `many / backward / 6947` 批次内，各次调用之间有 0.3276 毫秒未落入单次计时。原读数检查把批次与分项差值固定限制在 0.1 毫秒，误拒这条记录。整批时钟包含循环和调用间隔。复算现核对单次时间能否重建首次与后续均值，报告额外间隔，完整保留实测总时间。没有删改原始计时，也没有修改性能门槛。该记录属于反查组。

## 只读复算

```bash
python3 scripts/analyze_trigger.py results/p2-trigger results/p2-trigger/repeat313
python3 scripts/analyze_terminal.py results/p2-terminal results/p2-terminal/repeat313
python3 scripts/confirm_trigger.py results/p2-trigger/confirm312.csv results/p2-trigger/confirm313.csv
python3 -m unittest discover -q
```

## 在独立目录重跑

```bash
set -e
for tag in 312 313
do
    if [ "$tag" = 312 ]; then
        python=python3.12
        export PYTHONHASHSEED=0
    else
        python=python3.13
        export PYTHONHASHSEED=427
    fi
    for job in trigger terminal
    do
        out="results/pilot/$job-$tag"
        "$python" "scripts/run_$job.py" --out "$out"
        "$python" "scripts/audit_$job.py" --out "$out"
    done
    "$python" scripts/confirm_trigger.py --archive-from "results/pilot/trigger-$tag" "results/pilot/confirm$tag.csv"
done
python3 scripts/analyze_trigger.py results/pilot/trigger-312 results/pilot/trigger-313
python3 scripts/analyze_terminal.py results/pilot/terminal-312 results/pilot/terminal-313
```

| 阶段 | 事前输入 | 实现 | 测量 |
|---|---|---|---|
| 触发索引 | [60c8484](https://github.com/YSystemLabs/lcos-r/commit/60c8484103a22792f75554aa4a61f6ca2206524c) | [aa2b1b1](https://github.com/YSystemLabs/lcos-r/commit/aa2b1b1f1124b3254f46fdeb5119ad69f3eb39ea) | [a61752c](https://github.com/YSystemLabs/lcos-r/commit/a61752c2d8ed045f7364b03e83c1a5158f0dc06c) |
| 末端判断 | [44bb62e](https://github.com/YSystemLabs/lcos-r/commit/44bb62ee825e9501ebe13947da82cee1897ab6f2) | [8380d8b](https://github.com/YSystemLabs/lcos-r/commit/8380d8b7b405600745f243de26f504bbea736e6d) | [325a461](https://github.com/YSystemLabs/lcos-r/commit/325a461f4716a97e90981d3006f63613afd58a3c) |

原始计时属于表中各自的代码版本。[修正后的五组复跑](https://github.com/YSystemLabs/lcos-r/commit/37f10a6c1888ae4b808305f982e5c1c37358397a)保留每个块的批次与首次时间、后续均值和回退数。末端试验的时间仍是首次测量结果，修正后另重跑了两套离线核对。
