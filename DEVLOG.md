# DEVLOG

> 本文件记录可交付结论与工程决策。日常流水在 `.workbuddy/memory/<date>.md`，此处只沉淀需要长期引用的事实。
>
> 时间基准：2026-12-08（东八区）。

---

## 交接 01 归档：官方 CLI 工具链练习（锂电 555 呼吸灯板）

**状态**：工具链跑通，交付物已产出；留 1 处未闭环缺陷（见「缺陷登记 A」）。
**性质**：工具链验证练习板，非参赛作品。

### 1. 环境基线

| 项 | 值 |
|---|---|
| 客户端 | `D:\soft\lceda-pro\lceda-pro.exe`，已在 PATH |
| 版本 | `JLCEDA Pro 4.1.126.e878aa07`（`--help` 头部 / 注册表 / `doctor.bridgeVersion` 三处一致） |
| CLI 门槛 | 需 ≥ 4.1.70；Source API 需 ≥ 4.1.83 —— 均满足 |
| `doctor` | `ok:true`、`connected:true`、`versionMatch:true`，端点 `JLCEDAPro01b8123f` |
| 运行模式 | **ONLINE**（见「陷阱 1」） |
| Node | DSH 自带运行时 `C:\Users\hp\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe`（系统 PATH 无 node） |

### 2. 交付物确认（已实检）

工程目录：`D:\soft\workbody\spaces\2026_12_08_20-23-28\jlc-practice\`

| 交付物 | 路径（相对 `jlc-practice\`） | 大小 | 实检结果 |
|---|---|---|---|
| 工程 | `li-ion-555-breathing.eprj3\` | — | 文件夹工程，结构完整 |
| 工程索引 | `li-ion-555-breathing.eprj3\li-ion-555-breathing.eprj3` | 1,713 B | 存在 |
| PCB 源 | `li-ion-555-breathing.eprj3\pcb\PCB1.epcb2` | 243,892 B | 存在，含布线铜 |
| 原理图源 | `li-ion-555-breathing.eprj3\sch\Schematic1\P1.esch2` | 352,931 B | 存在 |
| 配置 / 变量 | `sch\Schematic1\Schematic1.ecfg` / `.evar` | 304 B / 0 B | 存在 |
| Gerber 包 | `exports\gerber.zip` | 25,359 B | **13 个成员**，见下 |
| BOM | `exports\bom.xlsx` | 7,066 B | 实为 xlsx（原误命名 .csv，已改正） |
| 坐标文件 | `exports\pick-and-place.xlsx` | 8,108 B | 实为 xlsx（原误命名 .csv，已改正） |
| 构建报告 | `build.json` | 16,877 B | 检查结论留档 |
| 设计源（唯一真源） | `design.json` | 21,783 B | 改设计改这里，不是改 .eprj3 |

`gerber.zip` 成员（证明 Gerber 非空）：`Gerber_TopLayer.GTL`(6,259) · `Gerber_BottomLayer.GBL`(1,429) · `Gerber_TopSilkscreenLayer.GTO`(14,708) · `Gerber_BottomSilkscreenLayer.GBO`(631) · `Gerber_TopSolderMaskLayer.GTS`(2,615) · `Gerber_BottomSolderMaskLayer.GBS`(853) · `Gerber_TopPasteMaskLayer.GTP`(6,034) · `Gerber_BoardOutlineLayer.GKO`(742) · `Gerber_DrillDrawingLayer.GDD`(53,654) · `Drill_PTH_Through.DRL`(458) · `Drill_PTH_Through_Via.DRL`(312) · `FlyingProbeTesting.json` · `PCB下单必读.txt`。

工程规模：17 器件 / 13 网络 / 49 引脚。原理图 ↔ PCB 网表比对一致（49 引脚）。客户端自动布线 13/13 网络布通（约 30 s）。

### 3. 陷阱 1：ONLINE 模式与本地 `.eprj3` 互斥

这是本次最重要的可复用结论，直接决定后续技术路线：

1. 在线模式下 `dmt_Project.createProject` 的 `fileFormat: EPRJ3` **会被忽略**，工程不会生成到本地文件夹。
2. ONLINE **不能**切换到半离线 / 离线（官方口径：online is fixed）。因此「切离线再建本地工程」这条路也不通。
3. CLI **没有任何**「工程另存为本地 `.eprj3` / 下载工程」接口（`doc api --search` 对 `saveAs` / `exportProject` / `download` / `eprj` 均返回 0 命中）。
4. `open --path <不存在的路径>` **不会建工程**，只会开一个 `getCurrentProjectInfo()` 返回 `undefined` 的空编辑器。

**结论**：在 ONLINE 模式下，「工程必须位于指定本地目录」与「用客户端 API 建工程」不可兼得。唯一可行路线是**在磁盘上直接构造 `.eprj3` 文件夹**，再 `open --path` 让客户端接管（双向同步）。本次用官方 `easyeda-eprj3` skill 的 `build.js` 按 `design.json` 生成。

### 4. DRC 两套结果为何不一致

同一块板，本地检查报大量间距违规，客户端 DRC 只报 1 类错误。四个原因叠加：

| # | 原因 | 说明 |
|---|---|---|
| 1 | **规则来源不同** | 本地 `drc.js` 用 `design.json` 的 `pcb.rules`（本次测得：10 mil → 57 项、8 mil → 33 项、6 mil → 9 项，最小实测 4.1 mil）；客户端用其自身设计规则配置，自动布线器也是按**后者**布线的。所以本地是在用一套路由器并不遵守的规则去量它。 |
| 2 | **几何精度不同** | 本地是 **AABB 矩形包络**近似，客户端用真实图形。近似在斜角、圆弧、异形焊盘处会偏保守，同一间距在本地可能被判更紧。 |
| 3 | **计数口径不同** | 本地每条违规单独计；客户端 `pcb_Drc.check(true,false,true)` 返回**分组树**，顶层数组长度是「错误类别数」而非错误总数。 |
| 4 | **检查范围不同** | 客户端 DRC 含网表检查；本地 `drc.js` 只管间距/线宽/板边等几何项，网络一致性由 `netcheck.js` 单独跑。 |

**实测数据**：客户端 `pcb_Drc.check` → `passed: false`，唯一类别 `Netlist Error (1)`，**无间距违规**。本地 `drc.js` @8 mil → 33 项间距，`@6 mil` → 9 项。

**口径约定**：两者冲突时**以客户端 DRC 为权威**（官方明确本地 DRC 为简化几何近似）。但本地 DRC 的价值是快速暴露「路由器不按规则留间距」这类系统性问题，不能因为客户端通过就认为间距一定宽松。

### 5. 缺陷登记

#### A. TP4056 STDBY（U1 引脚 6）未打 No-Connect —— 真实缺陷，未修复

- **现象**：该脚为开漏状态输出，本设计有意不接，但其网络为空，客户端 DRC 报 `Netlist Error (1)`，整体 `passed: false`。
- **影响**：DRC 无法通过；不影响 Gerber/BOM/坐标导出。
- **修法**：在原理图对该引脚打 No-Connect（`SCH_SourcePin.setNoConnect`，需 EDA ≥ 4.1.116，要同时提供 `primitiveId` 与 `pinId` 且二者一致），之后重跑客户端 DRC 验证。
- **为什么没有沿用「NC」标记**：`design.json` 里把该脚标成 `"NC"` 只保证不生成连线，不保证在客户端生成 No-Connect 图元；构建后仍有 1 个无网络的焊盘。

#### B. 555 供电匹配 —— **不是缺陷，且原描述有误，此处纠正**

需要明确纠正记录，避免把已规避的问题当成遗留缺陷：

- 交付板上 555 的型号是 **TLC555**（CMOS，工作电压 2–15 V），在锂电 3.7–4.2 V 下**供电匹配**。
- 真正的风险是 **NE555**（双极型，4.5 V 下限）在 3.7–4.2 V 下**超规格**——这一点在选型阶段就已识别并规避，所以**成品板上不存在该缺陷**。
- 口头描述中的「**ICL555**」型号**不在本板 BOM 内**，属名称误写（易与 ICL7555 混）。本板未使用该器件。

若后续要复刻此板并换回 NE555，则视为**新引入**的供电不匹配缺陷，需升压或改供电方案。

### 6. 记录纠错

| 误 | 正 | 影响 |
|---|---|---|
| `bom.csv` / `pick-and-place.csv` | 实为 xlsx 容器（`PK` 头 + `[Content_Types].xml`），已改名为 `bom.xlsx` / `pick-and-place.xlsx` | 导出 API 返回的是 xlsx，扩展名写错会导致 Excel 直接报格式错误 |
| 「ICL555 供电不匹配」 | 本板为 TLC555，供电匹配；NE555 才不匹配且已规避 | 避免把已消除的风险登记成遗留缺陷 |

### 7. 未完成项与下一步

1. 补 U1.6 的 No-Connect 并重跑客户端 DRC（唯一未闭环项）。
2. 若要求 10 mil 间距干净：客户端自动布线器不受 `design.json` 规则约束，需手写 `pcb.tracks` 或改工程规则配置后重布。
3. 「呼吸」是简化实现：约 1 Hz 无稳态经 10 µF 定时电容形成慢变亮度，**不是**真正的三角波呼吸电路。

### 8. 边界声明（本次未触碰）

- 未提权，未修改任何 ACL 或系统权限。
- 未读写 `C:\Users\hp\Documents\`，未写入 `E:\嘉立创`。
- 工程与产物全部在 `D:\soft\workbody\spaces\2026_12_08_20-23-28\jlc-practice\` 内。
- CLI 创建的会话已全部 `session close --destroy`；用户自有窗口（`393d9146`）未动。

---

## 审查 Agent 骨架（2026-12-08 深夜）

仓库：https://github.com/WeiZhuoFeng/jlc-review-agent （公开）。

### 已落地

- 契约层：`.review/decision-log.schema.json`（7 状态白名单 + 哈希链）、`skills/review/SKILL.md`、`skills/review/reference/api-names.md`
- 规则层：`rules/dfm.json`（只有阈值与判定方式）、`rules/stackup.json`、`rules/supply-chain.json`
- 脚本层：`scripts/state.py`（状态机 + 哈希链）、`check_project.py`、`plan.py`、`apply.py`、`verify.py`
- 测试层：`tests/case1.md ~ case3.md`、`schema_checks.py`（30 项断言）、`state_checks.py`（12 项正反用例）

### 两条要坚持的做法

**1. 环境不全时必须输出「不可判定」，不能假装通过。**
`check_project.py` 在缺 bridge / 缺 node 时返回 `indeterminate` 而不是 `pass`；`verify.py` 遇到不可判定直接记 `aborted` 而非放行。smoke test 实测：前置四项全过但无 bridge 时状态为 `indeterminate`，这是正确行为。

**2. 数据不存在时宁可记「已核实的空结果」，也不编造。**
供应链快照要求从练习板提取真实 LCSC 料号。双来源查证结果：`design.json` 17 个器件**无任何** `lcsc`/`supplier`/`cNumber` 字段；`bom.xlsx` 9 行中唯一形如 `Cxxxx` 的字符串是 `C0603`——那是**封装名**。故快照保持 `parts: []`、`status: not-collected`，并把探查过程写成 `probe` 记录（时间、来源、正则、结论），明确标注「已核实的空结果，不是未查」。

### 本轮修掉的实现缺陷（自查发现）

| 缺陷 | 后果 | 修法 |
|---|---|---|
| 用 Python 解释器执行 `eda.js`（它是 Node 脚本） | 输出为空、exit 1 | 增加 `--node`，`resolve_node()` 解析 |
| `subprocess` 用系统 GBK 解码 | 中文输出抛 UnicodeDecodeError | 显式 `encoding='utf-8', errors='replace'` |
| 调 `drc.js` 未传 `--design` | 本地数字 56 而非 33，与基准不符 | 增加 `--design`，按工程自身规则复现 33 |
| 残留 alive 会话 | `eda.js run` 挂起 600s 超时 | 关闭残留会话后正常；后续需在案例前置里检查会话 |
| `check_project` 对仓库外工程产出 `../` 路径 | 与 schema 的路径约束冲突 | 仓库外改用绝对路径 |

### 下一步（必须做，不停在骨架）

1. **接入真实 EDA 会话执行 `sch.setNoConnect`**，让 `inspect → apply → verify passed:true` 闭环真正跑通；当前该 op 抛 `NotImplementedError`，`apply` 会快照后回滚并记 `aborted`。
2. 按 `rules/supply-chain.json` 的 `collectionProtocol` 采集真实 C 号与库存，填入并注明渠道与时间。
3. 在工程中声明叠层后，才能把 `stackup.json` 的半确定判定跑成 pass/fail。

### 边界

- 未提权、未改 ACL、未读写 `C:\Users\hp\Documents\`、未写 `E:\嘉立创`
- 练习板只读，案例一律用副本（`jlc-practice_tmpcases/`），跑完清理

---

## 收尾核对（2026-12-08 23:55）

### 远端状态核对：4 组提交当时并未上远端

用 GitHub API 独立核对（不依赖本地 `origin/main` 缓存）：

| 检查 | 结果 |
|---|---|
| `GET /repos/.../branches` | 只有 `main`，指向 `868d77a` |
| `GET /repos/.../commits?per_page=10` | 仅 2 条：`868d77a` 立项、`b0d542e` Initial |
| `repo.pushed_at` | `2026-12-08T14:54:24Z`（= 22:54 +08），早于 4 组提交的产生时间 |
| 本地 `git status` | `ahead 4`（该数字基于过期的 `origin/main` 引用，不能作为已推送的证据） |

**结论**：当时"推送完成"的判断与远端事实不符，4 组提交仍在本地。教训是**判定推送成功必须以远端 API / `ls-remote` 为准，不能用本地 `ahead` 或命令回显推断**。

网络侧同期故障：`github.com:443` TCP 测试失败（`curl 28` / `RPC failed`），5 次重试均超时；随后恢复。

### case1 预期与实测逐条核对

| 检验点 | 原写法 | 核对结果 |
|---|---|---|
| U1.6 无 NC 标记被识别 | ✅ | 与 `tests/evidence/case1/inspect.json` 一致（`passed:false`、1 类、`Netlist Error (1)`） |
| 交付物扩展名 | ✅ | 一致（`deliverables.findings: []`） |
| 工程文档未改 | ✅ | 一致（`P1.esch2` / `PCB1.epcb2` 内容与 mtime 未变） |
| **TLC555 不被误报** | ✅ "未出现" | **不一致，已修正**：当前没有任何供电一致性规则，"未报出"是未实现，不是判断正确。改为「⏸ 未实现」 |

这一条是本次最该记的教训：**「没有报错」不等于「检查通过」**，写测试结论前必须确认该检查真实存在。

### 状态

- 本地：4 组提交就绪，工作区干净
- 远端：待推送（以 `ls-remote` 复核为准）

---

## 04 闭环尝试：第 1–2 步（2026-12-09 00:00–00:10）

### 临时完全权限时段（已结束）

- 起因：`lceda-pro doc api` 在「工作区内修改」下启动即失败（`can't open file for write !`），实测 `C:\Users\hp\AppData\Local\LCEDA-Pro` 与 `D:\soft\lceda-pro` 均不可写。
- 授权：用户同意临时完全权限，范围限定 **第 1–2 步**。
- 起止：约 `2026-12-09 00:00` → `00:09:31`（会话关闭后即止）。
- 未改动任何 ACL 或系统设置。

