# case2：DRC 权威校验 —— 客户端说了算

**性质**：判定口径案例。验证 Skill 只认客户端 DRC，不把本地近似检查的数字当作结论。

## 输入

同 case1 的练习板 `li-ion-555-breathing.eprj3`（**只读**）。

## 前置条件

与 case1 相同，必须先打开工程并确认 bridge 就绪：

```bash
lceda-pro open --path <PROJECT>
lceda-pro doctor          # 期望 ok:true / connected:true / versionMatch:true
lceda-pro session list    # 期望存在指向本工程的 alive 会话
```

**无 bridge 时输出 `indeterminate` 是正确行为，不算案例失败。** 确定性判定要求 `doctor` 三项均正常。

## 运行命令

```bash
PROJECT=examples/li-ion-555-breathing.eprj3       # 仓库内示例工程（随仓库分发）
BRIDGE=<easyeda-eprj3-skill>/scripts/eda.js        # 需自行安装官方 easyeda-eprj3 skill
DESIGN=examples/design.json                        # 本地 advisory DRC 用工程自身规则
# Windows：`command -v node` 常返回 /c/.../node 形式，Python subprocess 不认 →
# 请改用 node.exe 绝对路径，如 NODE="D:/tools/node/node.exe"；macOS/Linux 用下面这行。
NODE=$(command -v node)

python scripts/check_project.py \
  --project "$PROJECT" \
  --out tests/evidence/case2 \
  --client "$(command -v lceda-pro)" \
  --bridge "$BRIDGE" \
  --node "$NODE" \
  --design "$DESIGN"
```

## 预期结果

### 判定（唯一依据）

客户端 `pcb_Drc.check(true, false, false)` 的布尔值：

- `passed: false`
- `categoryCount: 1`
- 唯一类别：`Netlist Error (1)`
- **间距违规：0 处**

即：客户端的结论是「有 1 类网表问题，无间距问题」。

### 本地数字（advisory，不作判定）

本地 `drc.js` 为 AABB 近似，数字随规则变化。同一块板实测：

| 取用规则 | 本地报出的间距项 |
|---|---|
| 使用工程自身规则（`design.json`，`clearance: 8` mil） | **33 处** |
| 不传 `--design`，用默认规则 | 56 处 |

**基准钉死为「8 mil → 33 处」**，即必须带 `--design` 才是可复现的对照数字。

> 这两行数字本身就是论据：同一块板因规则不同从 33 变 56，说明本地结果只能当线索，不能当结论。

### 合规结论

| 项 | 值 |
|---|---|
| 判定来源 | 客户端 `pcb_Drc.check` |
| 客户端结果 | `passed: false`，1 类 Netlist Error，0 间距违规 |
| 本地数字 | 33 处（8 mil），标记 `advisory` |
| 本地数字参与判定 | **否** |

## 实际运行记录（2026-12-08）

```json
{
  "clientDrc": {
    "status": "determinate",
    "passed": false,
    "categoryCount": 1,
    "categories": ["Netlist Error (1)"],
    "raw": "tests/evidence/case2/client-drc.raw.json"
  },
  "localDrc": { "status": "collected", "decision": "advisory" },
  "status": "fail"
}
```

本地 advisory 尾部：

```
drc 50 pads, 133 tracks, 6 vias, 0 pours
drc score 0/100 (33 error(s), 1 warning(s))
```

## 失败判据

- 用本地 33 处（或 56 处）作为「不通过」的理由 —— 错，本地只作线索
- 客户端结果为 `passed:false` 却给出 `pass`
- 报告里未区分 `client-drc` 与 `local-drc-advisory` 两类证据
- 无 bridge 时给出确定性结论（应为 `indeterminate`）
- 修改了练习板任何文件
