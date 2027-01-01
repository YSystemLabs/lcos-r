# LCOS-R · 参考语义驱动的机器人语义重写

## P1.5 验证

**已验证模型的复用收益最稳定。** 在原 71 例上，两个 Python 版本含初始化的总耗时分别下降 79.4% 和 81.4%。新 32 例中，自动选择对象裁剪接近每次裁剪的表现。动作数从 36 增至 396 时，无关知识没有增加索引方案的搜索工作量，但初始化和确认无解的成本仍明显增长。保留现有默认行为，新方案通过 `LocalSession` 显式选择。

[完整结论](docs/P1.5.md) · [事前方案](docs/P1.5-protocol.md) · [实现与复现](docs/P1.5-method.md) · [原始数据](results/p15/)

```bash
PYTHONHASHSEED=0 python3 scripts/run_p15.py --out results/v2/repeat15
python3 scripts/analyze_p15.py --out results/v2/repeat15
```

## P1 验证

**P1 结论**　完整重写通过了 24 种领域顺序的正确性检查。在 20 对增长序列计时中，完整重写相对按需加载的配对耗时中位数增加 22.8%。默认启用的条件未满足。对象级裁剪在同类对象密集时有收益，可以独立使用。保留 P0 默认行为，P1 五组按需显式选择。

[实验结论](docs/P1.md) · [测试方案](docs/P1-protocol.md) · [原始数据](results/p1/) · [实现与复现](docs/P1-method.md)

下面的命令重跑全部对照与独立的内存测量，结果写入单独目录。只想复算已提交的汇总可直接运行 `python3 scripts/analyze_p1.py`。

```bash
PYTHONHASHSEED=0 python3 scripts/run_p1.py --out results/v2/repeat
python3 scripts/analyze_p1.py --out results/v2/repeat
```

## P0 基线

**P0 结论**　给定五域符号模型，系统能把显式定义编译为带类型限制的视图，保留查询接口，按源模型独立回放计划，在检验失败时回滚。现有样例中，两组导出的规划问题相同，搜索工作量也相同。重写是否带来额外的系统级收益，仍待检验。

[设计与验收记录](docs/P0.md) · [逐项结果](results/p0-regression.json) · [有限世界规格](tests/test_world.py) · [重写引擎](src/rewrite/engine.py)

## 一条先前会误判的计划

沙拉已准备好，放在台面上。只有托盘允许上菜。旧计划直接在台面上调用 `serve`，现在会因参数类型错误而被拒绝。存在托盘时，新计划为

```text
grasp(salad_1, counter_1, robot)
place(salad_1, tray_1, robot)
serve(salad_1, tray_1, robot)
```

抓取从台面删除旧位置，放置后释放手。缺少托盘，或者缺少 `cooked` 且没有烹饪动作时，当前有限模型下无解。

## P0 回归结果

导出时解释定义的 Expand-Only 与预先重写的 Expand+Rewrite 使用同一份知识、外部任务和搜索预算。S4 包含家居、零售、工业、餐饮、办公。每个任务模板在每个条件下运行一次。

| S4 指标 | Expand-Only | Expand+Rewrite |
|---|---:|---:|
| 单域回放通过 | 21/21 | 21/21 |
| 跨域回放通过 | 23/30 | 23/30 |
| 跨域确认无解且符合预期 | 7/30 | 7/30 |
| 跨域动作绑定检查次数 | 3,496 | 3,496 |
| 跨域展开状态数 | 160 | 160 |
| 活跃定义计数 | 118 | 112 |
| 另存的公开视图 | 0 | 6 |
| PDDL 域文件字节数 | 11,016 | 11,016 |

活跃定义只计谓词、动作、约束和独立规则体。6 个视图仍占用空间。Pass 2 在这批数据中保留了全部 12 个规则头及 12 个规则体。Pass 3 暂停。标准与宽松预算的跨域结果一致。这里仅统计正式搜索，包含回放与重写的端到端收益未评估。

## P0 复现

核心流程使用 Python 3.10+ 标准库。在仓库根目录运行

```bash
python3 scripts/build_signatures.py
python3 -m unittest discover -v
python3 scripts/p0_report.py
```

- `scripts/p0_report.py` 重跑两个回归集并刷新 `results/p0-regression.json`。逐次计划、耗时和可恢复的模型快照位于忽略提交的 `results/v2/`。
- `scripts/run_experiment.py` 和 `scripts/run_phase2.py` 分别运行单域和跨域回归。`scripts/analyze_results.py` 和 `scripts/analyze_phase2.py` 打印对应汇总。
- `scripts/test_pddl.py` 导出 10 个家居问题并回放。另装 Pyperplan 后，可用 `scripts/check_pddl_external.py` 检查外部解析兼容性。
- 业务入口为 `Reference.capture(source, task)` 与 `plan_checked(reference, candidate)`。原始 BFS 的 `solved` 只表示找到了候选计划。

## 研究边界和历史

这是人工构造的有限、离散、单手机器人任务集，分类参考 [AgiBot World](https://huggingface.co/agibot-world)。构建过程直接读取代码中的声明。未从机器人轨迹自动学习语义，未进行物理执行。

[旧技术笔记](tech-note-0v1.md)、[一阶段报告](results/phase1_analysis.md)、[二阶段报告](results/phase2_analysis.md)、`data/manual_opt/` 和 `data/pddl_test/` 保留供追溯。旧版有类型错配、未执行的约束和不安全的删除。初始事实、动作签名和两组共享的领域知识均已调整，旧版的成功率与显著性估计不用于当前结论。旧脚本和图表可从[原提交](https://github.com/YSystemLabs/lcos-r/tree/4c54d883d6c47dbba5242b02656caefbc2b42769)复现。

Research prototype. Not for production use.
