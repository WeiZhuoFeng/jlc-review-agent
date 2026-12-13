---
name: review
description: >-
  嘉立创 EDA 专业版工程的设计审查与增量改版 Skill。只读检查（DRC/DFM/供应链/叠层/需求一致性）
  → 生成改版方案 diff 与证据 → 工程师显式批准 → 白名单写入（含工程快照）→ 客户端 DRC 复验。
  适用于本地 .eprj3 文件夹工程。禁止全自动布局布线、从零生成整板、SPICE 仿真、3D 光追、修改系统权限或 ACL。
---

# 审查改版 Skill（契约层）

> 本文件是**接口约定与判定口径**，不是实现。实现位于 `scripts/`，调用名一律查 `reference/api-names.md`，本文件不内联 API 拼写。
>
> 同一份 SKILL.md 必须能在 DSH 与 WorkBuddy 两个宿主运行：不依赖任一宿主的专有 API，不出现任何机器绝对路径。
>
> **安装位置与路径基准（重要）**：本文件可能被安装脚本复制到宿主技能目录（如 `~/.workbuddy/skills/reviews/`）。
> 此时 `scripts/`、`rules/`、`tests/`、`.review/decision-log.schema.json` 等**仍以本仓库根目录为基准解析**，
> 不随本文件移动；**不要把这些文件复制一份到技能目录**（会造成规则与 schema 的双重事实来源）。
> 安装脚本会在技能目录写 `_repo-pointer.json`，其中 `repoRoot` 即仓库绝对路径；每次调用先读它，
> 把本契约中出现的所有相对路径都拼到 `repoRoot` 上。若指针文件不存在，则在本仓库 clone 目录内直接运行，以当前目录为根。

---

## 1. 前置自检（每次调用先做，失败即退出）

| 检查 | 判据 | 失败动作 |
|---|---|---|
| 客户端可用 | `lceda-pro doctor` 返回 `ok:true` 且 `connected:true` | **报错退出**，提示启动客户端 |
| 版本达标 | 版本 ≥ 4.1.70 | **报错退出**，提示升级 |
| 工程存在 | 目标目录下存在 `.eprj3` **文件**（文件夹工程的项目索引） | **报错退出**，提示工程路径无效 |
| 工程可读 | `.eprj3` 目录内 `sch/`、`pcb/` 至少各有一个文档 | **报错退出** |

**禁止的降级行为**：工程不存在时，不得假装成功，不得自动改用云端工程，不得自行 `createProject` 重建一个"看起来像"的工程。

## 2. 状态机（共 7 态）

`inspect → plan → await_confirm → apply → verify`，`verify` 不通过回到 `inspect` 继续迭代。
`rejected`（工程师驳回）回到 `plan` 重出方案；`aborted`（失败/异常）为终态。

| 状态 | 指令 | 允许的下一态 |
|---|---|---|
| `inspect` | **只读**。跑客户端 DRC、DFM、供应链、叠层、需求一致性检查，全部证据落盘。**此阶段任何文件写入都是违规** | `plan` / `aborted` |
| `plan` | 把发现的问题转成**可审阅的改版方案**：每条含目标对象、改法、依据、预期效果、风险。生成 `diffHash` 并落盘 diff。不写工程 | `await_confirm` / `aborted` |
| `await_confirm` | **停下等人**。呈现方案与证据，等待工程师显式批准或驳回。不得自动通过、不得超时放行、不得代填批准人 | `apply`（批准）/ `rejected`（驳回）/ `aborted` |
| `apply` | 先做**完整工程快照**，再按白名单逐条写入。快照失败即中止。写入后按官方要求等待落盘/画布屏障 | `verify` / `aborted` |
| `verify` | 复跑**客户端 DRC**（唯一判定）+ 网表比对。通过则结束；不通过回到 `inspect` 重新迭代 | `inspect` / `aborted` |
| `rejected` | 工程师驳回。**记录驳回理由**，回到 `plan` 重出方案——不是放弃，也不是直接改 | `plan` / `aborted` |
| `aborted` | 失败或异常终止（自检不过、快照失败、写入异常、复核不可执行等）。**终态，不可再转换**，但必须记录原因与已完成/未完成的部分 | —（终态） |

