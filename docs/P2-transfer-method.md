# 对象更名下的证明迁移 · 条件与复现

[实验判定](P2-transfer.md) · [事前提交](https://github.com/YSystemLabs/lcos-r/commit/b249043c891ae1f23bb4f6bd6927591b83c8c68f) · [计时代码](https://github.com/YSystemLabs/lcos-r/commit/c6eb99fb8a5567b90f82be19c49eef560362ef9b) · [主数据](https://github.com/YSystemLabs/lcos-r/commit/af1c9c0a54abf08bb71c5fc140cc45ee5baa14d8) · [补充实验](https://github.com/YSystemLabs/lcos-r/commit/89fa98730cdc74d6847b46fca2cadd247edc4628)

## 运行一个最小例子

在仓库根目录使用 Python 3.12 或 3.13。仅需标准库。

```python
from src.experiment.transfer_cases import stream
from src.rewrite.transfer import TransferPlanner

planner = TransferPlanner()
for v, model, tasks in stream("signal", "renamed", 197):
    planner.update(model)
    obs = planner.plan(tasks[0], max_depth=12)
    if v in (0, 1, 4, 5, 6):
        print(v, obs.result.status, obs.proof_status, obs.cache_hit, obs.result.plan)
    if v == 1:
        assert obs.cache_hit == "cross" and len(obs.transfer_map) == 7
    if v == 5:
        assert obs.result.status == "verified" and len(obs.result.plan) == 2
        assert not obs.cache_hit
```

版本 0 生成证明。版本 1 全部更名后，返回六个站点和一个控制对象之间的对应关系。版本 4 加入需要票据的动作，原证明失效并重新生成。版本 5 新增票据来源，找到两步计划并在原模型回放。版本 6 撤回票据来源，重新确认无解。

## 正确性条件

记旧任务为 $T=(O,I,G^+,G^-)$。令 $f$ 为从旧对象到新对象的双射，每个对象的声明类型相同，模型中固定的实体仍指向自身。将 $f$ 逐个作用到事实的参数上，保留谓词、参数次序和正负号。要求 $f(I)=I'$，$f(G^+)=(G')^+$，$f(G^-)=(G')^-$。实现对输入的显式初始文字也区分正负，分别核对初态和目标，忽略相同文字的重复及排列。任务显示名和预期答案不参与判断。这个条件可能保守拒绝一些语义等价的输入。

1. 先按[跨版规则](P2x-method.md)判断旧证明能否用于新模型下的旧任务。任何可能修改跟踪事实的动作或守卫变化都作废相应证明。类型层级、别名等全局声明变化整版作废。变更比较同时检查新旧写入者。
2. 在该新模型内，动作只引用有类型参数。对任意合法绑定 $b$，$f\circ b$ 仍是合法绑定，逆映射也成立。初始持有关系导出的可达与空手事实、别名展开、合取守卫及无条件增删效果都与替换可交换。状态不变量不依赖可更名对象的名称。因此一个任务中的合法轨迹可以逐步映射到另一个任务。
3. 设已验收的无解证书跟踪 $F$，其中列出的局部状态集合为 $Z$。初始投影、状态包含关系及动作转移与替换相容，故 $f(Z)$ 包含新初态在 $f(F)$ 上的投影、对保留转移封闭，并排除新目标。若新任务有解，沿逆映射就得到旧任务的解，与证明矛盾。

这是一个充分条件，依赖当前有限、确定性、类型化的符号语义。外部函数、按名字定义的特殊物理行为等不在覆盖范围内。模型内实体名出现在任务中时禁止改名。新增对象、同义谓词替换、类型放宽和局部对应均不由该条件保证。

## 两条实现路径

[TransferPlanner](../src/rewrite/transfer.py)复用 `VersionedPlanner("keep")` 的证据资格检查。每版仍完整重建规划索引。通过任务校验和规划后，只有主搜索穷尽才访问缓存。先尝试精确键。随后按对象的声明类型及其在初态和目标中出现的谓词、正负号和参数位置分组。相同局部特征只决定尝试哪些对应关系。每份完整候选都由[独立检查函数](../src/core/renaming.py)对原始键逐项核对，无论索引怎样排序，匹配结论都需要同一组条件。

[GuidedTransferPlanner](../src/rewrite/guided_transfer.py)用于补充实验。当分组内排列数的乘积大于 256 时，根据当前可立即判定的关系数量选择下一个对象。如果已全部赋值的关系不成立就回溯。找到完整映射后仍执行同一独立检查。

两者都限制为 32 个对象、256 个初始及目标文字、最多尝试 16 份缓存证据和 256 个完整映射。改进版另设 4,096 次部分赋值尝试上限。超过这些限额或没有匹配时，回到原有局部证明及完整验证流程。匹配限额与动作和状态检查预算分别计数，耗时全部计入总时间。搜索超限不能命中缓存。缓存未设容量上限，适用于单进程、顺序调用的研究实验。

运行时保留原证书及原始版本标识，通过当前版本的证据资格与已核对的双射进行推断。命中后不会给旧证书重新贴标，也不会按每次更名复制整个状态集合。`obs.transfer_map` 为旧对象到新对象的对应，精确键命中时为空。`obs.cache_hit` 区分跨版首次使用和同版使用。`proposals`、`partial_checks` 和 `match_limit` 分别记录完整映射、部分赋值和停止原因。

**额外审计。** [独立核对程序](../src/experiment/transfer_audit.py)按类型穷举小任务的排列，以不同于初筛的方式确定等价类。它还依据见证的逆映射取回原证书，实际替换每个字段，包括动作实例和全部局部状态。保留生成时的身份标记，用新任务的原始源解释器重建规则并复核语义义务。这个审计用的副本不进入运行时缓存。直接把原证书当成新版本签发的证书仍会失败。

## 从已提交的数据复算

```bash
python3 scripts/analyze_transfer.py results/p2-transfer results/p2-transfer/repeat313
python3 scripts/stress_transfer.py results/p2-transfer
python3 scripts/stress_transfer.py results/p2-transfer/repeat313
```

主脚本最后三个值应为 `True, True, True`，依次对应覆盖率、整批时间与保护负载。它们只适用于事前指定的两种基线。补充实验中的 `bound` 对照另列。

## 重新采集

按机器上的解释器路径替换命令，两个环境串行执行。耗时受运行环境影响。主实验历史实现及补充实验各自的提交见页首。默认项目入口保持原样。

```bash
python3 -m unittest discover -q
PYTHONHASHSEED=0 python3.12 scripts/run_transfer.py --out results/v2/t312
PYTHONHASHSEED=427 python3.13 scripts/run_transfer.py --out results/v2/t313
python3 scripts/analyze_transfer.py results/v2/t312 results/v2/t313
PYTHONHASHSEED=0 python3.12 scripts/stress_transfer.py --run --reuse --pairs results/v2/t312
PYTHONHASHSEED=427 python3.13 scripts/stress_transfer.py --run --reuse --pairs results/v2/t313
```

每块一个更名种子，三方案轮换六种顺序。每块、每个任务族从空会话开始。`flush`、`keep` 和 `transfer` 都使用相同的搜索、同版精确缓存、局部证明及源回放。主计时含首次模型准备和版本更新，排除任务生成、正确性断言和离线审计。深度 12，搜索与绑定上限各 50,000，验证上限 200,000。独立源核对可用 500 万次检查。对称性压力测试在同一版本先建立证据再更名，把搜索深度调到 40。测试的另一种图形让起终点孤立，其余点组成环。

| 数据文件 | 复核内容 |
|---|---|
| `audit.csv`、`examples.csv` | 六组种子汇总及第一组逐例记录。`possible` 为独立枚举允许的机会，`moved` 为实际使用双射的次数，`rechecked` 为额外复查操作数 |
| `graphs.csv`、`regression.csv`、`prior.csv` | 四节点全图、原 415 例和上轮两条更名流。固定起终点的四节点图只有中间两点可交换，可独立给出所有等价对 |
| `times.csv`、`peaks.csv`、`environment.csv` | 各块耗时、单独测量的 Python 分配峰值和解释器信息。时间单位毫秒。`match` 包含于 `verify`，后者包含于 `query`。峰值以字节计，不代表进程总驻留内存 |
| `symmetry.csv`、`ring_bound.csv` | 高对称性下的命中与跳过原因、相对完整遍历的计时。`warm` 为第二次请求，`total` 含初始化及两次请求。完整遍历对照按块交替先后顺序 |
| `bound.csv`、`repeated.csv` | 同一三任务族与预绑定完整遍历的事后对照，每版一轮或 2、4、8 轮，每轮重新更名 |

[主运行数据](../results/p2-transfer/) · [复跑数据](../results/p2-transfer/repeat313/) · [安全性测试](../tests/test_transfer.py) · [对称性测试](../tests/test_guided_transfer.py)
