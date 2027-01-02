# LCOS-R 实验证据索引

[项目首页](../README.md) · [研究动机](../thinking-philosophy.md) · [理论](../tech-note-0v3.md) · [架构](architecture.md) · [路线图](../ROADMAP.md)

这里按研究问题整理证据。阶段报告保留当时的决策和测量环境。所有结论都限于给定的离散符号模型和已测负载。

## 1. 为什么调整研究方向？

| 问题 | 证据 | 现行判断 |
|---|---|---|
| 精确定义能否提前编译？ | [P0](P0.md) 在 51 个五域任务上得到相同的回放结果和搜索计数，另有[手写小世界](../tests/test_world.py)检查动作许可和后继 | 支持受限的可逆编译与有限回归，不推断任意任务等价 |
| 活跃定义更少，搜索就更省吗？ | [P0 记录](../results/p0-regression.json)中活跃定义 118 降至 112，另存 6 个公开视图。跨域每组都检查 3,496 次绑定 | 计数下降本身不足以说明搜索收益 |
| 每次扩展都应进行全局重写吗？ | [P1 配对结果](../results/p1/summary.json)中 `global/demand` 为 1.1997，`full/demand` 为 1.2284 | 这一负载未达到默认启用条件。把全局重写作为可单独比较的优化 |
| 同类对象多时能否减少搜索？ | [P1 换序检查](../results/p1/sensitivity.csv)中，目标对象已优先的通电任务加入 24 个干扰物后，绑定检查从 759 降至 15 | 具体绑定的选择有条件地有用，必须控制搜索顺序 |

P1 中 `demand` 是按需加载，`global` 还做全局重写，`full` 再加对象级裁剪。**增加 20.0% 对应单加全局重写，增加 22.8% 对应完整组合。** 两者都是增长序列的配对累计时间。完整组合在 20 对中没有一次更快。若固定五域模型服务 710 次请求，完整组合的比值为 1.0713。[P1 报告](P1.md)分别列出各阶段耗时。

## 2. P1.5 的三个问题

