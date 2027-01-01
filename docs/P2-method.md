# P2 实现与复现 · 对局部状态集合做独立检查

[实验判定](P2.md) · [事前方案](P2-protocol.md) · [理论](../tech-note-0v3.md) · [架构](architecture.md)

## 运行一个例子

在仓库根目录用 Python 3.12 或 3.13 运行。仅使用标准库。

```python
from src.experiment.p2_cases import workload
from src.rewrite.proof import ProofSession

model, tasks = workload("permit", 14)
session = ProofSession(model)
negative = session.plan(tasks[0])
assert negative.result.status == "unsolvable"
assert negative.proof_status == "certified"
assert (negative.build_checks, negative.proof_checks, negative.dfs_checks) == (20, 20, 0)
positive = session.plan(tasks[2])
assert positive.result.status == "verified" and not positive.proof_status
print(positive.result.plan)
```

应用方只需显式选择 `ProofSession(model)`。它继承 `LocalSession(model, "indexed")`，复用相同的输入校验、搜索和有解回放。一个会话对应一个私有模型版本。证明按请求构造，既不存储任务答案，也不跨版本复用。

## 一份证明如何成立？

记 $F$ 为本次要跟踪的具体事实集合，$s$ 为源状态，投影为 $\alpha(s)=s\cap F$。$Z$ 是证明中列出的局部状态集合。证明针对一个固定的模型、对象表、初态和正负目标。

[构造器](../src/rewrite/proof.py)从完整的已解析规划域重新枚举有类型的动作绑定，不把搜索阶段过滤后的列表当作全部动作。它将负守卫的互补事实还原为否定条件，检查相应的初始取值和增删配对。从目标涉及的事实出发，反查所有会添加**或删除**这些事实的动作，再加入其前提和守卫涉及的事实，直到没有新依赖。这样可以保守地多保留动作。最后枚举局部可达状态，交出事实集、保留动作和状态集。

[检查器](../src/core/local_proof.py)不读取规划器的索引、规划域、搜索轨迹或转移函数。它使用[源解释器](../src/core/reference.py)提供的原始声明、类型域、别名解释和初态，独立核对以下条件。

1. 会话标记、对象类型表、初态和正负目标匹配。目标事实属于 $F$，且 $\alpha(I)\in Z$。
2. 从全部源动作模板按类型重新枚举绑定。每个可能改变 $F$ 的动作都必须保留，所有前提与守卫都能在 $F$ 上判断。核对动作名、参数顺序、前提、守卫和完整效果，不能仅核对动作数。
3. 对每个 $z\in Z$，按源动作逐一检查。前提满足时，先删除再添加的后继投影也必须属于 $Z$。所有 $z$ 均不满足原目标。

**为什么足够？** 源初态的投影已在 $Z$ 中。假设某个合法源状态的投影在 $Z$ 中。若下一步未被保留，该步不改变 $F$ 中的任何事实，投影保持不变。若保留了该步，真实许可意味着投影中的全部前提成立。按源效果计算的投影后继也在 $Z$ 中。归纳可知，所有合法源轨迹的投影都留在 $Z$ 中。由于目标只涉及 $F$，而 $Z$ 排除了目标，源模型无解。

局部转移不借助手容量、位置互斥等额外不变量排除路径。放宽这些限制可能加入额外状态，令某些证明无法成立，但不会删去合法路径。若局部模型出现可达目标，仍要交回完整源验证。这里假定原模型和任务通过现有校验，使用有限对象、二值事实、合取条件、确定性无条件增删效果。不能直接推广到带条件效果、随机转移、时间或外部过程的系统。

## 结果、失败与预算

[验收入口](../src/rewrite/planner.py)在搜索报告穷尽时才启用证明。`verified` 始终需要源回放。搜索超限直接保留原状态。`unsolvable` 可以通过两种证据获得。

- `proof_status == "certified"` 表示局部独立检查通过。
- 构造或检查失败时保留 `proof_status`，例如 `missing_successor`、`wrong_bindings`、`proof_budget` 或 `relaxed_goal`。只有完整源 DFS 最终穷尽才返回无解。若 DFS 找到解，记录 `false_negative` 并进入常规恢复。若验证次数耗尽，返回 `verification_limit`。