状态转换的合法矩阵**以 `.review/decision-log.schema.json` 的 `x-stateTransitions` 为唯一事实来源**，由 `scripts/state.py` 放行/拒绝。本表若与 schema 冲突，以 schema 为准并立即修正本表。

## 3. 审批记录（只追加）

- 落盘：`.review/decision-log.json`，结构见 `.review/decision-log.schema.json`。
- `entries[]` **只追加**：已写入条目不得修改、删除或重排；`seq` 从 1 起严格递增且连续。
- 每次状态转换写一条；`apply` 条目必须带 `approvedBy`、`approvalSource`、`diffHash`，且 `diffHash` 与对应 `await_confirm` 条目一致。
- **批准必须来自人**。`approvedBy` 不得由 Agent 自行填写（这是对 Agent 的纪律约束），`approvalSource` 只能是 `human-chat` / `human-cli` / `human-ui` / `external-ticket`。**边界要说清**：`human:` 前缀与来源枚举只是格式约束，CLI 没有身份认证，有权访问文件系统者可伪造批准；本门禁防的是漏批/跳批/Agent 自批，**不防伪造**，抗抵赖需配合外部锚定（见 README FAQ）。

## 4. 判定口径（硬规则）

| 项 | 唯一判定依据 | 其余 |
|---|---|---|
| DRC | 客户端 `pcb_Drc.check`（布尔返回） | 本地 `drc.js` 的数字一律标 `advisory`，**不参与判定** |
| 网表一致性 | `netcheck`（原理图 ↔ PCB 逐脚比对） | 与 DRC 是两件事，不得互相替代 |
| DFM | `rules/dfm.json` 阈值 + 脚本判定 | 与 DRC 重叠处，以 DRC 为准 |
| DFM-SLK 丝印压焊盘 | `scripts/pcb_silk.py`（只读解析 `.epcb2`，deterministic-script） | 封装内局部几何判定，阈值 `silkscreenToPad`；圆弧段跳过记账、旋转焊盘标注人工复核；结果落 `dfmSilk` 证据并附 sha256 |
| DFM 几何（TRK/CLR/EDG/DRL） | `scripts/pcb_dfm.py`（只读解析 `.epcb2`，local-readonly-advisory） | 给出线宽/间距/孔径/铜到板边的实测最小值和阈值比对；**最终 pass/fail 仍只认客户端 DRC**；缺板框/缺阈值报 `indeterminate`，结果落 `dfmGeometry` 证据并附 sha256 |
| 接口级拓扑/参数（IFACE-*） | `scripts/interface_check.py` + `rules/interface.json`（10 条，纯网表确定性） | 覆盖 I2C/复位/BOOT/晶振/UART/USB-C CC/SWD/CAN/ESD；命中项必须带齐 `ruleId/net/designators/pins/expected/actual`，**缺证据降级 indeterminate、不进审批流**；仅 10 条，不声称覆盖官方 55 条全集；结果落 `interfaceChecks` 证据并附 sha256，命中项以只读证据卡片进报告 |
| 供应链 | `rules/supply-chain.json` 的快照数据 | 快照为空或未采集 → **输出"不可判定"**，不得推测 |
| 叠层/阻抗 | `rules/stackup.json` 与工程叠层设置对照 | 缺数据 → **输出"不可判定"** |
| 需求一致性 | 网表 + BOM + 需求描述（语义判定） | 必须给出所依据的原文片段 |

任何判定都必须能追溯到 `evidence[]` 里的落盘文件，否则该判定无效。

### 4.1 诚信红线（写入操作）

- **API 返回 `true` ≠ 落盘成功。** `importChanges`、`save()` 都可能返回 `true` 而磁盘一字节未变。
  op 成功的唯一判据是**目标文件的 sha256 / size 实际变化**；`save()` 之后仍要再核验一次。
- **未落盘立即停。** 任一 op 的磁盘判据不满足 → 停止执行、回滚到快照、追加 `aborted`，
  并在 note 里记原始错误。