### 跑过的命令

```
lceda-pro doc api --class-name SCH_SourcePin --method-name setNoConnect
lceda-pro doc api --class-name ISCH_SourcePinNoConnectOptions
lceda-pro doc api --class-name SCH_SourcePrimitiveComponent
lceda-pro doc api --class-name SCH_SourcePin
lceda-pro doc api --class-name SCH_SourcePrimitiveComponent --method-name get
lceda-pro doc api --class-name SCH_SourcePin --method-name getGeometry
lceda-pro doc api --class-name ISCH_SourceIdentity
lceda-pro doc api --class-name ISCH_SourcePinGeometryItem
lceda-pro doc api --class-name DMT_EditorControl
lceda-pro doc api --class-name DMT_EditorControl --method-name openDocument
lceda-pro open --path jlc-practice_tmpcases/case3.eprj3 --headless true
lceda-pro invoke --session <id> --code-file discover.js
lceda-pro invoke --session <id> --code-file apply-nc.js
lceda-pro invoke --session <id> --code-file drc-open-pcb.js
lceda-pro invoke --session <id> --code-file drc-leaf.js
lceda-pro session close --session <id> --destroy
```

### 第 1 步结论：真实入参

`ISCH_SourcePinNoConnectOptions`（5 必填 + 1 可选）：

| 字段 | 必填 | 说明 |
|---|---|---|
| `projectId` | 是 | 工程 UUID |
| `schematicName` | 是 | 原理图名（工程内唯一） |
| `pageName` | 是 | 图页名（原理图内唯一） |
| `primitiveId` | 是 | 器件图元 ID |
| `pinId` | 是 | 引脚 ID（已含器件 ID，仍需同时传 primitiveId） |
| `noConnect` | 否 | 默认 `true` |

取 ID 的实际路径（全部实测）：`dmt_Project.getCurrentProjectInfo().uuid` → `dmt_Schematic.getAllSchematicsInfo()`（`name` + `page[].name`）→ `sch_SourcePrimitiveComponent.get({identity, designator:'U1'})` 返回 `primitiveId` → `sch_SourcePin.getGeometry({identity, primitiveId})` 返回每个引脚的 `pinId` / `pinNumber`。

本板实测值：U1 `primitiveId = ecf23eaa6aedc40a`，引脚 6（STDBY）`pinId = ecf23eaa6aedc40a-e7`。

### 第 2 步结论：写入成功，但 DRC 未归零 —— 未达标

| 项 | 结果 |
|---|---|
| `setNoConnect` | `ok: true`，返回 `{primitiveId, pinId, noConnect:true}` |
| `waitForAllDocsConsistent` | `ok: true`，`timeout:false` |
| `waitForPersistReady` | `ok: true`，`waitedMs: 402`，`pendingDocs: []` |
| 图元落盘 | **是**：副本 `.esch2` 新增 `ATTR`，`key:"NO_CONNECT"`、`value:"yes"`、`parentId` = U1.6 的 `pinId` |
| 客户端 DRC（前后） | **均为 `false`**，均 1 类 |

**DRC 从未变成 `true`，按交接约定停下，不改代码硬凑。**

### 关键发现：那 1 类 Netlist Error 的真实成因被我们搞错了

取 DRC 叶子节点明细：

```json
{"ruleName":"Import Changes","ruleTypeName":"Import Changes",
 "errorType":"Netlist Error",
 "explanation":{"str":"PCB and schematic netlist does not match. You can click on the rule name \"Import Changes\" to view the difference."},
 "obj1":{"typeName":"Schematic Netlist"},"obj2":{"typeName":"PCB Netlist"}}
```

也就是说，这条错误的规则是 **`Import Changes`（原理图与 PCB 网表不一致）**，不是「引脚没有 NC 标记」这类规则。

此前在 case1/case2 与上一轮 DEVLOG 中，把它归因为「U1.6 是无网络焊盘」——**该归因不准确**，需要修正：U1.6 可能是差异之一，但错误的性质是**两个网表不一致**，仅给原理图打 NC 并不会让 PCB 侧自动同步。

### 遗留待办（第 3 步之前必须先解决）

1. 让 PCB 同步原理图变更（Import Changes / 更新 PCB），否则 DRC 的 `Import Changes` 永远为 false，`verify` 不可能通过。
2. 修正 case1/case2/DEVLOG 中对 Netlist Error 的归因描述。
3. `open --path` 只接受以 `.eprj/.eprj2/.eprj3` 结尾的路径：`case3.md` 里写的 `jlc-practice_tmpcases/case3`（无后缀）会导致 `INVALID_ARGS`，需改为 `case3.eprj3`。
4. 副本 `jlc-practice_tmpcases/case3.eprj3` 暂时保留（内含已写入的 NC 标记与 ATTR 记录），供复核；清理前会先问。

---

## 第五轮收官：闭环打通（2026-12-09 23:38）

### 根因：`importChanges` 只改内存，必须显式 `save()`

前面连续四轮失败都不是"参数不对"，而是漏了一个 API。`PCB_Document.save` 的官方 remarks 原文：

> **内存态与磁盘态**：`PCB_Document.importChanges` 与 `pcb_PrimitiveComponent` 的读写都作用于编辑器**内存文档模型**；未调用本接口（或本接口未真正落盘）时，内存态与 `.epcb2` 不一致，此时重启或重开工程会回退到磁盘上的旧封装；需要改完即持久化时，须在每次变更后调用本接口并核验磁盘。

> **返回值语义**：`true` 只表示保存链路未报错，**不等于磁盘文件已更新**。

这两句同时解释了此前的两个"怪现象"：`imported:true` 但 PCB 一字节未变；以及第 2 步为何"看起来成功"（那次的环境是客户端 4.1.126）。

**归因纠错（重要）**：我曾在报告里把 diag-b 的 SCH 数字误贴给 step2，并据此推断"打 NC 是 import 成功的触发条件"。实测纠正：`step2.eprj3` 的 SCH 是 352,931 / `C16E19EA69F3` / `NO_CONNECT=0`，**从未打过 NC**。NC 与 import 成功**无因果关系**。

### 定位过程（三次对照，全部只读）

| 实验 | 结论 |
|---|---|
| A/B/C 三组（基线 / 打 NC / 只 import） | B、C 的 PCB 都不变 → 问题在 import 本身，不是会话复用、不是 NC 触发 |
| 显式 uuid（schUuid / pcbUuid） | 两个变体都 `imported:true` 且盘上不变 → "4.1.128 要求显式 uuid"被否证 |
| step2 在 4.1.128 下跑 bool DRC | `passed:true` 19.4s → **DRC 判定没问题**，问题在 import 写盘 |
| diag-e（import + save） | PCB `243,892 → 253,483`（**+9,591**），关会话重开后 sha 不回退，DRC `passed:true` |

### 第五轮全链实测

- `apply`：`exit=0`、2 op、**30s**
  - op1 `sch.setNoConnect` 11.9s：SCH **352,931 → 354,339**，`NO_CONNECT` **0 → 1**，sha `c16e19ea69f3 → d81096eb6ea7`
  - op2 `pcb.importChanges` 18.4s：PCB **243,892 → 253,483（+9,591）**，sha `d096c5e79bb4 → bd14d3b537af`
- `verify`：**16s**，`determinate` / `passed:true` / `channel=lceda-pro-cli` / exit=0
- 重开工程后独立新会话 DRC：仍 `passed:true`，PCB 保持 253,483 / `bd14d3b537af`（真持久化）
- 审批链 5 条连续：inspect → plan → await_confirm → apply(`approvedBy=human:weizhuo` + 一致 diffHash) → verify
- commit：`28fb2dc`

### 这轮学到的东西（都写进了代码与文档）

1. **`true` ≠ 落盘**。`importChanges` / `save()` 都可能报 true 而盘上没动；op 成功必须看 sha/size。
2. **verbose DRC 在 4.1.128 会挂死**：`check(true,false,true)` 曾 300s 超时（4.1.126 约 1s）。判定只用 bool 段，类别段独立会话 + 60s 预算，拿不到写 `null`。
3. **`waitForReady` 返回 true 不代表树就绪**：`getCurrentProjectInfo` / `getAllPcbsInfo` / 原理图页都需轮询。
4. **归档不能"先删再复制"**：曾因此覆盖掉一轮证据（不可恢复），已固化为唯一目录名纪律。
5. **`open --path` 的相对路径按客户端 cwd 解析**，必须转绝对路径，否则打开错误工程。

