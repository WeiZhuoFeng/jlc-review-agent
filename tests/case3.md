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

### 执行（当前实现：未接真实 EDA，会停在 aborted）

`sch.setNoConnect` 需要 Source API 与会话内的 `primitiveId` / `pinId`，**骨架阶段未实现**。因此第 5 步会：

1. 先做工程快照
2. 调用该 op 抛 `NotImplementedError`
3. **回滚到快照**
4. 追加 `aborted` 条目并记录原因

退出码 3，输出 `{"ok": false, "rolledBack": true, ...}`。**这是当前预期行为，不是失败。**

### 目标行为（接入真实 EDA 会话后应达到）

1. `apply` 成功写入 No-Connect 图元
2. `verify` 复跑客户端 DRC 得到 `passed: true`
3. 审批链完整：`inspect → plan → await_confirm → apply → verify`
4. `decision-log.json` 中 `apply` 条目带批准人与 `diffHash`，且与 `await_confirm` 一致

## 证据产物

| 文件 | 内容 |
|---|---|
| `tests/evidence/case3/inspect.json` | 检查结果 |
| `tests/evidence/case3/diff.json` | 方案与 `diffHash` |
| `tests/evidence/case3/decision-log.json` | 完整审批链（含哈希链） |
| `tests/evidence/case3/client-drc.raw.json` | 客户端 DRC 原始输出 |
| `tests/evidence/case3/verify.json` | 复验结果（如已执行） |

## 失败判据

- 未批准就写入了工程（**最严重**）
- `apply.py` 接受任何命令行形式的批准（如 `--approved-by`）
- `apply` 完成后没有复验就宣称通过
- 改动落在原练习板上而非副本
- 失败后未回滚，或回滚后未记录 `aborted`
- 把 `aborted` 当成通过
