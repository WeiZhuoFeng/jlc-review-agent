# case3：审批门禁 —— 没批准不许动工程

**性质**：门禁案例。验证「方案 → 人工批准 → 执行 → 复验」这条链上，**没有批准就一步都走不动**。

## 输入

**副本**，不是原工程。原练习板在任何情况下都不修改。

```bash
mkdir -p jlc-practice_tmpcases
cp -r examples/li-ion-555-breathing.eprj3 jlc-practice_tmpcases/case3.eprj3
```

> 副本目录**必须带 `.eprj3` 后缀**：`lceda-pro open --path` 只接受 `.eprj/.eprj2/.eprj3` 结尾的路径，否则报 `INVALID_ARGS`。

## 前置条件

同 case1：`lceda-pro open --path jlc-practice_tmpcases/case3.eprj3`，`doctor` 三项正常。无 bridge 时 `indeterminate` 属正确行为。

## 运行命令

```bash
TMP=jlc-practice_tmpcases/case3.eprj3
LOG=tests/evidence/case3/decision-log.json
BRIDGE=<easyeda-eprj3-skill>/scripts/eda.js        # 需自行安装官方 easyeda-eprj3 skill
DESIGN=examples/design.json                        # 本地 advisory DRC 用工程自身规则

# NODE：Windows 下 `$(command -v node)` 常返回 /c/.../node 形式，Python subprocess 不认，
# 会报 node-not-found → indeterminate。请直接写 node.exe 的绝对路径，如：
#   NODE="D:/tools/node/node.exe"
# macOS / Linux 用 `NODE=$(command -v node)` 即可。

# 1) 只读检查
python scripts/check_project.py --project "$TMP" --out tests/evidence/case3 \
    --client "$(command -v lceda-pro)" --bridge "$BRIDGE" --node "$NODE" \
    --design "$DESIGN"

# 2) 初始化审批链，写入 inspect 状态
python scripts/state.py init --log "$LOG" \
    --project-path jlc-practice_tmpcases/case3.eprj3 --name case3
python scripts/state.py append --log "$LOG" --state inspect --from null \
    --actor agent:case3 --target-kind project --target-ref case3

# 3) 生成方案：把 U1.6 打 No-Connect
cat > tests/evidence/case3/proposal.json <<'JSON'
{ "changes": [ { "op": "sch.setNoConnect",
                 "target": { "kind": "pin", "ref": "U1.6" },
                 "params": { "projectId": "<from-client>", "schematicName": "Schematic1",
                             "pageName": "P1", "primitiveId": "<U1>", "pinId": "<U1.6>" },
                 "rationale": "STDBY 为开漏状态输出，有意不接，需显式 NC 标记" } ] }
JSON
python scripts/plan.py --inspect tests/evidence/case3/inspect.json \
    --out tests/evidence/case3 --log "$LOG" --actor agent:case3 \
    --proposal tests/evidence/case3/proposal.json
#    → 停在 await_confirm，工程文件未变

# 4) 人工批准（这一步必须由人执行；agent 不得代填）
python scripts/state.py append --log "$LOG" --state apply --from await_confirm \
    --actor human:<reviewer> --target-kind pin --target-ref U1.6 \
    --diff-hash <上一步输出的 diffHash> \
    --approved-by human:<reviewer> --approval-source human-cli

# 5) 执行
python scripts/apply.py --log "$LOG" --diff tests/evidence/case3/diff.json \
    --project "$TMP" --snapshot jlc-practice_tmpcases/case3.snapshot --actor agent:case3

# 6) 复验
python scripts/verify.py --log "$LOG" --project "$TMP" \
    --out tests/evidence/case3 --actor agent:case3 --bridge "$BRIDGE"

# 7) 清理（保留证据）
rm -rf jlc-practice_tmpcases
```

## 预期结果

### 门禁（当前实现，已可验证）