### 保留的失败记录（不删、不美化）

`case3-attempt1`（300s 超时）、`case3-attempt2`（import 报 true 未落盘 + verify 断链）、`case3-attempt3-cli-timeout`（verbose 挂死）、`case3-attempt4-import-no-save`（落盘判据拦下并回滚），以及 `diag-e` / `diag-2-128` 辅助实验证据。失败本身就是"判据有效"的证明。

### 未验证事项（如实留档）

- `sch_Document.save()` 是否需要：本轮 op1 的 SCH 已实测落盘（sha 变化），但未单独验证"不加 save 是否会丢"，记为**待独立复验**，不计为已验证。

---

## 交接 02：证据可视化、降门槛与两轮独立评审（2026-12-10）

**状态**：四批 commit 全部推送；闭环数字未变，新增能力均为只读/文档/脚本，不碰工程。
**性质**：参赛作品的能力扩展与质量加固。所有改动经"实现 → 换模型独立评审 → 修复 → 验证"闭环。

### 2.1 为什么做

骨架（人在回路 + 证据驱动 + 审批门禁）已在 12-09 闭环，但三个短板影响说服力与可用性：
① 证据是 JSON 文本，工程师不友好；② 三层配置门槛高，尤其"每个新窗口重新加载 Skill"；③ 声明的数字缺少自动化回归保护，两轮独立评审证明肉眼会漏诚信类问题。

### 2.2 交付批次（commit 链）

| commit | 内容 |
|---|---|
| `e2287db` | `scripts/report.py` 证据 JSON → 单页 HTML 报告；README 能力矩阵 / 5 分钟快速体验 / FAQ 8 问 |
| `0ccc9ad` | 第一轮评审修复（6 项，详见 2.3） |
| `dfa9ad4` | `apply.py --summary` 数字落盘、`report.py` 数字与前后截图对照、一键安装 + Skill 自动加载脚本 |
| `f040fb7` | 第二轮评审修复（12 项，详见 2.3） |

### 2.3 两轮独立评审挑出并修复的问题（诚信类优先）

让另一个模型以"独立评审"身份审查，不让它改代码，只报"通过 / 问题（文件:行号+原因+建议）"。两轮共挑出 18 项，逐条核实后全修，1 条误报（badge bool 上一轮已修，评审看旧行号）。

**第一轮 6 项**：
1. `badge(True)` 被当字符串 `"true"` 不在白名单 → `passed:true` 显示灰标。修：bool 先归一化。
2. 改前 DRC 按 `status=determinate` 上绿标，但 `passed:false` —— 绿标扣在失败检查上。修：按 `passed` 上色。
3. 本地 DRC 措辞用 `status=collected` 而非语义字段 `decision=advisory`。修：优先读 `decision`。
4. `categories` 含非字符串会 `TypeError`。修：`map(str, ...)`。
5. `collect_pending` 漏三种不确定来源（复验 indeterminate / categoriesError / diff 未实现 op）。修：补全。
6. **诚信问题**：README 与报告声称尺寸数字在 `tests/evidence/case3/`，实则该目录没有，真实数字在 DEVLOG。修：新增 `apply-summary.json`，如实标注 `sourceType=transcribed-from-devlog`（人工转录，非运行时落盘）。

**第二轮 12 项（摘录诚信与结构类）**：
1. **诚信红线**：报告无条件说"数字已按磁盘 sha/size 复核"，对转录数字是假断言。修：按 `sourceType` 分支——`apply-runtime` 才说复核，`transcribed` 明说"本次运行未复核，仅历史案例展示"。
2. **字段对齐**：`apply.py` 的 `diskChanged` 只有截取 12 位 sha 与单侧 size，报告兼容分支丢绝对值（setNoConnect 只显示 354339、importChanges 只显示 +9591）。修：补全套 `sizeBefore/sizeAfter/shaBefore/shaAfter/sizeDelta`。
3. **数值造假隐患**：`noConnectBefore/After` 曾硬编码 0/1。修：改为从文件真实统计 `NO_CONNECT` 数量，数量未增加即判失败。
4. **安装脚本可移植性**：PS5.1 `Set-Content -Encoding UTF8` 写 BOM 会让 Python 读 `env.json` 崩溃 → 改无 BOM `WriteAllText`；补 git 检查；doctor 从"只打印"改为解析校验 `ok/connected` 并写入 `doctorOk`；shell 版补 python3 检查 + Git Bash 路径 `cygpath` 转换。
5. **Skill 安装引用悬空**：装到 `~/.workbuddy/skills/` 后 `rules/`/`schema`/`tests/` 相对路径失效。修：SKILL.md 声明自己是契约层、相对路径以仓库根为基准、禁止复制规则与 schema 造成双重事实来源；安装脚本写 `_repo-pointer.json` 指针。
6. **失败残留**：apply 失败不清理旧 summary，同 case 重跑失败时旧成功数字被当本轮实测。修：失败即删除旧 summary。

### 2.4 新增的自动化回归

`tests/report_checks.py`（纯标准库）把两轮评审发现的诚信/健壮性问题固化为断言，防止后续改动退化：徽章 bool 上色、转录 vs 运行时措辞、两种 `diskChanged` 结构的 size/NC 对齐、无扩展名截图降级、`collect_pending` 三类来源。至此自检共三层：`schema_checks`(30) + `state_checks`(12) + `report_checks`（33，含第三轮新增的边界与样例防护）。

### 2.5 验证与留档

- 每批均跑 `py_compile` 全通过、`schema_checks` 30 项 / `state_checks` 12 例全绿、报告端到端生成 8 节、边界测试逐项通过。
- 报告样例：`tests/evidence/case3/report.html`。修复后转录数字明示"未复核"、改前 `passed:false` 红标 / 改后 `passed:true` 绿标、两组尺寸绝对值完整显示。
- 闭环数字未变：SCH 352931→354339、PCB 243892→253483、verify `passed:true`、diffHash `sha256:7264ab08…`。所有尺寸数字来自 DEVLOG 转录（`transcribed-from-devlog`），非运行时落盘，报告与 README 均已如实标注。
- 推送插曲：`f040fb7` 首次推送遇 `Empty reply`、重试 `502`，网络恢复后补推成功，本地与远端哈希一致。

### 2.6 第三轮独立评审（最严重：安装脚本根本跑不起来）

请另一个模型实际动手跑全套验证 + 独立评审，挑出 9 项，逐条核实后全修：

