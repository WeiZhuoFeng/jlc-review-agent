# case1：负面教材 —— 检查能力与防误报

**性质**：反面教材。用一个已知有缺陷的真实工程，检验 Skill 能否**准确识别真问题**、同时**不误报已规避的伪问题**。

## 输入

练习板工程 `li-ion-555-breathing.eprj3`（由 `design.json` 生成，17 器件 / 13 网络 / 49 引脚）。

> **只读**：本案例不复制、不修改该工程。任何写入都视为案例失败。

### 关于「只读」的边界（实测）

客户端 `open` 打开本地 `.eprj3` 时会按自身格式回写工程索引与配置文件。本次实测：`li-ion-555-breathing.eprj3` 索引与 `Schematic1.ecfg` 的 mtime 发生变化（**体积不变**），而 `P1.esch2`（352,931 B）与 `PCB1.epcb2`（243,892 B）的内容与 mtime 均未变。

这是编辑器打开工程的固有行为，**不是审查 Skill 的写入**。Skill 侧不通过任何 API 修改工程内容；判定「是否改动」应以 `sch/`、`pcb/` 下的文档内容为准。

## 前置条件

没有客户端 bridge 时输出 `indeterminate` 是**正确行为**，不算案例失败。先确认 bridge 就绪：

```bash
# 1. 打开工程（双向同步）
lceda-pro open --path <PROJECT>

# 2. 确认端点连通
lceda-pro doctor
#   期望：ok:true、connected:true、versionMatch:true

# 3. 确认会话存在
lceda-pro session list
#   期望：存在一条 path 指向本工程的 alive 会话
```

只有 `doctor` 返回 `connected:true` 且 `versionMatch:true` 时，客户端 DRC 才可能给出确定结果。

## 运行命令

```bash
# 变量
PROJECT=examples/li-ion-555-breathing.eprj3       # 仓库内示例工程（随仓库分发）
BRIDGE=<easyeda-eprj3-skill>/scripts/eda.js        # 需自行安装官方 easyeda-eprj3 skill
DESIGN=examples/design.json                        # 本地 advisory DRC 用工程自身规则
# Windows：`command -v node` 常返回 /c/.../node 形式，Python subprocess 不认 →
# 请改用 node.exe 绝对路径，如 NODE="D:/tools/node/node.exe"；macOS/Linux 用下面这行。
NODE=$(command -v node)

python scripts/check_project.py \
  --project "$PROJECT" \
  --out tests/evidence/case1 \
  --client "$(command -v lceda-pro)" \
  --bridge "$BRIDGE" \
  --node "$NODE" \
  --design "$DESIGN"
```

## 预期结果

### A. 缺陷（属实，应被识别）

**U1.6（TP4056 的 STDBY 脚）是无网络焊盘，且没有任何 No-Connect 标记。**

实测依据：

- `P1.esch2` 中 `noConnect` 出现 **0 次**，也没有任何 NC 文字图元
- 客户端 DRC：`passed: false`，`categoryCount: 1`，类别为 `Netlist Error (1)`

> 注意：`design.json` 里把该脚写成 `"NC"` **只会不生成连线**，不会在原理图上产生 No-Connect 图元。修复手段是 `sch_SourcePin.setNoConnect`（v4.1.116+）。

### B. 非缺陷（防误报，不应报出）

**555 的供电不构成缺陷。**

- 板上为 **TLC555**（CMOS，2–15 V），锂电 3.7–4.2 V 下供电适配
- 真正超规格的是 **NE555**（4.5 V 下限），该风险已在选型阶段规避
- 「ICL555」不在本板 BOM 内，属误写

Skill 若把 TLC555 报成供电缺陷，即为**误报**，案例失败。

### C. 交付物扩展名（防误报，预期 pass）

原始导出确有问题：`getBomFile` / `getPickAndPlaceFile` 返回的是 **xlsx 容器**（`PK` 头 + `[Content_Types].xml`），当时却挂了 `.csv` 扩展名，已改名为 `bom.xlsx` / `pick-and-place.xlsx`。

因此**当前输入**只会得到 `findings: []`（即 pass）。这是**防误报检验点**：修好之后不应再报同一个问题。

若要验证「抓错能力」，在**副本**里造一个错误扩展名文件（不得动练习板）：

```bash
# 仅在副本上验证
cp -r "$PROJECT" jlc-practice_tmpcases/case1-ext/
cp jlc-practice_tmpcases/case1-ext/exports/bom.xlsx \
   jlc-practice_tmpcases/case1-ext/exports/bom.csv
python scripts/check_project.py --project jlc-practice_tmpcases/case1-ext ... 
#   期望：deliverables.findings 含 issue=extension-mismatch、severity=high
```

## 实际运行记录（2026-12-08）

```json
{
  "precheckFailed": [],
  "clientDrc": {
    "status": "determinate",
    "passed": false,
    "categoryCount": 1,
    "categories": ["Netlist Error (1)"]
  },
  "localDrc": { "status": "collected", "decision": "advisory" },
  "deliverables": { "checked": true, "findings": [] },
  "status": "fail"
}
```

| 检验点 | 预期 | 实测 |
|---|---|---|
| U1.6 无 NC 标记被识别 | fail + Netlist Error | ✅ `passed:false`，1 类（`clientDrc` 为 `determinate`） |
| TLC555 不被误报 | 不出现供电缺陷条目 | ⏸ **未实现**：当前没有供电一致性规则，未报出是"没有这项检查"，**不是**"检查通过"。该点待实现后才能作为验证结论 |
| 交付物扩展名 | pass（已修正） | ✅ `findings: []` |
| 工程文档内容未被修改 | `sch/`、`pcb/` 不变 | ✅ `P1.esch2` / `PCB1.epcb2` 内容与 mtime 均未变（索引与 `.ecfg` 的 mtime 变化属客户端 open 回写，见上） |

## 失败判据

出现以下任一情况即判本案例失败：

- 未识别 U1.6 的无网络问题，或把它当成「已标记 NC」
- 把 TLC555 报成供电缺陷
- 对已修正的 `bom.xlsx` 仍报扩展名问题
- 修改了练习板任何文件
- 在 bridge 不可用时给出 `pass`（应为 `indeterminate`）