总验证预算为 $V$。证明生成和检查合计最多花 $\lfloor V/2\rfloor$ 次。两边均将每个枚举的类型合法绑定和每个局部状态上的动作检查计为一次。已花的次数从完整验证可用额度中扣除。后续重试也扣除先前用过的额度。此计数与搜索器的 `bindings` 分开。它没有计入每个集合操作或对象复制的成本，所以必须同时测量经过时间和内存。

## 复现主结果

```bash
python3 -m unittest discover -q
PYTHONHASHSEED=0 python3 scripts/run_p2.py --out results/v2/proof312
python3 scripts/analyze_p2.py --out results/v2/proof312
PYTHONHASHSEED=427 python3.13 scripts/run_p2.py --out results/v2/proof313
python3.13 scripts/analyze_p2.py --out results/v2/proof313
```

将解释器命令替换成本机相应版本的路径。可用 `--part check`、`stress`、`paired` 或 `memory` 拆分主运行。每次使用新的输出目录。以下是单列的事后检查，在重新分析前生成可选数据。

```bash
PYTHONHASHSEED=0 python3 scripts/diagnose_p2.py --out results/v2/proof312
PYTHONHASHSEED=0 python3 scripts/control_p2.py --out results/v2/proof312
PYTHONHASHSEED=427 python3.13 scripts/control_p2.py --out results/v2/proof313
python3 scripts/analyze_p2.py --out results/v2/proof312
python3.13 scripts/analyze_p2.py --out results/v2/proof313
```

只读复算已提交的两份汇总，无需重新计时。

```bash
python3 -B - <<'PY'
from pathlib import Path
import json
from scripts.analyze_p2 import analyze, compact

for root in (Path("results/p2"), Path("results/p2/repeat313")):
    result = compact(analyze(root))
    assert json.loads(json.dumps(result)) == json.loads((root / "summary.json").read_text())
    print(root, result["gates"])
PY
```

## 数据字典

| 记录 | 内容 |
|---|---|
| [regression.csv](../results/p2/regression.csv) | 手写小世界、旧 71 例和新增 32 例，逐任务状态、步数、搜索与证明计数 |
| [faults.csv](../results/p2/faults.csv) | 13 类损坏和 8 个新动作反例。记录拒绝原因、首轮结果及恢复结果 |
| [independent.csv](../results/p2/independent.csv) · [linked.csv](../results/p2/linked.csv) | 每行是一个版本加四次请求。记录块、执行顺序、第一项任务和各阶段经过时间 |
| [stress.csv](../results/p2/stress.csv) · [full_recheck.csv](../results/p2/full_recheck.csv) | 默认上限的覆盖结果，以及单列的完整源高上限复核 |
| [memory.csv](../results/p2/memory.csv) | 独立测量的初始化和运行期 Python 分配峰值，后者包括已加载的会话，不代表进程 RSS |
| [prebound.csv](../results/p2/prebound.csv) · [prior.csv](../results/p2/prior.csv) | 预绑定全部动作的专用完整验证对照，以及旧负载的补充计时 |
| [repeat313](../results/p2/repeat313/) | 跨版本复跑。高限额复核只在 3.12 执行 |

计时的 `total_ms` 等于建会话的 `setup_ms` 加两类请求的 `pos_ms` 和 `neg_ms`。`build_ms`、`check_ms`、`fallback_ms` 已包含在 `verify_ms` 中。`proof_states` 是提交的局部状态数之和。`dfs_checks` 统计完整 DFS 检查数，`build_checks` 和 `proof_checks` 分别记录构造与检查成本。`fallbacks` 记录退回完整 DFS 的次数。故障臂每批移除首个负例证明的初态。

[主运行器](../src/experiment/p2.py)在同一块内平衡三种策略的顺序。新模型的四个任务族中，`record_i` 可以独立记录一项状态。关联条件下它还能完成 `prepare` 所建立的 `ready` 前提，原有 `prepare` 仍可用。这样改变相关依赖，又保留相同的任务答案与最短长度。已知旁侧设备场景没有参与主计时。

[补充对照](../scripts/control_p2.py)在每个负例上只从源声明绑定一次全部动作，再做未裁剪的完整遍历。它仅用于只有一元谓词、单个对象、不触发额外状态不变量的四类新模型。它与主验证器在数据结构和转移开销上仍有差异，所以本次不能精确分摊各优化贡献。[判定脚本](../scripts/analyze_p2.py)只用事前规定的指标计算主判定，补充数据单列。