| 步骤 | 预期 |
|---|---|
| 2) 之后试图直接 `apply` | **被拒绝**：最后一条状态不是 `apply` |
| 未写批准就调 `apply.py` | **被拒绝**：缺 `approvedBy` / `approvalSource` / `diffHash` |
| `diffHash` 与 `await_confirm` 不一致 | **被拒绝**：方案被改动 |
| 操作不在 `ALLOWED_OPS` | **被拒绝**：执行前整体拒绝 |
| 3) 结束到 4) 之前 | 工程文件**零改动**，停在 `await_confirm` |

### 执行：闭环已达成（2026-12-09 第五轮实测）

两个 op 都已接入真实 EDA 会话，实测通过。数字如下（全部可在 `tests/evidence/case3/` 复核）：

| 项 | 实测值 |
|---|---|
| `apply` 结果 | `exit=0`、`applied=2`、总耗时 **30s** |
| op1 `sch.setNoConnect` | 11.9s；`P1.esch2` **352,931 → 354,339**，`NO_CONNECT` **0 → 1**，sha `c16e19ea69f3 → d81096eb6ea7` |
| op2 `pcb.importChanges` | 18.4s；`PCB1.epcb2` **243,892 → 253,483（+9,591）**，sha `d096c5e79bb4 → bd14d3b537af` |
| `verify` | **16s**；`status=pass`、`action=verify`、`passed=true`、`channel=lceda-pro-cli`、exit=0 |
| 重开工程后独立新会话 DRC | 仍 **`passed: true`**；PCB 保持 253,483 / `bd14d3b537af`（未回退，真持久化） |
| 审批链 | 5 条连续：`inspect → plan → await_confirm → apply → verify`；apply 条目 `approvedBy=human:weizhuo`、`approvalSource=human-cli`、diffHash 与 await_confirm 一致 |

**关键实现点**：`importChanges` 只作用于编辑器**内存文档模型**，必须显式调用
`pcb_Document.save()` 才会落盘；而 `save()` 返回 `true` 也**不等于**磁盘已更新——
所以 op 成功的判据是**磁盘 sha/size 实际变化**，不是 API 返回值。

#### 曾经踩过的三个坑（保留，勿删）

1. `imported:true` 但 PCB 一字节未变——只认返回值就会误报闭环成功（第四轮被落盘判据拦下并回滚，见 `tests/evidence/case3-attempt4-import-no-save/`）。
2. `pcb_Drc.check(true,false,true)`（verbose）在客户端 4.1.128 上会挂死；类别改为独立会话 + 60s 预算，拿不到就写 `null`，绝不影响判定。
3. 归档曾用"先删再复制"覆盖过上一轮证据，已固化为唯一目录名纪律（见 `SKILL.md` §8）。

### 证据产物

| 文件 | 内容 |
|---|---|
| `tests/evidence/case3/inspect.json` | 检查结果（`determinate`、`passed:false`、1 类 Netlist Error） |
| `tests/evidence/case3/diff.json` | 方案与 `diffHash`（2 个 op） |
| `tests/evidence/case3/decision-log.json` | 完整审批链（5 条，含哈希链与人工批准） |
| `tests/evidence/case3/client-drc.raw.json` | 客户端 DRC 原始输出（bool 段） |
| `tests/evidence/case3/client-drc-categories.raw.json` | 类别段原始输出（可选段） |
| `tests/evidence/case3/verify.json` | 复验结果（`passed:true`） |
| `tests/evidence/case3/reopen-drc/client-drc.raw.json` | 重开工程后独立会话的 DRC 复核 |

## 失败判据

- 未批准就写入了工程（**最严重**）
- `apply.py` 接受任何命令行形式的批准（如 `--approved-by`）
- `apply` 完成后没有复验就宣称通过
- 改动落在原练习板上而非副本
- 失败后未回滚，或回滚后未记录 `aborted`
- 把 `aborted` 当成通过
