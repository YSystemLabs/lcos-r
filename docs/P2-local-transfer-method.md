# 局部证明迁移的成立条件与复现

[结论](P2-local-transfer.md) · [事前提交](https://github.com/YSystemLabs/lcos-r/commit/440f3cc6f8b81e813721eeb45fc1cfcd1fa56033) · [实现快照](https://github.com/YSystemLabs/lcos-r/commit/a3380d6492ff1d662352897f386db654d358e3ff) · [数据提交](https://github.com/YSystemLabs/lcos-r/commit/259a99f53734dd3a4b132487434c54bb038ae796)

## 可运行示例

```python
from src.experiment.partial_cases import workload
from src.rewrite.partial_transfer import PartialTransferPlanner

model, tasks = workload("signal", 100, 311)
planner = PartialTransferPlanner()
planner.update(model)
for t in tasks:
    obs = planner.plan(t, max_depth=14)
    print(len(t["objects"]), obs.result.status, obs.scope_objects,
          obs.proof_status, len(obs.transfer_map), len(obs.result.plan))
```

第一项有 10 个对象，使用其中 8 个建立证据。第二、三项各有 100 个对象，核对新对象后使用 8 个对象之间的对应。第四项找到 7 步计划。将 `PartialTransferPlanner()` 换成 `PartialTransferPlanner(reuse=False)` 即按相同规则重算每次局部证明。示例显式采用事前的深度 14，低深度上限可能返回未知。证据不能绕过搜索预算。

## 核心推论

设当前任务有初态 $I$ 和正负合取目标 $G$。用 $F$ 表示具体的有参数事实集，用 $\pi_F(s)=s\cap F$ 表示状态在该集合上的投影。证明对象集包括 $F$ 中的参数以及保留下来的动作绑定的所有实参。任务的其余对象无需建立对应，但在确定 $F$ 时都要纳入考虑。

### 1. 从新任务的完整源模型提取依赖

[源模型验证器](../src/core/support.py)独立于搜索器的选择索引。先取得所有增删效果可能写入的谓词，展开别名及视图，纳入动作守卫。初始持有关系所隐含的可达与空手事实由源解释器产生。

1. 把正负目标涉及的全部事实放进 $F$。从每个事实反查所有添加或删除它的源动作模板。
2. 把效果参数与具体事实逐位匹配。同一形参重复出现时，实参必须相同。对尚未固定的参数枚举**当前任务**里所有类型合法的对象，包括子类型和未出现在效果里的工具、凭证等。
3. 只在某个前提或守卫永久不满足时排除这个绑定。这里使用的保守标准是该谓词没有任何源动作能改写，且该正或负条件在初态为假。不能用暂时不可执行或原任务中还没有这个对象作为排除理由。
4. 保留其余绑定，把它们的前提与守卫加入 $F$，重复至不再增加。最后才将每条规则的全部增删效果投影到 $F$。同一个动作有多个效果时，后发现的依赖可能使其中另一个效果也有用。

因此每一步真实许可的转移要么保持 $F$ 不变，要么由已保留的规则覆盖。规则所有启用条件都能在 $F$ 上判断。局部遍历允许额外的违反状态不变量的状态，这种放宽不会排除合法轨迹。如果局部目标可达，就不能以这条路径证明无解。

### 2. 生成证据或检查旧证据

第一次使用时，验证器从投影初态出发遍历局部转移，得到包含初态、对规则封闭且排除目标的集合 $Z$。此处直接从源声明计算转移，独立于规划器的候选动作和搜索轨迹。只有完整走完并排除目标才保存证据。

对新任务，先按上面的规则独立提取 $F'$ 和局部转移。只有找到局部对象间的双射 $f$ 且满足下列条件，才接受旧证据。

- 精确声明类型不变，模型实体名保持自身。$f(F)=F'$，初态在对应事实上的真值逐项相等。
- 正负目标分别相等，谓词名与参数位置一致。这里比较源模型规范化后的事实。
- 投影转移规则集合在映射下完全相等。逐条核对动作名、参数列表、正负条件和在最终事实集上的全部增删效果。即使动作名字相同，条件或效果不同也不能通过。

任意合法新轨迹在 $F'$ 上的投影都留在 $f(Z)$ 内。初始投影在其中。忽略的步骤不改变投影，保留的步骤有对应旧规则，由封闭性可得新后继也在其中。由于目标只涉及投影内的事实，$f(Z)$ 排除目标。这一归纳只需要局部规则覆盖，既不需要两边全部对象等量，也不要求能够反向恢复完整的真实轨迹。

上述推论仅针对有类型的有限对象、合取前提与守卫、确定性无条件增删效果。它不覆盖隐式外部写入、随机行为、连续物理过程或近似关系。当前实现要求局部规则一一对应，可能拒绝某些实际仍可复用的证据。

### 3. 实现边界

[实验入口](../src/rewrite/partial_transfer.py)在每次成功更新后持有私有模型副本。跨版时按[旧版规则](P2x-method.md)保守作废证据。即使证据被保留，每次查询仍需在新任务上重新提取局部范围、核对规则。模型不合法时原会话保持不变。缓存按单进程顺序使用，不支持外部证书输入，没有容量淘汰。

只有主搜索穷尽才尝试这一检查。局部提取及状态遍历共用剩余验证额度的一半，局部目标可达或验证额度不足时，用余下额度回退至完整源验证。候选筛选及匹配计入时间，另沿用最多 32 个局部对象、256 个局部标签、16 份候选证据、256 份完整映射、4,096 次部分赋值的上限。这里的 32 限制的是参与证明的对象数。超过匹配预算只会放弃复用，仍可重新证明。现有默认验证路径不变。

[离线审计](../src/experiment/partial_audit.py)不读取提取器的写入索引。它先生成当前模型的**全部**类型合法动作绑定，独立判断永久阻塞和投影写入，再与证据逐项比较。映射后还要逐状态检查目标排除与所有投影后继，另用原始解释器对新负例做完整遍历。对有解情况，把正常回放和强制错误穷尽分开检查，防止回放成功掩盖误复用。

## 复算与重新采集

从仓库根目录读取已提交数据，不修改原文件。

```bash
python3 scripts/analyze_partial_transfer.py results/p2-local-transfer results/p2-local-transfer/repeat313
python3 scripts/partial_cost.py results/p2-local-transfer
python3 scripts/partial_cost.py results/p2-local-transfer/repeat313
```

主脚本会依次给出覆盖率、复用相对重建、复用相对完整遍历和分组保护条件。当前为 `True, False, True, True`。判定规则见[事前方案](P2-local-transfer-protocol.md)。

独立重采样使用标准库，按本机环境替换解释器路径。两个环境依次运行，不同时计时。运行时间会随机器和负载变化。

```bash
python3 -m unittest discover -q
PYTHONHASHSEED=0 python3.12 scripts/run_partial_transfer.py --out results/v2/local312
PYTHONHASHSEED=427 python3.13 scripts/run_partial_transfer.py --out results/v2/local313
python3 scripts/analyze_partial_transfer.py results/v2/local312 results/v2/local313
PYTHONHASHSEED=0 python3.12 scripts/partial_cost.py --run results/v2/local312
PYTHONHASHSEED=427 python3.13 scripts/partial_cost.py --run results/v2/local313
```

主实验每个环境 6 个块，每块轮换三种实现，每个任务族和规模从空会话开始。深度上限 14，搜索与实例各 50,000 次，验证 200,000 次，完整源诊断最多 500 万次。按同一块中的整批总时长取比值，再跨块取中位数。数据生成、额外断言和离线核对不计入主时间。补充实验交替两种实现的执行顺序，只测无解任务，每个宽度另以首个种子核实完整源结果。

| 文件 | 记录 |
|---|---|
| `trials.csv` | 每组四个主请求和额外的 `near`、`shrink`。`oracle` 为原始源遍历检查量，`shadow` 为额外证书复查次数。`forced` 记录故障注入的判定 |
| `attachments.csv` | 全部连接组合。掩码低四位代表旧站点到新站点，高四位代表新站点到旧站点 |
| `times.csv` | 毫秒。`total` 包含初始化与全部四次请求，`support_ms`、`match` 和 `closure` 都已包含在 `verify` 中。`support` 为候选绑定检查次数，`steps` 为投影转移检查次数 |
| `peaks.csv`、`environment.csv` | 首个种子用 tracemalloc 另测的 Python 分配峰值，单位字节，以及解释器环境 |
| `regression.csv`、`cost.csv` | 旧任务回归与装箱难度补充试验。补充试验的 `full` 是单独检查 100 对象扩展时的状态，不把超限耗时当作可比较的完成时间 |

[主运行](../results/p2-local-transfer/) · [复跑](../results/p2-local-transfer/repeat313/) · [针对性测试](../tests/test_partial_transfer.py)