[事前提交](https://github.com/YSystemLabs/lcos-r/commit/fb372095c82dd649819daa9b70a1a5a3c82111d2)固定了任务、策略和判定标准。以下两列分别为 CPython 3.12.16、种子 0 的[主运行](../results/p15/summary.json)，以及 CPython 3.13.5、种子 427 的[复跑](../results/p15/repeat313/summary.json)。表内数值为耗时比，1 表示两组相同。先在同一计时块内相除，再取中位数。

| 对照及计时范围 | 主运行 | 复跑 | 事先约定的判断 |
|---|---:|---:|---|
| A · 新 32 例 `auto/indexed`，不含初始化 | 0.21558 | 0.19877 | 均低于 0.90 |
| A · 同一负载 `auto/always` | 1.01544 | 1.02183 | 均在较快固定策略的 1.05 倍以内 |
| B · 原 71 例 `snapshot/p1`，含初始化 | 0.20626 | 0.18560 | 均低于 0.80，搜索计数相同 |
| C · 仅加无关动作，最大规模与最小规模的有解请求 | 1.09510 | 1.57001 | 一次超过 1.20 |
| C · 同一条件的无解请求 | 8.00599 | 7.40524 | 两次均超过 1.20 |
| C · 同一条件的初始化及 15 次请求 | 9.52805 | 9.35955 | 整体稳定未通过 |

### A　系统能否自动选择任务相关的部分？

能在给定谓词和动作上反查依赖，并按固定规则决定是否进一步筛选具体对象。在[新增 32 例](../results/p15/cases.csv)中有 16 例触发了裁剪。自动策略通过了候选标准。它相比仅用索引节省的 78.4% 和 80.1% 包含裁剪本身的贡献。相比每次都裁剪，自动决策反而慢了 1.5% 和 2.2%。在原 71 例上，主运行的自动策略又比仅用索引慢了 2.1%。现有数据不足以给所有负载指定同一个优胜策略。

### B　能否复用已经验证过的结构？

在同一版本内可以。原 71 例两组每批均检查 4,449 次绑定。版本复用同时减少重复签名检查、序列化和参考数据准备，计入初始化后分别节省 79.4% 和 81.4%。[计时数据](../results/p15/paired.csv)没有分离三项各自的贡献。每次都重新检查场景，并独立回放或确认无解。没有验证跨版本部分复用。

### C　相同任务的成本能否随知识增长保持稳定？

**搜索工作量在无关增长组保持稳定，系统总成本未通过。** [增长实验](../results/p15/growth.csv)把动作模板从 36 增至 396。固定四个一至两步的有解任务和一个负例，各执行三轮。

| `indexed` 每批累计工作量 | 起点 | 扩展后只写无关记录 | 扩展后也能供电 |
|---|---:|---:|---:|
| 选择器访问的动作模板次数 | 120 | 120 | 5,520 |
| BFS 绑定检查次数 | 87 | 87 | 7,647 |

只改变新增动作的第二个效果，供电就可能成为其用途之一。相关组的有解耗时分别升至原来的 17.42 和 17.08 倍。两个条件下的新增动作都通过[可调用性检查](../results/p15/probes.csv)。无关组的单次版本初始化耗时也分别升至 13.90 和 15.27 倍，不能把索引准备视为免费。

### 事后诊断单独解读

- [旁侧设备反例](../results/p15/negative_control.csv)加入 12 个无助于目标的记录动作。规划器仍做 4 次检查，源 DFS 需要 212,992 次。默认 20 万次上限触发 `verification_limit`，只把验证预算提高到 100 万次后确认无解。此例已知，后续只能用作回归或诊断。
- [计时诊断](../results/p15/profiles/)发现短批均值受垃圾回收影响。更长的请求序列同时更改了记录方式，后段有解耗时增幅约为 5.9% 至 9.1%。该测量不替代原判定，也不能单独确定差异成因。

## 3. 证据有多大？

P0 的 51 例已包含在 P1 的 71 例中。P1.5 另有 32 例用于策略选择。两批共 103 个不同的任务实例，多个实例来自同一个模板。24 种领域顺序下的 [23,750 次检查](../results/p15/orders.csv)来自各阶段已可表达的原任务在五种策略上的重复执行。不能把这些次数当作独立样本量。增长条件、动作探针和故障注入另计。

这批数据测量指定规划器在人工负载上的行为。计时依赖机器、解释器和样本构成。跨阶段的策略、排序和计时范围有差异，不将 P1 和 P1.5 的毫秒数直接相除。

## 4. 只读复算

在仓库根目录运行以下命令。它从 CSV 重建汇总，与提交的 JSON 逐项比较，不覆盖实验记录，也不重新采集计时。

```bash
python3 -B - <<'PY'
import json
from pathlib import Path
from scripts.analyze_p1 import analyze as p1
from scripts.analyze_p15 import analyze as p15

for name, analyze in (("p1", p1), ("p15", p15), ("p15/repeat313", p15)):
    folder = Path("results") / name
    report = analyze(folder)
    saved = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert json.loads(json.dumps(report)) == saved, name
    print(name, report.get("gates", report.get("meets_default_gate")))
PY
```

P1 会打印 `False`，含义是完整重写没有达到默认启用条件。P1.5 会分别显示候选裁剪、同版复用、有解、无解和整体成本的判定。核对失败会抛出错误。重新采集实验见 [P1 方法](P1-method.md)和 [P1.5 方法](P1.5-method.md)。

## 5. P2 首项的判定

[事前方案](P2-protocol.md)要求无关增长组两次都至少节省 20%，各有 5/6 个或更多计时块更快。主运行与复跑在该组分别节省 91.3% 和 91.7%，均为 6/6。原负载零新增动作时没有稳定满足额外成本最多 10% 的要求，维持显式选择。这个收益集中在无关状态组合多的样例。

[更强的完整验证对照](../results/p2/prebound.csv)提前绑定全部源动作时，局部方案在相关扩展组反而更慢。新增的八个超限负例均由[提高上限的独立遍历](../results/p2/full_recheck.csv)复核。覆盖改善不用于计算速度比。[实验报告](P2.md) · [复算说明](P2-method.md) · [原始记录](../results/p2/)

## 6. P2 续验的判定

[事前判据](P2x-protocol.md)要求整批时间至少节省 10%，两轮各至少 5/6 块更快。自动选择达到混合任务门槛，但静态条件缺失时两轮都慢超过 10%。每版六次请求的跨版复用通过主要门槛和另外两种请求量的保护条件。对象更名的补充实验表明，收益依赖任务复现和被保留证明的重建成本。[完整记录](P2x.md) · [复算与兼容性](P2x-method.md)

## 7. P2 对象更名与证明迁移

[事前实验](P2-transfer-protocol.md)用独立全排列和手写版本变化表判断复用资格。两轮覆盖率、主计时及保护条件均通过。复测旧任务全更名反例，验证检查从 12,772 降至 3,980。额外对照显示预绑定完整遍历在小任务低重复率时仍有优势。[实验结果](P2-transfer.md) · [成立条件与复算](P2-transfer-method.md)

## 8. P2 局部结构上的证明迁移

[事前实验](P2-local-transfer-protocol.md)将迁移本身的收益与缩小验证范围的收益分开。两轮命中率均为 108/108。复用相对预绑定完整遍历通过耗时门槛，相对重做局部证明没有通过。另在 256 种新增站点连接中核实所有答案，额外改变装箱证明的难度。[实验结论](P2-local-transfer.md) · [复现](P2-local-transfer-method.md)

## 9. P2 提前筛选与搜索状态

[主实验](P2-early-protocol.md)在 1,000 对象时将具体目标反查与静态关系连接比较。两轮的时间比中位数在站点为 0.6646 和 0.6837，在装箱为 1.0004 和 1.0046。仅站点达到预设门槛。固定 8 个相关对象时两族都保持候选数不变，整次调用的成本仍随规模上升。

[补充实验](P2-state-protocol.md)保持动作与验证不变，缩小搜索状态。装箱时间比为 0.4052 和 0.3900，去掉无关电量之后变成 0.9897 和 1.0112。两轮分别对 4,911 个用例核对计划和搜索、验证计数。详见[实验结论](P2-early.md)及[复算入口](P2-early-method.md)。

```bash
python3 scripts/analyze_early.py results/p2-early results/p2-early/repeat313
python3 scripts/analyze_state.py results/p2-state results/p2-state/repeat313
```

## 10. P2 增量任务与最短性

[主实验](P2-incremental-protocol.md)在两个任务族、三种规模上比较五种方案。每轮 780 个正常版本和 260 个背景对照，每种方案使用相同的版本，属于配对测量。1,000 对象时，联合方案对上一轮完整准备及每次重建同样索引的两个对照都通过。另计恢复与首次建表成本。单次新增跨界边即可使后续成本随依赖范围增长。

[最短性补充实验](P2-minimum-protocol.md)源于故意遗漏捷径后回放仍能通过的反例。启用额外证明后，每轮纠正 65 个遗漏捷径的案例，192 个原计划最短的案例保持不变。另检查 4,511 个正常案例。各集合与此前的旧例和图测试有重叠。[结论](P2-incremental.md) · [复现](P2-incremental-method.md)

```bash
python3 scripts/analyze_incremental.py results/p2-incremental results/p2-incremental/repeat313
python3 scripts/analyze_minimum.py results/p2-minimum results/p2-minimum/repeat313
```

## 11. P2 正向可达性与独立验证

[主实验](P2-reach-protocol.md)每轮离线核对 5,709 个版本，含 936 个流式任务。逐次核对完整正向闭包、规划动作与源侧投影。1,000 站点无信号长链接入目标时，从 998 个动作和 998 条源规则降到各 7 项。正向增量维护相对反查、相对逐次重算的两项整批门槛均通过。额外模拟漏掉初始信号和遗漏捷径，两种错误均被纠正。

[按需试验](P2-reach-switch-protocol.md)每轮 468 个流式版本，另测 4,773 个历史、小图和动态守卫版本。[限额试验](P2-reach-budget-protocol.md)每轮 780 个流式版本，另测同一组 4,773 例。后两次均由上一次的反例触发。延续使用的模型和输入结构不能当作独立领域验证。限额试验在两个规模的 17 个候选上通过门槛，却在大量孤立信号上错过裁剪，耗时为按需方案的 8.2 至 8.7 倍。[结果表与判定](P2-reach.md) · [程序与原始记录](P2-reach-method.md)

```bash
python3 scripts/analyze_reach.py results/p2-reach results/p2-reach/repeat313
python3 scripts/analyze_reach_switch.py results/p2-reach-switch results/p2-reach-switch/repeat313
python3 scripts/analyze_reach_budget.py results/p2-reach-budget results/p2-reach-budget/repeat313
```

## 12. P2 初始事实的局部触发判断

[主实验](P2-trigger-protocol.md)每个环境含 9 种任务流、10 个配对块、每块 13 次请求，五组共享相同的 1,170 个版本。另有 4,773 个历史与控制版本和包含它们的 4,799 个正向核对版本。规划索引故障造成的错误无解、合法却非最短的计划均被源端纠正。修正组合键查找后，单独归档[两套复跑记录](../results/p2-trigger/)并维持原判据。64 个孤立信号的任务整批较旧限额节省约 89%，较按需节省约 9%。

[末端试验](P2-terminal-protocol.md)每个环境 702 个计时版本，另做 16,640 次图结构核对，含重复图。在 32 个起点汇合时，13 次请求均未能在限额内完成正向判断。补充计时与修正后的主实验复跑分开解读。[结论与反例](P2-trigger.md) · [修正和复现](P2-trigger-method.md) · [末端记录](../results/p2-terminal/)

```bash
python3 scripts/analyze_trigger.py results/p2-trigger results/p2-trigger/repeat313
python3 scripts/analyze_terminal.py results/p2-terminal results/p2-terminal/repeat313
python3 scripts/confirm_trigger.py results/p2-trigger/confirm312.csv results/p2-trigger/confirm313.csv
```

## 13. 版本沿革

| 版本 | 资料 | 阅读范围 |
|---|---|---|
| v0.1 历史工作 | [原始提交](https://github.com/YSystemLabs/lcos-r/tree/4c54d883d6c47dbba5242b02656caefbc2b42769) · [旧技术笔记](../tech-note-0v1.md) · [Phase 1](../ROADMAP-phase1.md) · [Phase 2](../ROADMAP-phase2.md) | 研究动机与早期设计。旧实验存在类型、守卫和对照知识不一致的问题 |
| P0 | [a64dbb3](https://github.com/YSystemLabs/lcos-r/commit/a64dbb340b13cf9ab07f9f4728c9924343479016) | 修订源语义，建立可恢复编译、独立回放与负例验收 |
| P1 | [e4fb71e](https://github.com/YSystemLabs/lcos-r/commit/e4fb71e142842d561bf7d9a942b75adb7deb7294) | 拆开全局重写、按需加载和对象裁剪的成本 |
| P1.5 | [7f08a48](https://github.com/YSystemLabs/lcos-r/commit/7f08a48c897031912efe415fcdc5593049a90ab8) | 检验自动选择、版本复用和知识增长 |
| P2 首项 | [方案与生成器](https://github.com/YSystemLabs/lcos-r/commit/ee3d7001ec0e7c550475645c7b3a0c5f035b8cb2) | 局部无解证明与源模型独立核对 |
| P2 续验 | [方案与生成器](https://github.com/YSystemLabs/lcos-r/commit/1bf04a030a2305f899f6b1c4c3d8e238b745652b) | 预绑定完整对照、策略选择和跨版证明延续 |
| P2 结构迁移 | [方案与生成器](https://github.com/YSystemLabs/lcos-r/commit/b249043c891ae1f23bb4f6bd6927591b83c8c68f) | 对象替换的无解证明、独立复查与高对称性压力测试 |
| P2 局部迁移 | [方案与生成器](https://github.com/YSystemLabs/lcos-r/commit/440f3cc6f8b81e813721eeb45fc1cfcd1fa56033) | 允许任务对象集改变，分别测量依赖识别与迁移贡献 |
| P2 提前筛选 | [主实验](https://github.com/YSystemLabs/lcos-r/commit/53204bb62cec47a1d01393473cf4cafdf658627b) · [补充实验](https://github.com/YSystemLabs/lcos-r/commit/419056c84410616faa58d6a6ab0b44a815d3462f) | 分离稀疏输入、静态连接、具体目标反查和搜索状态大小的影响 |
| P2 增量任务 | [主实验](https://github.com/YSystemLabs/lcos-r/commit/9ef8daddc6263486517e2a41af4eb74f8fd310af) · [最短性](https://github.com/YSystemLabs/lcos-r/commit/34d7e9fa7e5fdc845d1314255f15b586fa5baa47) | 受控更新、独立源索引、恢复与遗漏捷径的反例 |
| P2 正向可达性 | [主实验](https://github.com/YSystemLabs/lcos-r/commit/89fbf308b8cf24586fa92780a815332edebc92bd) · [按需](https://github.com/YSystemLabs/lcos-r/commit/a2238f64cab0611d44cb853f5823b32312eefa7c) · [限额](https://github.com/YSystemLabs/lcos-r/commit/69cdbbf031b4809f26d79ed52aa56594020759cc) | 无信号旁链、环路撤销、两端独立停止与多信号反例 |
| P2 局部触发 | [触发索引协议](https://github.com/YSystemLabs/lcos-r/commit/60c8484103a22792f75554aa4a61f6ca2206524c) · [末端协议](https://github.com/YSystemLabs/lcos-r/commit/44bb62ee825e9501ebe13947da82cee1897ab6f2) · [修正后复跑](https://github.com/YSystemLabs/lcos-r/commit/37f10a6c1888ae4b808305f982e5c1c37358397a) | 孤立信号、静态组合键、局部重查及多起点汇合 |

旧[一阶段报告](../results/phase1_analysis.md)、[二阶段报告](../results/phase2_analysis.md)、[手工优化数据](../data/manual_opt/)和[早期导出样例](../data/pddl_test/)保留供追溯。模型、任务和验收方式均已调整，早期成功率和显著性统计不作为当前结论的证据。若要追溯当时的实验脚本，请使用原始提交。P2 的进度以[现行路线图](../ROADMAP.md)为准。