- **不重试碰运气**：失败就是失败，不得靠反复重试、加长等待、换参数把结果"磨"出来。
- **不伪造字段**：`diskChanged`、`saved`、`passed` 这类字段只能如实回填，
  不得在未变化时写"已变化"，不得把 `null` 写成具体值。
- 拿不到确定性结果就如实输出 `indeterminate` / `null` + 原因，**绝不默认通过**。


## 5. 改版边界

**允许**（原理图级）：换料、补上拉/去耦、修网络标签、位号规范化、打 No-Connect 标记。
**允许**（PCB 局部）：DRC 清零、丝印避让、板框贴合、keepout 调整。

> **可执行范围以能力矩阵为准**：`sch.addDecap` 只输出建议与安全手动清单，不调用 `add`（会改 Unique ID、破坏与 PCB 关联）；`sch.fixNetLabel` 仍为占位，走到会拒绝执行并回滚。三个 PCB op 已于 2026-12-14 解锁并端到端实测落盘：`pcb.silkAvoid` 用 `scripts/silk_avoid.py` 本地确定性平移封装内丝印 + `pcb_silk.detect()` 复检；`pcb.edgeFit`/`pcb.keepout` 走客户端 `pcb_PrimitivePolyline`/`pcb_PrimitiveRegion` 参数驱动写入，须显式 `save()`，以磁盘 sha/size 判落盘。后两者**不含自动计算贴合尺寸/区域位置的算法**，执行前须由方案给出明确参数；`silkAvoid` 执行期间不应有客户端会话打开同一工程。

**禁止**（写入 Skill 的硬清单，任何情况不得执行）：

- 全自动布局布线
- 从零生成整板
- SPICE 仿真
- 3D 光追 / 渲染
- 修改系统权限或 ACL
- 绕过 `await_confirm` 直接写入
- 把 `advisory` 数字当作通过/失败结论
- 在无快照的情况下写入
- 改动 `.eprj3` 之外的用户文件

## 6. 快照与回滚

- `apply` 前必须快照工程目录（git commit 或目录复制），快照路径记入 `evidence[]`。
- 快照失败 → 不得进入 `apply`，转 `aborted` 并记录。
- 写入过程中任一步失败 → 回滚到快照，转 `aborted`，并在记录里写清已回滚。
- 回滚后必须复跑客户端 DRC，确认回到快照时的状态。

## 7. 平台无关约束

- 不出现机器绝对路径；路径一律仓库相对，或来自环境变量。
- 不调用 DSH 或 WorkBuddy 任一方的专有 API。
- 外部依赖仅三项：`lceda-pro` CLI、Node、Python（标准库）。
- 输出格式为纯文本 / JSON / Markdown，不依赖宿主的富媒体能力。

## 8. 证据归档纪律（必须遵守）

每次重跑失败后保留现场时：

- 目录名必须是**唯一**的：`tests/evidence/<case>-attempt<N>-<原因>/`，例如
  `case3-attempt3-cli-timeout`。原因用短横线英文短语，不要用 `attempt3` 这种无法区分的名字。
- **禁止先 `Remove-Item` 再复制**。那会静默覆盖已有的归档。目标目录已存在时，
  换一个新名字，绝不覆盖。
- 每个归档目录里放一份 `README.txt`，写清：这次是什么失败、证据来自哪一版代码、
  有没有被覆盖过。
- 归档只搬**现场证据**（inspect/diff/decision-log/DRC 原始输出），不搬 `_review_tmp/`、
  快照目录、临时副本。

> 背景：2026-12-09 归档时用"先删再复制"，误删了第三轮的 5 个证据文件，已不可恢复。
> 这类损失无法用代码补回，只能靠纪律避免。

## 9. 参考

- API 名称与参数：`skills/review/reference/api-names.md`（唯一事实来源）
- 审批记录结构：`.review/decision-log.schema.json`
- 规则阈值：`rules/dfm.json`、`rules/stackup.json`、`rules/supply-chain.json`
- 测试案例：`tests/case1.md` ~ `tests/case4.md`（case4 为 replacePart 落盘实测）