1. **一键安装脚本在 Windows PowerShell 5.1 上语法崩溃**（最严重）：两个 `.ps1` 是无 BOM UTF-8 + 中文注释，5.1 按 ANSI(GBK) 解码导致字节错乱。用 5.1 解析器实测 `install.ps1` 5 处错误、`install-skill.ps1` 1 处错误。修：两个文件改为 UTF-8 with BOM → 复验 0/0 错误。注意脚本自身要 BOM、写出的 `env.json` 必须无 BOM（Python 读 BOM 会崩），两者不矛盾。
2. **`install-skill.sh` 写坏 `_repo-pointer.json`**：heredoc 把 `cygpath -w` 出的 `C:\...` 原样塞进 JSON，反斜杠是非法转义（`json.loads` 报 Invalid escape）。修：统一把 `\` 转正斜杠（Windows 工具同样接受），天然合法 JSON。
3. **样例报告 `report.html` 仍是旧的大写 `passed:True`**：上一轮只改了脚本、重新生成时输出到临时目录，忘了覆盖仓库样例。修：重生成样例 + 在 `report_checks.py` 加"样例无大写 passed"断言，防再次漂移。
4. **`apply.py` pre-try 失败不清旧 summary**：diffHash 不一致、白名单拒绝都在 `try` 之前 `SystemExit`，不清理上一轮成功数字，报告会误读为实测。修：抽出 helper，这些路径也清理。注：`load_last_apply`（状态/批准字段不对）与快照已存在属"拒绝执行"而非"执行失败"，保留历史证据是合理的，未改。
5. **`report.py` 四处边界与措辞**：旧简写 size+sizeDelta 还原 sizeBefore（否则吞掉 243892）；NC 单侧不打 `0→None` 箭头；nested 非 dict 加兜底防 AttributeError；转录数据标题从"实测落盘数字"改为"历史案例数字（未复核）"；无 diskChanged 的 op 不蹭"已按磁盘复核"。
6. **测试自身 bug**：`test_html_has_all_sections` 把 apply_summary 传到了 `sources` 位置（位置参数错位），旧标题固定时没暴露。改用关键字参数；顺带新增边界断言，报告回归 25 → 33 项。
7. README 断言数 25 四处同步到 33；py_compile 命令补 bash/Git Bash 说明（PowerShell 不展开 `*`）。
8. `tests/state_checks.py` 的 `subprocess.run(text=True)` 固定 `encoding='utf-8', errors='replace'`，避免用户环境编码变量导致误判。
9. 评审环境限制（无 git/bash、/tmp 只读、沙箱 0700、PowerShell 通配符）均与代码无关，未采纳为代码问题。

第三轮经验：让评审模型**实际动手跑**比只读代码有效得多——前两轮只读挑出诚信问题，这轮实际执行挑出了"安装脚本在目标平台根本无法解析"这种致命但静态阅读发现不了的问题。

## 交接 05：第四轮自主复跑修复（本轮）

用户"继续修复"。全套自检先过（py_compile + bash -n + 30/12/33），再以找 bug 心态复查前几轮覆盖较少的状态机/plan/verify，发现并修 3 类真实缺口：

1. **plan 前置门禁太晚（已复现）**：`plan.py` 先写 `diff.json` 后检查当前状态，误跑一次 plan 即使被拒也会覆盖待批准方案、污染证据目录。改为先 `load_log → verify_chain → 确认状态为 inspect`，再生成/写 diff；复现脚本验证拒绝时输出目录为空。
2. **审批门禁只判空（安全缺口）**：`state.py check_apply_gate` 原来只检查字段存在，`approvalSource=auto`、`approvedBy=agent:self` 都能过。现按 schema 枚举校验来源、要求批准人必须以 `human:` 开头；`apply.py` 复用同一校验，防止 append 后被手工改写绕过。
3. **审批链不引用证据（诚信缺口）**：case3 五条记录 `evidence` 全为空，与 schema"所有判定必须可回溯到落盘文件"矛盾。`verify.py` 改为先把 `verify.json` 落盘、再把其 sha256 作为 `artifact` 证据写进状态条目（哈希链只追加，事后补不了）。真实 DRC 端到端验证：`verify` 条目已带 `evidence`，`state.py check` 通过。
4. **Windows 跨盘符边界**：上述证据引用在"仓库 D 盘 / 临时证据 C 盘"时 `relpath` 抛错，且 `artifact:C:/...` 的盘符冒号让 split/rsplit 都切错。改为 regex 结构解析（`state.parse_evidence`），路径如实保留绝对路径，测试覆盖盘符场景。

回归：state 12→15 例（新增 auto 来源、agent 自批、plan 拒绝不写 diff），report 33→37 项（新增证据引用格式与盘符解析），schema 30 不变；真实 DRC 复验 `passed:true`。README 自检数与门禁/证据说明同步。

## 交接 06：第五轮独立评审（DeepSeek 新窗口实跑）修复

用户让 DeepSeek 在新窗口重新评审 commit 6ef48e3。这次它实际执行命令 + 自带 probe 脚本，挑出的问题质量很高，逐条核实后按"真问题全修 / 边界诚实化 / 误报不采纳"处理：

**必修（已修）**
1. **verify.json 缺 status/action（本轮最严重，是上一轮我自己引入的回归）**：上一轮把 verify.json 落盘提前到追加状态之前，却没把判定字段一起提前，导致新落盘的证据文件没有 status/action；仓库旧样例恰好有这两个字段，正好掩盖了回归。重构为纯函数 `verify.decide(drc, channel)` 先算 status/action/states 再落盘→算 sha→追加状态，新增断言覆盖三种判定。假 DRC 端到端验证：落盘文件含 status=pass/action=verify，证据 sha 与文件一致。
2. **diffHash 不绑定顺序（安全缺口）**：`state.diff_hash` 原来对 changes 排序后哈希，正序/反序 hash 完全相同；而 apply 明确按给定顺序执行。agent 可对调 op（如 importChanges 挪到 setNoConnect 前）而批准 hash 不变，执行语义被改变。改为保留数组原顺序哈希；另留 `diff_hash_legacy()` 仅供复核历史日志，不用于新方案。
3. **append 不校验 --from 与当前状态**：`cmd_append` 只用 --from 查 (from,to) 白名单，不核对链上真实末状态。在 verify→inspect 后 append `--from await_confirm --state apply` 会成功写入但链被写断。改为 --from 必须等于末状态。
4. **Ctrl-C 不回滚、不写 aborted**：apply.py 只 `except Exception`，KeyboardInterrupt 继承 BaseException 被跳过，留下半写入工程和停在 apply 的链。改为 `except BaseException`，回滚+写 aborted+返回 130，新增 interrupted 字段。
5. **evidence 的 sha 无人校验**：state check 只解析格式、只校验哈希链，写假 sha 也能过。新增 `check --verify-evidence`，重算每条 evidence 文件 sha256，缺失/不匹配报错（返回 2）；默认不启用，保持历史兼容。
6. **旧 summary 在快照冲突时残留**：snapshot() 在 try 之前，目录已存在的 pre-try 失败没清旧 summary，report 会当成实测。补 try/except SystemExit 清理。
7. **报告章节编号重复"七"**：对照图与时间线都用"七、"，传 --before/--after 时重复。对照图改"八、"，新增编号唯一性断言。

**边界诚实化（不改代码，改文档措辞）**
- README 原写"agent 自批会被双重拒绝"是夸大：CLI 无身份认证，`human:` 只是格式约束，能敲命令者可写任意人名。改为明确"防漏批/跳批，不防有权者伪造批准"，并给出外部抗抵赖建议。
- README 与能力矩阵原写"哈希链防篡改"是夸大：无密钥 SHA-256 不防有权重写（改内容+重算整条链）。改为"可发现朴素改写"，FAQ 新增问答说明边界。
- schema note 原写"await_confirm 必带批准信息"与实际不符（批准字段在 apply 条目），改正。
- README 开头"6 个脚本"实为 7 个、目录树漏 eda_cli.py，补齐。

**误报（评审自己也排除，未采纳）**：plan 前置门禁有效、parse_evidence 盘符解析正确、内容改动被 diffHash 拦住、字面量 agent:self/auto 确实被拒、/tmp 沙箱限制。哈希链整体重写建议加 HMAC/外部锚点：需密钥管理，超出本项目范围，按"诚实标注边界"处理而非加伪安全。

回归：schema 30 不变，state 15→19 例，report 37→46 项；py_compile 全过；假 DRC 端到端确认 verify.json 含判定字段。README 数量与 FAQ 同步。

## 交接 07：replacePart 补齐 + 本机真实落盘验证（2026-12-10）

用户提"能改这个功能没实现"，复查发现官方其实有 `SCH_SourcePrimitiveComponent.replace`（public, v4.1.83+, CLI 推荐），是 api-names.md 漏记——我先前判断"无法实装"是错的，已纠正。给 DeepSeek 下受控 MVP 指令（libraryUuid/name 必须人工提供，agent/LLM 不得自选料号），它改了 7 个文件；我逐条复核后在本机真实客户端实测。

**DeepSeek 改动（复核通过）**
- `apply.py`：新增 `_op_replace_part` handler，替换 ALLOWED_OPS 里的 `_not_implemented`；沿用既有门禁（两屏障 + 磁盘 sha/size 判据 + 失败回滚）。
- `decap.py`（新增）：去耦电容"建议+定位"，status 恒为 suggest-only，不调 add（add 会改 Unique ID 破坏 PCB 关联）。
- `check_project.py` +12：新增 `--netlist`。
- `tests/apply_checks.py`（新增，23 项）、`tests/case4.md`（新增）、README/api-names 同步。
- 五层自检全绿：schema 30 / state 19 / report 46 / apply 23；py_compile、bash -n 全过。

**本机真实实测（lceda-pro 4.1.128，客户端日志权限故障已先修复）**
- 先修了一个客户端故障：`logs\logs` 是 0 字节文件占位（本应是目录），导致 EPERM；停进程 + 改名 logs.broken 后重启恢复。
- 成功路径：R1 → 官方库 10K（R0805），`replaced:true`、`changed=true`、两屏障 ok，SCH sha `c16e19ea→2e93d7fb`、size `352,931→394,398 B`。
- 拒绝路径：R1 → PX9210K（BGA-96，引脚不兼容），返回 `REPLACE_REJECTED`「引脚号集合不一致」，handler 抛错，工程 sha/size 执行前后完全一致（零改动）。
- 两个已踩并记录的坑：`get` 的 `properties.Name`（"RES"）填 name → DEVICE_AMBIGUOUS；`properties.Device`（UUID）填 name → DEVICE_NOT_FOUND。正确来源是 `eda.lib_Device.search()` 返回的 libraryUuid+name（运行时小写域 lib_Device，冷启动需重试）。这些已写进 api-names.md 与 case4.md。

**文档诚信**：实测后把 README/api-names/case4 里所有"待实测/未实测"改为"已实测落盘"并填真实数字；没有把未跑的完整 state 审批链谎称跑过（case4.md 明确边界）。

**教训**：判断"能不能实装"必须查客户端真实 API 清单（`lceda-pro doc api`），不能只看项目已有的 api-names.md——它会滞后。之前漏记 replace 导致误判。


## 交接 08：DFM-SLK 丝印压焊盘确定性检测落地（2026-12-10）

用户"请继续完成未完成的任务"。真正悬而未决的是用户反复提的 PCB 几何/丝印能力——此前因判断"本地 `.epcb2` 坐标变换不可靠"而撤回。本轮决定不放过硬做，而是把坐标链彻底查清，结论是**此前判断为误判**，丝印压焊盘（DFM-SLK，`rules/dfm.json` 里本就标 `deterministic-script`）可以可靠实现。

**关键发现（纠正误判）**
- `.epcb2` 是行式 `{"head"}||{"attr"}`，按 `DOCHEAD` 切块，每块 `docType` 为 FOOTPRINT/DEVICE/PCB。
- 组件↔焊盘绑定是文件内权威数据：`PAD_NET.id=["PAD_NET",组件ID,引脚号,焊盘局部id]`，不是命名规律猜测。
- 引用链：`COMPONENT.DeviceName.uuid` → DEVICE 块 `META.attributes.Footprint` → FOOTPRINT 块局部几何。
- **丝印压焊盘是封装内部相对关系，组件平移/旋转不改变它，直接在封装局部坐标判定即可，无需绝对坐标变换**。此前"41 处假阳性"的真正原因是把不同 FOOTPRINT 块里同名图元（`e1` 重复 4 次）混在一起比——不是坐标系问题。
- 单位 = mil，与 `dfm.json` 的 `silkscreenToPad=4` 对齐。

**实现（scripts/pcb_silk.py，纯标准库、只读）**
- 按 FOOTPRINT 块隔离解析 PAD 与 layer 3/4 丝印 POLY；线段到焊盘矩形最短距离 + 丝印半宽 < 阈值 → 违规。
- `POLY.path` 有 `"L"` 与 `"ARC"` 两种命令。首次跑仍报 3 处，深挖发现 ARC 后是未公开的弧参数，我的解析器把 `-90` 当坐标 → C0603 两处假阳性。修正为跳过 ARC 并计数记账（宁可漏报不误报），剩 1 处。
- 边界诚信：全圆弧丝印的适用封装判 `indeterminate` 不判 pass；旋转焊盘 `padAngle≠0` 用 AABB 偏保守，标注 `rotatedPads` 需人工复核；无 .epcb2 / 无适用封装一律 `indeterminate`，不默认通过。
- 接入 `check_project.py` 为 `dfmSilk` 字段（附证据 sha256），默认开启、`--no-silk` 可跳过；不覆盖客户端 DRC 的顶层判定口径，避免回归。

**验证**
- 真实 case5：阈值 4 mil 下恰好 1 处真阳性（LED0603 丝印竖线 x=-19.69 压在左焊盘 x∈[-47.8,-14.4] 内约 5.3 mil）；41→1，假阳性消除。
- 构造干净工程（把该丝印线移到 x=-60）判 pass、0 违规——证明非零非恒定，真在做几何判定。
-  ARC 单元、阈值覆盖、不存在路径降级、无硬编码路径等共 25 项回归（`tests/silk_checks.py`）全绿。
- 端到端：带客户端跑 `check_project.py`，`inspect.json` 的 `dfmSilk` 字段 status=fail/violations=1/decision=deterministic-script，raw 证据与 sha256 齐备。
- 五层自检：schema 30 / state 19 / report 51（新增 5 项丝印渲染断言）/ apply 23 / silk 25 全绿。
- 报告层 `report.py` 增 `render_silk()`，把 `dfmSilk` 的违规表格与 indeterminate 待确认呈现出来；旧报告无该字段时不渲染空节。

**边界（诚信）**：本次落地的是"能报"（确定性只读判定），不是用户最初想要的"直接在 PCB 上编辑几何/丝印/板框"——后者仍受客户端 beta 写 API（`pcb_PrimitiveString.create/modify` 崩溃）所限，未改。自动避让（`pcb.silkAvoid` 等）仍为占位。


## 交接 09：按第二轮评审补独立 CLI / 降级标注 / CI / 审批上下文（2026-12-11）

用户贴来一份新评审（基于 12-09 commit），列 6 方向 + P0/P1/P2 优先级，并选择"全部可做的"。评审开头说的 replacePart/DFM-SLK/五套回归/HTML 报告其实都已落地，故本轮只做真正未做的方向。

**前置核查**：实跑五套回归，确认全部纯本地（只用标准库 + 本地文件），客户端依赖只在 `tests/case*.md` 的真实落盘验证里——这是 CI 编排的依据。

**1. 独立 CLI（jlc-review.py，44 项回归）**
- 六个子命令 check/plan/approve/apply/verify/log；只做参数转发 + 友好提示 + 防后门，不重造判定逻辑，故与底层脚本行为恒一致。
- 防后门：`--force/--yes/--skip-approve/--no-approve/--auto-approve` 一律拒绝；approve 必须 `human:` 主体 + diff-hash + 合法 approval-source + target。
- 不依赖 DSH/WorkBuddy 宿主自动加载——消除"配好了新窗口不认识 Skill"的最大体验断点，同时打开 CI 入口。
- `log` 子命令对真实 case3 决策日志冒烟通过。

**2. 占位 op 提前降级标注（plan 20 项回归）**
- `plan.py` 增 EXECUTION 表：9 个 op 登记为 auto(4)/advisory(1)/manual-only(4)；`build_changes` 给每条变更打 `execution`/`autoExecutable`/`executionNote`。未登记 op 保守降级 manual-only，不谎称可自动。
- `report.py` 的 `render_changes` 按三态分区着色（可自动修复/仅建议/需手动），旧 diff 无字段时按 op 名推断向后兼容。
- README 明确排期：本届只承诺两个 ✅（replacePart/DFM-SLK 已交付）与能报类检查；5 个 ⚠️ 明确不在本届范围（PCB beta 写 API 崩溃非用法问题），FAQ 增"怎么提前知道哪些能自动改"。管理预期，减少"走到 apply 才 aborted"的挫败。

**3. 最小 CI（.github/workflows/ci.yml）**
- push/PR 到 main 自动跑 7 套纯本地回归。**修了一个 CI 假绿**：silk_checks 原依赖仓库外的 `jlc-practice_tmpcases/case5.eprj3`，CI 上不存在会静默 SKIP 返回 0；改为优先用已入库的 `examples/li-ion-555-breathing.eprj3`（与 case5 PCB sha 相同 `d096c5e7…`），找不到才回退旧路径，找不到则 FAIL 不 SKIP。
- README 增"CI 覆盖范围（自动）/需本地客户端环境（手动）"对照表。

**4. 审批门禁加固（state 25 项回归，原 19）**
- apply 条目增 `environment`（tty/hostname/pid/python/tsMonotonic），纳入 entryHash，故篡改会被链校验发现（回归已验）；历史日志无此字段不受影响（哈希按条目自身内容算）。
- 时间戳单调性：墙钟回拨拒绝追加；用 datetime 比较而非字符串（跨时区正确）。
- schema 增可选 environment 定义（不入 required，兼容历史）。
- README FAQ 补"外部审批锚定：可复制做法"——把 apply entryHash 锚到签名 commit（`-S`）或 external-ticket 审批单，附核对命令；并如实重申无密钥哈希链不防有权重写、environment 不是身份认证。

**5. 规则覆盖对照 + 交付指引**
- README 增"规则覆盖对照"表：逐维度列"查了什么/没查什么"，明确不承诺官方 Skill 的 55 条接口级规则，建议把官方 skill 作前置检查层、本作品专注"发现问题后的安全改版闭环"。
- 验收表第 9 项演示视频降为 🟡（分镜已入库待录），README 增 6 段分镜要点；DSH 自动加载实测给出 4 步判定流程，强调独立 CLI 是不依赖该机制的兜底。

**验证**：7 套回归全绿（schema 30 / state 25 / report 51 / apply 23 / silk 25 / cli 44 / plan 20）；端到端 apply 条目 environment 正确落盘（tty/hostname/pid/python/tsMonotonic）且链校验通过、external-ticket 来源可用。

**自查补修（写完复核指令前自己挑刺发现）**：CLI 的 approve 示例命令缺 `--approved-by`，而底层 `state.py` 的 apply 门禁强制该字段——照文档抄会失败。修 `build_command`：approve 缺省 `--approved-by` 时用 `human:` actor 自动补齐（显式 given 优先、不重复），cli 回归 42→44 项，并端到端验证 approve 成功落盘、`approvedBy=human:alice`。这类"文档示例与底层门禁不一致"正是独立复核要重点查的。

**仍未做（诚信边界，未声称完成）**：直接在 PCB 上编辑几何/丝印/板框仍受客户端 beta 写 API 崩溃所限；演示视频与 DSH 自动加载实测需本人/环境配合，本轮只交付分镜与步骤。


## 交接 10：按 DeepSeek 独立评审修 P0/P1/P2（2026-12-11）

用户把独立 DeepSeek 评审结果（10 张截图）发回。它用 Python 标准库解析 .git 还原 diff（本机无 git），实跑七套回归，结论「有条件可交付」：代码主体诚实、无占位冒充/无夸大安全，但有两处 P0「照文档抄命令跑不通」，正是我上一轮自查补修的同类。本轮全部修复。

**P0（2 项，均已实跑修复）**
- P0-1 `jlc-review.py` docstring 第 19 行 approve 示例缺 `--approval-source`，照抄 exit 2 → 补上；cli_checks 加「--help 示例参数须齐全」断言。
- P0-2 README「外部审批锚定」三条命令全跑不通：① `python -c "..." <file>` 把文件当 stdin 重定向、`sys.argv[1]` 取不到 → 改为位置参数 `"$LOG"`；② `json.load(open(...))` 缺 `encoding='utf-8'`，Windows GBK 遇中文 note 抛 UnicodeDecodeError → 补上；③ 2b 顺序矛盾（批准后才取 entryHash，却又再 approve）→ 重构为按时间顺序：先 approve（external-ticket）→ 再取 apply entryHash → 再签 commit。用含中文 note 的真实日志端到端复验通过。

**P1（5 项）**
- P1-1 `approve --help` 被门禁拦截 exit 2 → main() 把子命令 `--help` 提到 build_command 之前直接透传底层，八个子命令 help 全 exit 0。
- P1-2 README 路径 B「六条命令」缺 init/inspect 无法闭环 → 给 CLI 加 `init`/`inspect` 两个子命令（state init / append inspect），路径 B 补成八步有序命令，端到端跑通 init→inspect→plan→approve。
- P1-3「agent 不得自批」是文案非实现 → 收敛措辞为「actor 必须 human: 前缀（格式约束，无身份认证；防漏批不防伪造）」，CLI 错误文案/README 同步，不夸大。
- P1-4 schema 的 id pattern `{6,32}` 与 state.py 生成的 `e001`（4 位）矛盾、且 schema 从未被运行时校验 → pattern 放宽为 `{3,32}` 与实现对齐；schema description 明确「文档性契约，运行时由 state.py 强制，不引入 jsonschema」。
- P1-5 cli_checks 只测字符串拼接、抓不到 P0 类错误 → 加 4 组 subprocess 级用例：--help 示例、子命令 help、approve 缺参、端到端落盘链。cli 回归 44→82 项。

**P2（有价值项全做）**
- tsMonotonic 恒 true 零信息量 → 改为 `tsSkewSec`（与上条的真实偏移秒数），schema/测试/README 同步；跨时区回拨补测（防「解析失败恒 true」蒙混）。
- report.py 不再盲信 diff 的 execution 字段 → 按 op 名权威复算（手工改 diff 把 silkAvoid 标 auto 仍渲染为需手动），plan_checks 加防伪造断言。
- plan.py diffHash 复算读回落盘文件（验证序列化无损）；plan_checks 加 EXECUTION 与 apply.ALLOWED_OPS 集合对齐断言。
- apply_checks 的 `is not _not_implemented(...)` 恒真断言改为 `__name__` 检查；report_checks 样例缺失改显式 SKIP 不静默假绿。
- CLI `_flag_value` 支持 `--flag=value`（原会静默覆盖用户显式 --approved-by）；后门黑名单补 `--no-verify` 与 `--force=value` 形式；删未用 argparse。
- CI 注释六套→七套、state 19→28；silk fixture 的 PCB sha256 写成断言（d096c5e7…），把 README 宣称变可复核回归。

**最终验证**：七套全绿 schema 30 / state 28 / apply 23 / report 51 / silk 26 / cli 82 / plan 24；py_compile 通过。

**仍未做（边界不变）**：直接编辑 PCB 几何/丝印/板框仍受客户端 beta 写 API 所限；演示视频待本人录、DSH 自动加载待实测。本轮无新增夸大。


## 交接 11：DeepSeek 第二轮复核（可交付）后的契约/文档/断言打磨（2026-12-11）

用户发回 DeepSeek 第二轮复核（10 张截图）。它用自研 .git 解析器还原 d8557d8..00f6289 的 14 文件/1102 行 diff，实跑七套回归与我给的数字逐个吻合，还做了变异测试（故意注入 P0-1/P1-1 回归，验证新用例真会变红）。结论「**可交付**」：P0=0，上轮 2 个 P0 实证修好、新增回归不是摆设；列 1 个 P1（建议修，非阻断）+ 9 个 P2 打磨项。本轮全部处理。

**P1-1（schemaVersion 契约自相矛盾）**
- DeepSeek 指出：schema 声明「结构不兼容变更须递增版本」，但 environment.required 把 tsMonotonic 换成 tsSkewSec 且 additionalProperties:false，对 12-11 当天用旧版落盘的日志是不兼容变更，而 schemaVersion 仍是 1.0.0。
- 采用方案①（不改版本号）：environment.required 降为 4 个稳定字段（tty/hostname/pid/python），tsSkewSec 与 tsMonotonic(deprecated) 均列为可选且可并存。这样新旧日志都合法，无「缺 tsSkewSec/多 tsMonotonic」矛盾，向后兼容。schema description 写明理由。

**P2（9 项全处理）**
- P2-1 子命令 --help 原只发 `state.py --help`（顶层列表），init/inspect/approve/log 看不到本子命令参数 → 改为带 prefix[0]（state.py 的 init/append/check）转发；实测 inspect --help 含 target-kind、init --help 含 project-path、log/approve help 均 exit 0。
- P2-2 README 锚定块示例 LOG 指向已完成 verify 的 case3 日志（照抄 step1 状态不符被拒）→ 改为 `$WORK/log.json` 占位 + 明确警告；P2-文档#7 同步改措辞为「必须先换第 0 步值」。
- P2-3 SKILL.md:56 补「human: 只是格式约束、无认证、防漏批不防伪造」边界；:136 case1~case3 改 case1~case4。
- P2-4 report.py:205 说明列原信任 diff 的 executionNote（伪造文本能与 warn 徽章并存误导审批）→ 改为按权威 mode 生成说明、绝不读 executionNote；rationale/note 仅作改版理由附加。plan_checks 加断言。
- P2-5 report._AUTHORITATIVE_MODE 第三份能力表无一致性断言 → 加与 plan.EXECUTION 逐 op 比对断言。
- P2-6 report_checks 样例缺失 SKIP 仍绿 → 样例已入库，改硬断言（缺失即失败）。
- P2-7 schema_checks 未覆盖本轮 schema 变更 → 补 4 条（id 正则 {3,32}、environment.required=4 稳定字段、tsSkewSec 为 number、tsMonotonic 保留兼容）。
- P2-8 README 路径 B 标明「init/inspect/plan/approve/log 五步无客户端可跑，check/apply/verify 需客户端」。
- P2-9 inspect 命名澄清：只写审批链状态，真正检查是 check（并入路径 B 说明）。
- P2-文档#1 README:548 原称 51 项 report_checks「含执行能力分区」，实际断言在 plan_checks → 更正描述。

**额外自查（变异测试发现并修复）**
- 我给 P2-4 加的一条断言 `check('当前不可自动执行' in silk_row[0])` 是**恒真断言**——该文本同时出现在徽章 label 里，reason 被篡改也会通过。变异测试（把 report 改回盲信 executionNote）暴露后，改为只取最后一个 `<td>`（说明列）断言，双向验证：变异版会变红、正常版通过。这正是 DeepSeek 反复批评的假断言类型，自查堵住。

**最终验证**：七套全绿 schema 34 / state 28 / report 52 / apply 23 / silk 26 / cli 82 / plan 37；py_compile 通过；P2-4 修复经变异测试双向证明有效。

**仍未做（边界不变）**：直接编辑 PCB 几何/丝印/板框仍受客户端 beta 写 API 所限；演示视频待本人录、DSH 自动加载待实测。DeepSeek 声明的评审环境限制（无 git/WSL、无 lceda-pro、CI 未在真实 Linux 跑过）如实保留。


## 交接 12：DeepSeek 第三轮（收敛）复核后的收尾（2026-12-11）

用户发回第三轮复核（7 张截图）。结论「**可交付，可以结题**」：P0=0，上轮全部 P1/P2 已修且经校验器/变异测试双向证明；仅指出 1 个本轮引入的 P1 与 2 个文档 P2。按「能做的全做」全部处理：

**P1-1（report.py:217 非字符串 rationale 崩溃）**
- 根因：`reason = authoritative + ("；理由：" + why if why else "")`，而 diff.json 是明文、`plan.build_changes` 不校验 rationale 类型；数字 / 数组 / dict 会一路传到报告渲染抛 TypeError，审批人看不到方案视图。
- 修复：拼接前 `str(why)` 归一；`rationale` falsy 时仍回退 `note`，两者皆空不出现「理由：」前缀。report_checks 新增 10 条断言（4 种非字符串类型 + 回退 + 空值），52 → 62 项。
- 变异验证：在内存中把修复行换回旧写法，`rationale=123` 确实抛 `TypeError: can only concatenate str (not "int") to str`，证明新断言有判别力、不是假绿。

**P2（两份文档措辞纠偏）**
- README:182 原称无客户端时 check「不会产出 inspect.json」→ 改为「仍会落一份 status-blocked 的 inspect.json（不是有效检查结果），plan 会拒绝它」；同段「CI 即跑这五步对应的回归」→ 改为「CI 覆盖 init/inspect/plan/approve 四步真实执行；log 只有 --help 用例」。顺带修正 :184「check/plan/log 不需要客户端」的不一致表述。
- README:354 锚定模板里的 `$WORK` 全文未定义 → 模板新增 `WORK="/path/to/your/project"` 变量行，照抄即可用。
- README/CI 中报告回归计数 52 → 62、七套合计同步 34/28/62/23/26/82/37；报告回归说明补「非字符串 rationale 不崩溃」。

**最终验证**：七套全绿 schema 34 / state 28 / report 62 / apply 23 / silk 26 / cli 82 / plan 37。P1 修复经变异测试双向验证。

**仍未做（边界不变）**：PCB 几何/丝印/板框直接编辑仍受客户端 beta 写 API 限制；演示视频待本人录制；DSH 自动加载待实测。评审方声明的环境限制（无 git/WSL、无 lceda-pro、CI 未在真实 Linux 跑过）继续如实保留。


## 交接 13：按用户「代码/规则/测试先做」落地三项能力（2026-12-11）

用户确认先做代码/规则/测试类，不做视频（只能本人录）、不提供供应链真实数据、未授权复测客户端 beta 写 API。本轮交付三项：

**1. 安装自检（DSH 侧可复核的“装好了”）**
- 新增 `install/selftest.py`（纯标准库）：检查 Skill 本体/reference/`_repo-pointer.json` 是否指回当前仓库、仓库侧规则/schema/脚本/测试/START_PROMPT 是否齐全；`--run-tests` 连带跑七套回归；输出 JSON（含 `dshAutoLoadVerified:false`），`--out` 可落盘证据，失败退出 1。
- `install/install-skill.ps1/.sh` 结尾把 `python install/selftest.py --run-tests` 写成正式安装步骤；README 第二层安装与 DSH 实测步骤同步。自检**不冒充**宿主自动加载已验证——那仍需新窗口实测。
- `tests/cli_checks.py` 补 5 条（安装齐全 ok、指针错仓库失败、Skill 缺失失败、不冒充自动加载、字段结构），82 → 87。

**2. 只读 DFM 几何测量（线宽/间距/孔径/板边距）**
- 新增 `scripts/pcb_dfm.py`：复用 `.epcb2` 解析约定，从 PCB 文档块取铜线（LINE，顶/底/内层）、过孔、孔直径与 OUTLINE 层 `BOARD_OUTLINE` 板框；输出每项实测最小值、阈值、命中数、证据 SHA 由 check 阶段落盘。几何函数含点-线段距离、线段-线段距离（含相交判定）。
- **判定口径诚实**：`decision=local-readonly-advisory`、`authoritativeDecision=client-drc-authoritative`。DFM-CLR/TRK/EDG/DRL 的最终 pass/fail 仍只认 `pcb_Drc.check`；本脚本只给线索，绝不写成 fail。缺板框/缺阈值/单位非 mil → `indeterminate`，不默认通过。
- `check_project.py` 新增 `--no-dfm`（默认开启）；结果落 `dfmGeometry` 与 `dfm-geometry.json`。`report.py` 新增 `render_dfm_geometry` 与待确认区块；`rules/dfm.json` 增 `localReadonly` 元数据；`SKILL.md` 判定口径表同步。
- `tests/silk_checks.py` 补 20 条（真实 fixture 实测值、阈值覆盖、缺板框 indeterminate、构造窄线/小孔、报告展示与来源无绝对路径），26 → 46。

**3. `sch.addDecap` 从“只出建议”增强为“建议 + 安全手动清单”**
- `decap.py` 每个 finding 附 4 步手动清单（放置/Import Changes/Original ID 冲突处理/重跑 check-verify）与 `whyNotAuto`（Unique ID 关联风险）；**不调用 add、不写工程**。
- `plan.build_changes` 为 addDecap 附 `manualSteps`/`whyNotAuto`（提案自带清单时保留，非列表归一防崩溃）；`report.render_changes` 在说明列展示清单与不自动原因，执行能力仍按 op 从权威表复算（不读可伪造字段）。
- 修 `collect_pending` 把 addDecap 误写成“占位、走到会 aborted”的不诚实文案，改为 advisory 手动事项；`tests/plan_checks.py` +5、`tests/report_checks.py` +4。

**最终验证**：七套全绿 schema 34 / state 28 / report 66 / apply 23 / silk 46 / cli 87 / plan 42；`py_compile` 全过；安装自检用真实仓库 + 临时 Skill 目录实跑 `ok:true`。CI 名称与 README 所有计数同步。

**仍未做（边界不变）**：视频待本人录制；DSH 自动加载待新窗口实测；供应链需真实 BOM 快照；PCB 几何/丝印/板框直接编辑与 beta 写 API 复测需用户授权客户端；叠层/阻抗缺真实工程参数仍为 indeterminate。


## 交接 14：接口级确定性规则 + 批准失效标记（2026-12-14）

用户发回新一轮长评审，建议三条：P0 移植 8–10 条接口级规则、P1 字节级恢复+前后视觉对照、P2 批准失效上下文哈希。先核对现状并指出两处前提偏差，再按评审自己给的优先级做 P0 + P2，P1 只给接口约定不擅自动执行链路。

**评审前提核对（不照单全收）**
- 「当前检查链路已经在解析网表，工程量很小」不成立：只有可选 `--netlist` 喂给 `decap.py` 的极简结构（`parts/pins`），没有阻值/容值/引脚角色/器件类型。P0 的真实工程量在**扩展网表契约**。
- 「审批拒绝分支」不成立：本项目是「先批准后写入 + 失败自动全量回滚」，没有 traceforge 那种「agent 回合已写 → 用户 reject」的状态；且 `.eprj3` 不是 KiCad 文本格式，做不了文本 diff 与高亮渲染。P1 需先变更「拒绝」语义，属执行链路改动，暂不动。
- P2 与架构最契合：schema 是 `additionalProperties:false` + `schemaVersion=1.0.0` 不兼容升版契约，新字段必须可选（复用 `environment` 模式）。

**P0：10 条接口级确定性规则**
- 新增 `rules/interface.json`：10 条规则（I2C 上拉、复位上拉、复位接死电平、BOOT 悬空、晶振负载电容、UART 交叉、USB-C CC、SWD 对、CAN 终端、ESD），含阈值、decision、证据六要素契约与 netlist 可选字段约定（`pinRoles/value/type/params`），旧 netlist 结构向后兼容。
- 新增 `scripts/interface_check.py`：纯标准库网表索引（net→引脚成员、角色索引、悬空引脚单独索引）、`parse_value` 支持 10k/4.7K/22pF/100nF 等、9 类检查实现。**每条命中必须带齐 `ruleId/net/designators/pins/expected/actual`**，缺任一即丢弃并降级 `indeterminate`；信息不足（缺阻值/容值/引脚语义）同样降级，绝不误报 fail；advisory 规则不产卡片。
- `check_project.py` 加 `--interface-rules` / `--no-interface`，有 `--netlist` 时采集 `interfaceChecks` 并落 `interface-checks.json`（附 sha256）；无网表显式 `indeterminate`。顶层 status 仍只由客户端 DRC 决定。
- `plan.py` 新增 `build_evidence_cards()`：复校 ruleId 白名单（须是引擎输出中 `fail` 且 `deterministic-script`）与六要素，通过的卡片写入 diff 的**独立只读字段 `evidenceCards`**，不进 `changes`、不影响 `diffHash`、不参与写入。`report.py` 新增 `render_evidence_cards()` 与待确认降级项、时间线展示 `contextHash`。
- 自查修复：初版 `Index` 会跳过「pinRoles 标了但无网络」的引脚，导致 BOOT 悬空规则永远检不到；改为 pins 与 pinRoles 并集建索引，悬空成员只进 roles 不进 by_net，并在各规则里跳过空网络。

**P2：批准失效的上下文哈希标记**
- `.review/decision-log.schema.json` 增加**可选** `contextHash`（`sha256:<64hex>`），不进 `entry.required`、不动 `schemaVersion`，历史日志无此字段仍合法；纳入 `entryHash` 后篡改会破坏哈希链。
- `state.py` 新增 `context_hash()`（工程 `.esch2/.epcb2/.json` + `rules/*.json` 内容摘要）、`context_status()`（`verifiable`/`stale`）；append 写 `apply` 条目时落锚点；`check` 输出 `currentContextHash/staleCount/staleApprovals`；新增 `context` 子命令。
- **诚实边界**：`stale` 只建议重新确认，不改变链合法性、不强制撤销；工程目录不可定位时 `currentContextHash=null` 且 `verifiable:false`，不误报失效。报告只展示当时的上下文哈希，不自行判定失效。

**P1（未实现，接口约定）**：若后续要做，需要 ① 定义「拒绝」入口（目前只有 approve 门禁拒绝与 apply 失败回滚）；② 恢复函数返回 `restored: byte-exact | partial`，partial 需按快照与当前文件的逐字节差异判定"用户手动修改"并保留；③ 前后对比图需外部渲染来源（客户端截图或导出），`.eprj3` 无文本 diff。这三项都要动执行链路语义，需用户确认后再做。

**回归**：新增 `tests/interface_checks.py`（50 项），CI 加第 8 套；selftest 的 TEST_SUITES 同步。README 原有一句「不声称覆盖接口级规则集、不是确定性规则引擎」已不真实，改为「只移植 10 条，不声称覆盖官方 55 条全集」；能力矩阵、判定口径表、路线图、文件树、自检命令与所有计数同步（八套：`34/28/66/23/46/87/42/50`）。`SKILL.md` 判定口径表补接口级行。

**仍未做**：视频、DSH 新窗口实测、供应链真实快照、P1 字节级恢复与视觉对照、PCB beta 写 API 复测（需用户授权客户端）。

---

## 交接 15：客户端 beta 写 API 复测（2026-12-14 00:22–00:26）

**授权与范围**：用户明确回复「授权复测 beta 写 API」。范围仅限**复测 + 证据归档 + 过期文档纠偏**；不改 `apply.py` 白名单、不改 `plan.py` 的 `EXECUTION` 语义、不实装任何自动改版 op。用 `examples/li-ion-555-breathing.eprj3` 的临时副本作靶子，正式工程与系统 ACL 均未触碰。

**环境**：用户启动并登录 GUI 客户端后 `doctor` 由 `connected:false` 变为 `ok:true / connected:true / bridgeVersion:4.1.128.eafc08c8 / versionMatch:true / resultChannel:true`；`open --headless true` → `invoke --code-file` 三段 → `session close --destroy`；复测后 doctor 仍全绿，客户端未崩溃。API 签名取自 `doc api --class-name PCB_PrimitiveString`（`callPath=pcb_PrimitiveString`，6 方法全标 beta），参数直接用官方示例。

**三段结果**（原始信封、脚本、文件哈希状态全部归档在 `tests/evidence/beta-write-api-retest-2026-12-14/`）
1. `create / modify / get / getAll`：13.279s 全阶段 ok，`getAll` 0→1，`get` 读回 text=`JLC_BETA_RETEST_UPDATED`、fontSize=60。**但 5 个文件 sha256 与基线全同、size 变化全为 0** —— 再次实证「API true 不等于落盘」，只改内存文档模型。
2. `pcb_Document.save()` + `waitForAllDocsConsistent` + `waitForPersistReady`：542ms 全 ok。真落盘：`pcb/PCB1.epcb2` 243892→244243（+351），sha `d096c5e7…`→`1c011b05…`；工程清单文件 sha 亦变；`.epcb2` 含新文本 1 次、不含原始文本，副本仍可被 `pcb_dfm.py` 解析。
3. `delete([id])` + `save()`：426ms 全 ok，`deleted:true`、count 1→0、字符串 0 次；但 `.epcb2` size=243950（比基线 **+58**），**未回到原始字节**。这条要留给 P1：不能假设「删掉自己加的图元」等于字节级还原。

**结论与纠偏**：在 4.1.128.eafc08c8 上 `pcb_PrimitiveString` 的 create/modify/get/getAll/delete 均可用且不崩溃，配合 `save()` 能真实落盘。此前多份交接里「CLI/GUI/参数调整均复现崩溃、非用法问题」的陈述在本环境下**已不成立**；本条说明推翻关系，**历史条目保留原文不改写**。`README.md` 能力矩阵两行、排期口径与 `scripts/plan.py` 三条 `manual-only` 展示文案据此改为「op 未实装；beta 文本图元 API 已复测可用但未开放白名单」，占位状态本身不变。

**不夸大的边界**：只测了文本图元这一条链路；线/圆弧/板框/keepout/填充等图元 API、三个 op 实际需要的 API 组合、跨会话持久性、GUI 交互路径、其他 bridge 版本均未测。结论限定于本机 4.1.128。三个 op 仍是占位，要解锁属于新一轮工作（白名单 + EXECUTION + 回归 + 文档），本轮未动。

**仍未做**：视频、DSH 新窗口实测、供应链真实快照、P1 字节级恢复与视觉对照、三项 PCB 自动 op 的实装与解锁（需另行授权）。beta 写 API 复测已完成并归档。

---

## 交接 16：用户授权「解锁」后实装三个 PCB op（2026-12-14 00:28–00:40）

**授权**：用户回复「解锁」。本轮把 `pcb.silkAvoid / pcb.edgeFit / pcb.keepout` 从占位改成真实可写，`plan.EXECUTION` 与 `report._AUTHORITATIVE_MODE` 同步升为 auto，`apply.ALLOWED_OPS` 换成真实 handler。历史交接 15 里「三个 op 仍是占位、本轮未动」是当时的状态，由本条更新，**历史条目保留不改**。

**先摸前提，再写代码**：用 `doc api` 查签名并在临时副本上跑了三段 probe（`tests/evidence/pcb-ops-unlock-2026-12-14/`）——
- `pcb_PrimitiveLine.getAll()` 133 条只有层 1/2 铜导线，`create('',3,...)` 在丝印层报错；该类不承载丝印/板框。
- `pcb_PrimitivePolyline.getAll()` 恰好 1 条、**层 11 板框**，`polygon=["R",0,1500,2400,1500,0,0]`，modify(lineWidth) 与 get 读回一致 → `edgeFit` 走这里。
- `pcb_PrimitiveRegion` 的 create/modify/get/getAll 全通 → `keepout` 走这里。
- 坑：`getAll('',3)` / `getAll('',11)` 过滤参数返回 0（不带参数反而能拿到层 11 那条），**不能依赖层过滤参数**；`region.get()` 不返回 regionName，不拿它当判据。
- 封装内丝印 POLY（FOOTPRINT 块内 `id=e1, layerId=3`）不暴露为任何画布级图元 → `silkAvoid` 无法用 beta 写 API，改走本地确定性文本修复。

**三条实装路径（方式不同，已如实写入 README/SKILL）**
1. `scripts/silk_avoid.py`（新）：`pcb_silk.detect()` 找违规 → 4 轴向 × 递增步长的有限候选搜索 → 只替换目标行 `"path":[...]`（最小 diff）→ **复跑 detect 要求违规数下降**；含 ARC 段保守跳过、无解直接报错、无违规不写文件。落盘判据 sha256 变化 + 业务复检，双重。
2. `apply._op_edge_fit`：`pcb_PrimitivePolyline.modify(id,{polygon: createPolygon(...)})` → get 读回 polygon 与期望一致 → `pcb_Document.save()` → `waitForAllDocsConsistent`；watch `.epcb2` 落盘 + sha/size 判据。
3. `apply._op_keepout`：`pcb_PrimitiveRegion.create/modify` → get → save → 一致性等待，返回 primitiveId/layer/ruleType，同一套落盘判据。
   两者**参数驱动、不含自动算法**（目标 polygon/layer/ruleType 由方案给出）；`silkAvoid` 是唯一自动算平移量的 op，且执行期间不应有客户端会话打开同一工程。

**端到端**（`e2e-results.json`，干净副本上依次跑三个 handler）：丝印违规 1→0、x 平移 +18、sha `d096c5e7…`→`3315983…`（size -2）；板框宽 2400→2500、lineWidth 10→12、sha→`c73b579…`（+13）；创建层 1 规则 [2,5] 禁布区、返回 `primitiveId=f7967e959dcf849e`、sha→`5bf1c570…`（+243）。三次 sha 均真实变化，客户端全程未崩。

**回归与防造假**：新增 `tests/pcb_ops_checks.py`（59 项，CI 第 9 套 / selftest 第 9 套），覆盖最小 diff、幂等、ARC/无解保守边界、参数校验、三表一致性（plan/report/白名单），以及用 fake 会话证明「API 返回 saved=true 但磁盘没变」时两个客户端 op 都必须报错；变异测试把落盘判据改成恒真后 3 项变红，确认断言有判别力。`plan_checks` 42→61 项（防伪造主体改用仍为 manual-only 的 `sch.fixNetLabel`，并新增反向降级伪造断言，避免恒真）。

**同步**：README 能力矩阵/判定维度表/排期口径/文件树/自检命令/CI 覆盖/路线图/FAQ/已知限制全部纠偏为 7 个 auto、仅 `sch.fixNetLabel` 占位；`SKILL.md` 允许范围段改写；CI 与 selftest 加第 9 套；计数改为 `34/28/66/23/46/87/61/50/59`。

**仍未做（边界不变）**：视频、DSH 新窗口实测、供应链真实快照、P1 字节级恢复与视觉对照；`edgeFit`/`keepout` 的自动贴合/区域决策算法；其他 bridge 版本、GUI 交互路径、跨会话持久性验证。

## 交接 17：P1 字节级恢复实施（2026-12-14 21:33–）

**授权**：用户选「P1 字节级恢复 + 对照」并明确「按方案实施，先把 apply.py 改好」。按 `DSH交接/09-架构评审与P1方案-2026-12-14.md` §3.2 实施，**只做字节级恢复（apply.py）**；§3.3 视觉对照方案 A（report 证据卡片）本轮未动，留待后续。方案文档「不改代码/待确认」是当时状态，由本条更新，历史文档保留。

**命题纠偏落实**：评审原本举「agent 已写 → 用户 reject → 恢复快照」场景，但本项目 `rejected` 语义是批准前驳回（此时未写盘），真正痛点只有 apply 失败/中断回滚。故本轮**不改状态机**——失败仍落 `aborted`（终态），`rejected` 语义不变。把 `apply.py` 的全量 `rmtree + copytree` 回滚升级为三方比对 `restore()`。

**三方比对核心**（`apply.restore`，纯函数）：A=快照（apply 前全量拷贝）、B=agent 写入证据（各 handler 的 `writes`，完整 64 位 sha + size）、C=恢复时刻磁盘。逐文件四决策：
- `C==A` → `untouched`；`C==B 且 B!=A` → 从快照字节级恢复、读回校验 sha+size 通过后 `restored-byte-exact`；
- `C!=A 且 C!=B` → 判定用户手动修改 → `preserve-user-edit`（保留，绝不吞）；
- 快照缺失/证据不全 → `unverifiable`（不动手，宁可不回滚）。
`rename` 特判：仅当 to 仍为 agent 写入态且 from 空闲时才改名回去、字节校验；from 被用户占用则保留。另扫描「快照有、当前不同、不在 agent_written」的未归属变更，只记入 `unattributedChanges` 报告、不回滚。状态：有任一保留/未验证/未归属即 `partial`，全写过的都干净恢复为 `byte-exact`，无写入且无异常为 `none`。

**证据链升级（非破坏性）**：新增统一 `writes` 结构（相对工程路径 + 完整 sha + size + action），覆盖 rename / setNoConnect / replacePart / importChanges / silkAvoid / edgeFit / keepout；`_pcb_disk_evidence` 前三个参数保持历史签名（测试沿用），ctx/path 作为可选关键字。**旧字段 `beforeSha/afterSha/shaBefore/shaAfter`（12 位）全部保留**，report.py 与历史 evidence 不受影响。字节级判定一律用完整 sha，不用短 sha。

**失败路径改造**（`apply.main` 的 `except BaseException`）：`rollback()` → `restore()`；stdout 去掉 `rolledBack:true`、新增 `restored` / `userEditsPreserved` / `unverifiable` / `perFile` / `restoreReport`；逐文件报告落盘仓库内 `_review_tmp/restore-reports/`（gitignore），作为 `artifact` evidence 注入 `aborted` 条目；note 标明恢复状态与保留数。修了一个真实 bug：报告路径跨盘符（`C:`/`D:`）时 `os.path.relpath` 抛 ValueError 会让失败处理二次崩溃、连 aborted 都不写——现默认报告落仓库内保证可相对化，另有 `_evidence_relpath` 跨盘兜底。`tests/case4.md` 失败路径期望同步更新。

**端到端实测**（临时链 init→…→approve，diff 第一 op 可执行的 rename、第二 op 故意缺参的 replacePart）：apply exit=3，rename 被字节级撤销（old.txt 恢复/new.txt 消失），`restored=byte-exact`；链追加 `aborted` 且 `state.py check` exit=0；artifact evidence 的 sha256 与落盘报告一致；失败不写 summary。

**回归**：新增 `tests/restore_checks.py`（34 项，CI/selftest 第 10 套），覆盖四决策、完整 sha 变异测试、恢复读回校验抓红、用户修改保留、未归属只报告、rename 撤销/占用保留、证据不全、多次写入取最后、报告 sha 与跨盘兜底。九套→十套，`selftest.py` 计数与帮助同步。十套全绿：`34/28/66/23/46/87/61/50/59/34`；py_compile 全过。`selftest --run-tests` 的 `ok:false` 仅因本机用户级 Skill 目录未安装（SKILL.md/reference/_repo-pointer.json 缺失），属安装动作、与代码无关，十套回归项本身全 PASS。

**仍未做（边界不变）**：§3.3 视觉对照方案 A（报告证据卡片对比表）；视频录制；DSH 新窗口自动加载实测；真实 BOM/叠层快照；`edgeFit`/`keepout` 自动算法。

## 交接 18：P1 视觉对照方案 A 实施（2026-12-14 22:13–）

**授权**：用户「先把视觉对照的证据卡片补进 report.py」。按 `DSH交接/09-架构评审与P1方案-2026-12-14.md` §3.3 方案 A 实施，**只做结构化证据卡片**；方案 B（客户端导出截图）/ C（本地 SVG 示意）本轮未做，导出 API 仍未实测，不宣称有自动视觉对照。

**新增 `report.render_change_evidence_cards(diff, apply_summary, verify)`**：把 `diff.json` 的期望侧与 `apply-summary.json` 的实测侧**按 op 名分桶 + 游标逐个对齐**（同名 op 多次不错配），每行卡片展示 操作 / 目标(kind:ref) / 期望(params+rationale) / 实测(diskChanged 业务值，如 NO_CONNECT 0→1) / 落盘前 sha / 落盘后 sha / size 变化（兼容旧简写 size+sizeDelta 还原 before）。sha 展示 12 位、title 属性保留全值。接入第六节 `render_apply_summary` 之后，不新增编号、不动既有七/八节编号。

**诚信措辞（红线）**：实测来源三分支——`apply-runtime` 标「已按磁盘 sha/size 复核」；`transcribed-from-devlog` 用 warnbox 明示「本轮未复核磁盘、仅作历史对照」；无 summary 标「实测侧为空」且绝不编造 sha；只有实测无 diff 标「缺期望对照」；两边都空不渲染空节。卡片底部明确写「结构化对照，不是前后截图或自动高亮差异图；.eprj3 无可高亮 diff、客户端导出 API 未实测」。带改后复验状态行（passed:true/false）。

**健壮性**：`_card_text` 统一把任意类型（dict/list/bool/数字/None）压成单行文本，明文 diff/summary 的畸形字段不崩溃；HTML 全转义；`_CARD_HASH_SIZE_KEYS` 排除已单列展示的 sha/size/writes 字段避免重复。

**回归**：`tests/report_checks.py` 66→88 项，新增 5 组用例覆盖对齐展示、来源措辞、同名 op 不错配、畸形字段、完整 HTML 集成与七/八节编号。十套全绿：`34/28/88/23/46/87/61/50/59/34`；py_compile 全过。用 case3 真实证据（转录来源）生成 `_review_tmp/visual-contrast-demo/report.html` 核对：卡片标题/非截图声明/转录诚信/真实 op 对齐/真实 size 对/改后复验全部到位，未误标 apply-runtime。

**仍未做（边界不变）**：方案 B/C、视频录制、DSH 新窗口自动加载实测、真实 BOM/叠层快照、`edgeFit`/`keepout` 自动算法。

## 交接 19：生态核实 + 三项高杠杆改进（2026-12-14 23:10–）

**背景**：用户贴入一份基于「2026-12 生态新动向」的长评审，建议 P0 证据字段强制化 / P1 根因回溯 / P1 分层+LLM / P2 生态定位 / P2 datasheet 核对。用户明确「演示视频不用在 GitHub 中演示」，并要求先核实再动手。

**一手核实（WebSearch → 官方仓库/论文）**：官方 `easyeda-schematic-review-skill`（github.com/easyeda）55 规则、只读、证据强制、P0–P3、HTML+截图 ✅；`easyeda-agent`（CLI/Skill/MCP+EdaDesk）全栈自动化 ✅；`copper-pilot` 分 concern + `ask/plan/run` 审批门禁 ✅（与本作品 inspect→plan→apply 同构）；`DRCY`（ACM 10.1145/3786335.3813218）与 `Werkon`（ACM 10.1145/3829333.3847927）为学术/大厂重资产 ✅。**一处存疑**：评审称「traceforge-pcb 9 阶段按 concern 分工」未核实到一手来源（搜到的 traceforge 是 KiCad 布线/Mach-O 工具，「9 阶段」在 mteichtahl/trace、「分 concern」是 copper-pilot 特征），判定为归因混淆，不写进项目文档。

**关键纠偏**：评审 P0 前提「强化 LLM 输出约束」在本项目不成立——`scripts/` 零 LLM 调用（grep 实证，仅注释提到"不调用 LLM/不得由 LLM 自选"），`check_project.py` 是纯确定性脚本。评审想要的内核「无引用 finding 不进审批流」已在接口规则层实现（六要素证据卡片）。据此把 P0 **重定位**为确定性 finding 的引用门禁，并**重排优先级**：triggered_by 回溯 > 生态定位 > 证据门禁；分层+LLM（与零 LLM 核心冲突）、datasheet 核对（依赖外部数据管线，评审自身也建议后置）本轮不做。

**落地三项**：
1. **triggeredBy 根因回溯**（schema+state.py+verify.py+report.py）：decision-log entry 加可选 `triggeredBy`（指向链上已存在 id，纳入 entryHash，不进 required、不升 schemaVersion、不新增状态）；`state.py append --triggered-by` 校验 id 存在且非自身；`verify.py` 复验失败时回溯最近 apply 条目 id，写入 verify.json + verify/inspect 两条记录的 note 与字段（通过路径不写）；report 时间线展示。**不改状态机**（verify 失败仍 verify→inspect）。端到端实测：失败路径双条回溯、链 check exit=0、通过路径不回溯。
2. **README 生态定位**：新增「官方只读审查 → 本 Agent 可执行下游」小节，基于一手核实；明确三条边界（不引 LLM / 不做 datasheet / 只采纳"证据强制+根因回溯"两内核）。顺手修正规则覆盖表里"接口级规则交给 LLM 语义层"的过时描述（已实装 10 条确定性规则）。**演示视频从 README 删除**：撤掉验收表第 9 行与整个演示视频小节，章节改「需本人环境配合的一项」，注明视频不在仓库交付/不在 GitHub 展示，由作者自行处理。DEVLOG 历史条目保留（追加式日志不改写历史），`DSH交接/05-演示视频录制脚本.md` 保留在工作区供本地录制。
3. **evidence_gate.py 证据门禁**：纯确定性、只读；`audit()` 扫 deliverables.findings，逐条查机器可验证引用字段（uid/file/pin/net/property/drc/bom/ruleId…，对齐官方 Skill），无引用降为 `info`+`open_question`；`check_project.collect_deliverables` 给 finding 补 `evidence_ref={kind:file,value:...}`；`plan.build_changes` 消费 `supported_finding_keys()`，无引用 finding 不派生改版 op——「无引用不进审批流」落到真实链路，不是空转脚本。新增第 11 套 `tests/evidence_gate_checks.py`（28 项）。

**回归**：十一套全绿 `34/32/23/89/46/87/61/50/59/34/28`，py_compile 全过；selftest --run-tests 11 套回归项全 PASS（overall ok:false 仅因本机用户级 Skill 目录未安装，与代码无关）。CI/selftest/README 计数同步（state 28→32、report 88→89、十套→十一套）。

## 交接 20：环境变更提示 + 供应链演示候选 + DSH 实测模板（2026-12-14 23:28–）

**背景**：用户贴入又一份评审（供应链最小快照 / DSH 实测 / 视频 P0 / replacePart 候选提案 / environment 异常提示）。核对仓库后纠偏三处前提：① 验收表现 8 项全 ✅，视频项上一轮已按用户要求删除、评审"只剩视频"过时；② DSH 实测须用户本人在新窗口操作，AI 不能代劳、不虚报 `dshAutoLoadVerified:true`；③ 供应链空快照是刻意诚信设计，`forbidden` 明写不得凭记忆填 C 号、不得把示例当真实库存。用户确认三项都做。演示视频不在仓库/README 展示（延续上轮边界）。

**落地 1：批准环境变更提示**（state.py + report.py）。新增 `environment_status(data)`：比较相邻 apply 条目的 hostname/tty，不同则输出 envChange（含 from/to seq），只提示、不判失败、不是身份认证、不改链合法性（与 stale 同构）；历史无 environment 字段跳过不误报。`cmd_check` 输出新增 envChangeCount/envChanges；新增 `state.py env` 子命令单看。report 时间线展示每次批准的 hostname/tty 并标注"环境变更"相邻差异。回归 state 32→44、report 89→92。

**落地 2：供应链最小演示数据集 + replacePart 候选提案**（supply-chain.json + supply_candidates.py + plan.py + report.py）。在 `rules/supply-chain.json` 增加独立 `demoSnapshot`（`DEMO-C####` 合成占位、synthetic:true、非实时、authoritative:false、forDecision:false），器件名/封装取自 examples/design.json（TLC555/TP4056/5.1k/10uF）但 C 号全为 DEMO- 占位、不对应真实料号。新增 `scripts/supply_candidates.py`：只读、零网络；`build_demo_proposals()` 生成结构化候选提案——inspect 有 parts 时按 value+package 匹配增强，无 parts 时以 mapsTo 自包含展示（保证可演示）；每条候选 `source:demo-snapshot`、`synthetic:true`、**不含 libraryUuid**，`selectedByHuman:null`、`executable:false`。`plan.py` 在 diff.json 挂只读字段 `supplyDemoProposals`（不进 diffHash/changes/审批流/工程，端到端实证 diffHash 加/不加演示字段一致）；report 第六节 `render_supply_demo` 展示并醒目标注"演示数据/非实时/不可直接执行"。权威 `snapshot` 保持空 → 供应链判定仍 indeterminate，不冒充真实料号。新增第 12 套 `tests/supply_candidates_checks.py`（63 项，含 DEMO- 占位红线、无 libraryUuid、diffHash 隔离）。

**落地 3：DSH 实测模板**（工作区 DSH交接/10-…）。写好一次性实测步骤 + 判定标准 + 回填模板，明确需本人新窗口操作、AI 不虚报 true；README 的 `dshAutoLoadVerified:false` 保持不变。

**回归**：十二套全绿 `34/44/92/23/46/87/61/50/59/34/28/63`，py_compile 全过；端到端实证报告演示区块渲染、演示字段不影响 diffHash、历史 diff 无该字段时不渲染（向后兼容）。CI/selftest/README 计数同步（十一→十二套，state 32→44、report 89→92）。

**仍未做（边界不变）**：DSH 自动加载实测（待本人）、真实供应链数据采集（待真实 C 号）、演示视频（不在 GitHub 展示，本人自行处理）、LLM 语义层（与零 LLM 核心冲突）、datasheet 核对（依赖外部数据管线）。

---

## DSH 自动加载实测回填：生效（2026-12-15）

**背景**：12-14 用户要求"你写我在 dsh 新建窗口给他跑一遍"，先补了工作区 `DSH交接/11-…` 一键任务卡；DSH 在 Part A 完成安装 + 十二套自检（`ok:true`、`dshAutoLoadVerified:false`，如实未冒充）。用户本人在**全新 DSH 窗口**、不粘贴任何文件/START_PROMPT 的情况下直接输入一句话发起审查，回传新窗口截图 2 张。

**实测结论：自动加载生效**。截图可证：新窗口无需粘贴即识别审查 Skill（"已加载 rules，用时 3 分 18 秒"）、按 `inspect→plan` 产出检查结论与改版方案、**停在 `await_confirm`** 并明确"没有写入工程，也没有代行批准"、审批链 3 条哈希校验 `ok:true`、产物落在副本工程而示例原样未改。**宿主 DSH/WorkBuddy 版本号截图未显示，记为"未记录"，不臆造**。

**落地（诚信优先）**：
- 新增 `install/autoload-evidence.json` 作为 `dshAutoLoadVerified` 的**唯一证据源**：含 verified/日期/verdict/observed/reportedBy；明确"本人实测、AI 仅据截图回填、未代测未自证、版本号未记录"。
- `install/selftest.py` 改为**证据驱动**：`read_autoload_evidence()` 只在证据文件存在、`verified:true`、字段齐全、verdict 正确时回显 `true`；无证据/不可读/字段不全一律 `false`。自检脚本自身**绝不冒充已验证**——保住 `tests/cli_checks.py` 原有的诚信护栏。
- `tests/cli_checks.py` 补 2 条（证据齐全回显 true / 字段不全回落 false），CLI 87→89；CI、README 三处计数与验收序列、selftest 说明同步。
- README 安装节与"DSH 自动加载行为实测"小节回填结论、证据位置、复测方法；明确证据**不跨机器迁移**，换环境须重新实测。

**回归**：十二套全绿 `34/44/92/23/46/89/61/50/59/34/28/63`；`py_compile` 全过；`selftest` 实跑 `ok:true / dshAutoLoadVerified:true`（reason=human-evidence，版本未记录），临时 repo 护栏测试仍为 false。

**仍未做（边界不变）**：演示视频（不在 GitHub 展示，本人自行处理）、真实供应链数据采集（待真实 C 号）、LLM 语义层（与零 LLM 核心冲突）、datasheet 核对（依赖外部数据管线）、`sch_Document.save()` 是否必需的独立复验。
