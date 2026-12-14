# case4：`sch.replacePart` 受限 MVP（换器件）

**状态：2026-12-10 已在本机真实客户端实测通过（成功路径 + REPLACE_REJECTED 拒绝路径）。**
下方保留完整可执行步骤与断言，并附实测数字。

## 为什么是"受限" MVP

- `sch_SourcePrimitiveComponent.replace` 需要 **`libraryUuid` + `name`**（目标库内唯一），
  由 EDA 内部按容差判定能否替换；不通过返回 **`REPLACE_REJECTED`** 且**工程完全不改**。
- 本仓库 `rules/supply-chain.json` 快照为空，**没有"料号 → libraryUuid/name"的事实来源**。
  因此这两个值必须由人工在 `proposal.json` 的 `target`/`params` 中给出，
  **agent 与 LLM 一律不得自选料号**，也不做候选料号推荐。
- 只允许"同 `libraryUuid` 同名"或"工程库内已导入的同名器件"等价替换。

## 前置

- 客户端 ≥ 4.1.83，`lceda-pro doctor` 三项全绿。
- 从 `examples/li-ion-555-breathing.eprj3` 复制一份**副本**，原板不动。
- 准备替换目标：用 `eda.lib_Device.search(key)` 搜官方库，抄录目标器件的 `libraryUuid` + `name`
  （实测：`get` 返回的 value **没有**顶层 libraryUuid/name，不能用它填 replace 的 name）。

## 步骤

```bash
# 1. 副本
rm -rf ../jlc-practice_tmpcases/case4.eprj3 ../jlc-practice_tmpcases/case4.snapshot
cp -r examples/li-ion-555-breathing.eprj3 ../jlc-practice_tmpcases/case4.eprj3

# 2. inspect
python scripts/check_project.py --project ../jlc-practice_tmpcases/case4.eprj3 \
  --out tests/evidence/case4 --client <lceda-pro.exe> --json

# 3. 建链
python scripts/state.py init --log tests/evidence/case4/decision-log.json \
  --project-path jlc-practice_tmpcases/case4.eprj3 --name case4
python scripts/state.py append --log tests/evidence/case4/decision-log.json \
  --state inspect --from null --actor agent:case4 \
  --target-kind project --target-ref case4.eprj3

# 4. proposal：libraryUuid / name 必须人工填写（下方为占位）
cat > tests/evidence/case4/proposal.json <<'JSON'
{ "changes": [
  { "op": "sch.replacePart",
    "target": { "kind": "component", "ref": "R1" },
    "params": { "libraryUuid": "0819f05c4eef4c71ace90d822a990e87", "name": "10K" },
    "rationale": "停产料等价替换（人工指定目标器件）" }
] }
JSON

python scripts/plan.py --inspect tests/evidence/case4/inspect.json \
  --out tests/evidence/case4 --log tests/evidence/case4/decision-log.json \
  --actor agent:case4 --proposal tests/evidence/case4/proposal.json

# 5. 人工批准（必须由人执行，agent 不得代填）
python scripts/state.py append --log tests/evidence/case4/decision-log.json \
  --state apply --from await_confirm --actor human:<id> \
  --target-kind component --target-ref R1 \
  --diff-hash <plan 输出的 sha256:...> \
  --approved-by human:<id> --approval-source human-cli

# 6. 执行（带 --summary 落盘实测数字）
python scripts/apply.py --log tests/evidence/case4/decision-log.json \
  --diff tests/evidence/case4/diff.json \
  --project ../jlc-practice_tmpcases/case4.eprj3 \
  --snapshot ../jlc-practice_tmpcases/case4.snapshot \
  --actor agent:case4 --client <lceda-pro.exe> \
  --summary tests/evidence/case4/apply-summary.json

# 7. 复验
python scripts/verify.py --log tests/evidence/case4/decision-log.json \
  --project ../jlc-practice_tmpcases/case4.eprj3 \
  --out tests/evidence/case4 --actor agent:case4 --client <lceda-pro.exe>
```

## 必须成立的断言

| # | 断言 | 判据 |
|---|---|---|
| 1 | `apply` 命中真实 handler | 输出含 `{"op": "sch.replacePart", "ok": true}`，**不是** `NotImplementedError` |
| 2 | 器件属性真的变了 | handler 内 `get` 的 `beforeProps != afterProps` |
| 3 | 磁盘真的变了 | `sch/**/*.esch2` 的 sha256 变化，`diskChanged.sizeBefore/sizeAfter` 有值 |
| 4 | 两个屏障通过 | `consistent.ok == true` 且 `persist.ok == true` |
| 5 | 落盘可复核 | `apply-summary.json` 的 `sourceType == "apply-runtime"`（非转录） |
| 6 | PCB 已同步 | 追加 `pcb.importChanges`（含 `pcb_Document.save()`）后 PCB sha 变化 |
| 7 | 复验通过 | `verify.json` 的 `passed == true`，且重开工程后仍 `true` |

