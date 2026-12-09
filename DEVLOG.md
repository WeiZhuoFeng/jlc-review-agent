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

## 2026-12-09 · 让别人 clone 后能真正跑起来

**动机**：外部人员 clone 仓库后无法复现案例——`examples/` 只有 `.gitkeep`，而 case1/2/3 写死要读练习板 `li-ion-555-breathing.eprj3` 和 `design.json`，二者都在仓库外的 `jlc-practice/`。这是可复现性硬缺口，直接影响赛事"可运行测试案例"评分。

**本轮改动**（纯文件操作，不涉及 EDA 会话/bridge/提权）：
1. 把 `li-ion-555-breathing.eprj3`（593 KB）与 `design.json`（21 KB）复制进 `examples/`。只复制未 `open`，避免客户端回写索引污染副本；原练习板 `jlc-practice/` 未触碰（实测 `P1.esch2` mtime 仍为 12-08 21:42）。
2. 三个案例路径改为仓库内相对路径：`PROJECT=examples/...`、`DESIGN=examples/design.json`；`BRIDGE` 改为"需自行安装官方 skill"的说明。只改路径字符串，预期结果与实测记录一字未动。
3. README 修正五处立项时过时描述（当前状态、运行命令归属、测试案例表、已知限制、路线图勾选），新增"别人如何快速复现"节（对话式 + 命令行两条路径、前置依赖、无 bridge 报 `indeterminate` 属正确、`apply` 是骨架的诚实说明）。"审查 Skill"节里的准确描述未动。

**自检结果**：示例工程完整（`.esch2`/`.epcb2`/`design.json` 齐全）；无残留 `<path-to>`；`schema_checks.py` 30 项、`state_checks.py` 12 项、`py_compile` 全过。

**意义**：这一步把作品从"能交付"变成"别人拿到就能用"——补上了赛事可复现性的最后缺口。与 `apply` 闭环（卡在网表同步）无关，是独立且确定的收益。

---

## 2026-12-09 · 赛事硬性交付物核对与本轮小修

**动机**：按赛事原文逐条核对「开源材料 / 开发记录 / 复现说明」三项硬性要求。

**核对结论**：
- 中文 README：已有。
- **目标验收表：原缺失**，本轮新增「目标验收表」节，把立项 9 项目标逐条列出验收标准、当前状态（✅/🟡/⬜）与对应证据，供评审逐项核验；未达成项（改版写入、供应链/叠层数据、演示视频）如实标注。
- 开发记录：9 个 commit，2026-12-08 22:29 立项 → 2026-12-09 18:36，真实连续，无临近截止突击。
- 复现说明：≥3 案例 + 安装步骤 + 运行命令 + 各案例预期结果均齐。

**本轮修正**：README「安装步骤」的 clone 地址原写成 `WeiZuoFeng`（无 h，GitHub API 返回 404），与其余各处 `WeiZhuoFeng`（有 h，API 200、remote 实际地址）不一致——这会让别人 clone 直接失败、砸在复现要求上。已改正，全仓库 grep 确认无残留错误地址。