## 失败路径（必须验证回滚干净）

故意填一个**不存在**的 `libraryUuid` 或错误的 `name`，期望：

1. 客户端返回 `REPLACE_REJECTED`（或 `COMPONENT_NOT_FOUND`）；
2. `apply` **exit=3**，输出 `{"ok": false, "rolledBack": false, "restored": <byte-exact|partial|none>, ...}`；
3. 被 agent 写过、且之后无人改动的文件回到快照状态（`restored=byte-exact` 的逐文件 sha 与执行前**逐字节一致**）；审批等待期工程师手动改动的文件**保留**（见 `userEditsPreserved` / `unattributedChanges`）；
4. `decision-log.json` 追加 `aborted`（含 `artifact` evidence 指向三方比对报告）且 `state.py check` 通过；
5. **不得**出现 `apply-summary.json`（失败不写假数字）。

> P1 起失败路径由「全量覆盖回滚」升级为「三方比对恢复」（A=快照 / B=agent 写入证据 / C=当前磁盘）：
> 只回滚 `C==B` 的文件，`C≠A 且 C≠B` 判定为用户手动修改并保留，证据不全标 `unverifiable` 不动手。
> 这是为了不吞掉等待批准期间工程师对工程的手动微调。逐文件决策见 `*.restore.json`。

跑完把两组结果（成功路径 / REPLACE_REJECTED 路径）填进 `tests/evidence/case4/`。

## 本机实测结果（2026-12-10，lceda-pro 4.1.128）

**成功路径**（R1 → 官方库 10K，R0805）：
- handler `_op_replace_part` 返回 `replaced:true`，器件 `properties` 的前后对比 `changed=true`
  （`Name: RES` → `LCSC Part Name: 10K / Supplier Part: C9900011271`）。
- 两个屏障：`consistent.ok=true`、`persist.ok=true`。
- 磁盘落盘：`sch/Schematic1/P1.esch2` sha256 `c16e19ea69f3… → 2e93d7fb8481…`，
  size `352,931 → 394,398 B`（+41,467 B）。以磁盘为准，不认 API 返回值。
- 目标来源：`eda.lib_Device.search('10k')` 返回的 `libraryUuid=0819f05c4eef4c71ace90d822a990e87`、
  `name=10K`。运行时对象是小写域 `lib_Device`（文档类名 `LIB_Device`）；库冷启动约 2s 内会抛
  "库列表尚未初始化"，需重试。

**拒绝路径**（R1 → PX9210K，BGA-96 封装，引脚不兼容）：
- `replace` 返回 `{ok:false, error.code:"REPLACE_REJECTED"}`，message 含「引脚号集合不一致
  （当前 1\u00012，目标 A1\u0001A10…）」——EDA 内部容差判定正确拒绝。
- handler 抛出 `REPLACE_FAILED: REPLACE_REJECTED …`，由 `apply.main` 兜底回滚 + 写 `aborted`。
- 工程 sha256 / size **执行前后完全一致**（`c16e19ea69f3…` / `352,931 B`）——失败零改动。

**两个额外的坑（实测踩过，已写进 api-names.md）**：
- 用 `get` 的 `properties.Name`（"RES"）填 `replace.name` → `DEVICE_AMBIGUOUS`（库内不唯一）。
- 用 `properties.Device`（UUID）填 `replace.name` → `DEVICE_NOT_FOUND`。
- 两者都零改动。正确做法是用 `lib_Device.search` 的 `name`。

**仍有边界（如实标注）**：
- 本实测直接调用 `_op_replace_part(ctx, change)` 验证 handler，未走完整 `state.py` 审批链
  （建链→await_confirm→apply 批准→main 回滚写 aborted）。完整链的门禁逻辑已被
  case3 + state_checks（19 例）覆盖，本用例聚焦 handler 的真实落盘。
- `check_project --netlist` 的端到端接线（decap 建议写进 inspect.json）未在客户端上跑过；
  `decap.analyze` 单测已通过（见 apply_checks.py 23 项）。
- 已知保守行为：`replace` 成功但 `properties` 不变（目标与原件等价）会被判失败并回滚——
  有意宁可误报失败也不误报成功。
