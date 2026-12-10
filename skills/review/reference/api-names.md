# API 名称对照表（唯一事实来源）

> 本文件只回答一件事：**这个名字到底怎么拼、怎么调、什么版本才有**。
>
> 实现代码、封装、参数校验一律不写在这里——那是 `scripts/` 的职责。
>
> **验证状态说明**：`实测` = 本机 `lceda-pro 4.1.126` 上实际调用并观察到返回；`文档` = 仅来自官方 CLI / format 文档，未在本机调用。凡标 `文档` 的，实现里首次使用前必须补一次实测。

---

## 一、正确名称总表

### A. CLI 命令（可执行文件 `lceda-pro`）

| 用途 | 真实名称 | 调用形态 | 版本门槛 | 验证状态 |
|---|---|---|---|---|
| 端点自检 | `doctor` | `lceda-pro doctor` | ≥ 4.1.70 | 实测 |
| 查运行模式 | `mode query` | `lceda-pro mode query` | ≥ 4.1.70 | 实测 |
| 列会话 | `session list` | `lceda-pro session list` | ≥ 4.1.70 | 实测 |
| 关会话 | `session close` | `lceda-pro session close --session <id> --destroy` | ≥ 4.1.70 | 实测 |
| 打开本地工程 | `open` | `lceda-pro open --path <dir>.eprj3 [--headless true]` | ≥ 4.1.70 | 实测 |
| 执行脚本 | `invoke` | `lceda-pro invoke --session <id> --code-file <f.js>` | ≥ 4.1.70 | 实测 |
| 查 API 文档 | `doc api` | `lceda-pro doc api --class-name <C> [--method-name <m>]` | ≥ 4.1.70 | 实测 |
| 查格式文档 | `doc format` | `lceda-pro doc format --class-name <T>` | ≥ 4.1.70 | 实测 |
| 校验源文件 | `format validate` | `lceda-pro format validate --file <x.esch2>` | ≥ 4.1.70 | 文档 |

### B. 工程（`dmt_Project`）

| 用途 | 真实名称 | 调用形态 | 版本门槛 | 验证状态 |
|---|---|---|---|---|
| 新建工程 | `createProject` | `eda.dmt_Project.createProject(friendlyName, name?, team?, folder?, desc?)` | ≥ 4.1.70 | 实测（签名） |
| 打开工程 | `openProject` | `eda.dmt_Project.openProject(projectUuid)` | ≥ 4.1.70 | 文档 |
| 当前工程信息 | `getCurrentProjectInfo` | `await eda.dmt_Project.getCurrentProjectInfo()` | ≥ 4.1.70 | 实测 |
| 等待工程树就绪 | `waitForReady` | `await eda.dmt_Project.waitForReady(uuid?, timeoutMs?)` | ≥ 4.1.79 | 文档 |

> **本作品禁用 `createProject`**：ONLINE 模式下 `fileFormat: EPRJ3` 会被忽略，拿不到本地文件夹；CLI 也没有"另存为本地 .eprj3"的接口。工程一律用 `easyeda-eprj3` 的 `build.js` 从 `design.json` 构造，再 `open --path` 打开。

### C. DRC（`pcb_Drc`）

| 用途 | 真实名称 | 调用形态 | 版本门槛 | 验证状态 |
|---|---|---|---|---|
| 跑 DRC（唯一判定） | `check` | `await eda.pcb_Drc.check(strict, userInterface, includeVerboseError)` | ≥ 4.1.70 | 实测 |
| 读当前规则配置 | `getCurrentRuleConfiguration` | `await eda.pcb_Drc.getCurrentRuleConfiguration()` | 文档未标 | 文档 |
| 存规则配置 | `saveRuleConfiguration` | `await eda.pcb_Drc.saveRuleConfiguration(...)` | 文档未标 | 文档 |

**`check` 的三个参数各是什么**（评审照抄即可）：

| 参数 | 类型 | 传什么 | 为什么 |
|---|---|---|---|
| `strict` | boolean | **`true`** | 是否严格检查。当前 PCB 统一为严格模式（官方 remarks 原话），无头调用也传 `true` |
| `userInterface` | boolean | **`false`** | 是否弹出底部 DRC 面板。无头 / CLI 必须 `false`，否则会尝试呼出 UI 而卡住 |
| `includeVerboseError` | boolean | **`false`** 取布尔判定；`true` 取明细 | `false` → 直接返回 `boolean`（是否通过），**这是唯一判定依据**；`true` → 返回**分组树**，顶层数组长度是「错误类别数」而不是错误总数，只用于生成证据 |

```js
// 唯一判定：返回 true / false
const passed = await eda.pcb_Drc.check(true, false, false);

// 出证据：返回分组树（注意顶层长度是类别数，不是错误数）
const details = await eda.pcb_Drc.check(true, false, true);
```

### D. 生产资料与落盘（`pcb_ManufactureData` / `sys_FileSystem`）

| 用途 | 真实名称 | 调用形态 | 版本门槛 | 验证状态 |
|---|---|---|---|---|
| Gerber | `getGerberFile` | `await eda.pcb_ManufactureData.getGerberFile()` | ≥ 4.1.70 | 实测 |
| BOM | `getBomFile` | `await eda.pcb_ManufactureData.getBomFile()` | ≥ 4.1.70 | 实测 |
| 坐标文件 | `getPickAndPlaceFile` | `await eda.pcb_ManufactureData.getPickAndPlaceFile()` | ≥ 4.1.70 | 实测 |
| 网表 | `getNetlistFile` | `await eda.pcb_ManufactureData.getNetlistFile()` | ≥ 4.1.70 | 文档 |
| 无头写盘 | `saveFileToFileSystem` | `await eda.sys_FileSystem.saveFileToFileSystem(uri, fileData, fileName?)` | ≥ 4.1.70 | 实测 |
| 弹窗保存 | `saveFile` | `await eda.sys_FileSystem.saveFile(fileData, fileName?)` | ≥ 4.1.70 | 实测（**CLI 不可用**） |

### D-2. PCB 文档操作（原理图 ↔ PCB 同步 / 保存）

| 用途 | 真实名称 | 调用形态 | 版本门槛 | 验证状态 |
|---|---|---|---|---|
| 原理图 → PCB 同步 | `importChanges` | `await eda.pcb_Document.importChanges(uuid?, force?)` | 文档未标注门槛 | **实测（闭环，2026-12-09）** |
| **保存 PCB 文档** | `save` | `await eda.pcb_Document.save()` | 同上 | **实测** |
| 反向同步 | `importChanges` | `await eda.sch_Document.importChanges(force?)` | 同上 | 文档 |
| 保存原理图文档 | `save` | `await eda.sch_Document.save()` | 同上 | 文档（本轮未需要） |

- `uuid` 省略时默认取「同一 Board 下关联的原理图」；传入游离 PCB 或导入失败返回 `false`。
- `force=true`：跳过「导入更新」弹窗、自动全量导入并**等待导入完成后再返回**。无头 / CLI 环境必须传 `true`。
- **`importChanges` 只作用于编辑器内存文档模型**：不调用 `pcb_Document.save()` 时，内存态与
  `.epcb2` 不一致，重开工程会回退到磁盘旧内容。**必须显式 save**。
- **`save()` 返回 `true` 也不等于磁盘已更新**（官方 remarks 原文）；对落盘敏感的流程必须读
  `pcb/*.epcb2` 的 sha256 / size 复核。本项目的 `apply` 就是这么判定的。

### E. Source API（改版执行用）

| 用途 | 真实名称 | 调用形态 | 版本门槛 | 验证状态 |
|---|---|---|---|---|
| 打 No-Connect | `setNoConnect` | `await eda.sch_SourcePin.setNoConnect({...})` | ≥ 4.1.116 | 实测 |
| 等落盘 | `waitForPersistReady` | `await eda.sch_SourceDocument.waitForPersistReady({projectId, timeoutMs?})` | ≥ 4.1.106 | 文档 |
| 等画布/读模型一致 | `waitForAllDocsConsistent` | `await eda.sch_Document.waitForAllDocsConsistent({timeoutMs?})` | ≥ 4.1.118 | 文档 |
| 放器件 | `add` | `await eda.sch_SourcePrimitiveComponent.add({...})` | ≥ 4.1.83 | 文档 |
| **替换器件** | `replace` | `await eda.sch_SourcePrimitiveComponent.replace({...identity, primitiveId, libraryUuid, name})` | ≥ 4.1.83 | **实测（2026-12-10，成功+拒绝两路径）** |
| 删除器件 | `remove` | `await eda.sch_SourcePrimitiveComponent.remove({...identity, primitiveId})` | ≥ 4.1.83 | 文档 |
| 改器件属性 | `update` | `await eda.sch_SourcePrimitiveComponent.update({...identity, primitiveId, ...})` | ≥ 4.1.83 | 文档 |
| 读器件 | `get` | `await eda.sch_SourcePrimitiveComponent.get({...identity, designator})` | ≥ 4.1.83 | 实测（`get` 用于取 `primitiveId` / `properties`） |

> **`replace` 的三条硬约束**（写代码时照抄，不是建议）：
> 1. 入参必须给 **`libraryUuid` + `name`**（目标库内唯一），由 EDA 内部按容差判定能否替换。
> 2. 判定不通过时返回 **`REPLACE_REJECTED`**，且**工程完全不被改动**——这不是"部分成功"，必须整条失败回滚。
> 3. 返回 `ok` **只表示进了 Source 队列**：必须再调 `waitForAllDocsConsistent`（画布/网表）
>    与 `waitForPersistReady`（磁盘），并用 `get` 复核 `properties` 真的变了；
>    最终判据仍是磁盘 `.esch2` 的 sha256 / size 变化。
>
> **2026-12-10 实测补充（replace 成功/失败两路径）**：
> - **替换目标的 `libraryUuid` + `name` 正确来源是 `eda.lib_Device.search(key)`**（运行时对象是
>   小写域 `lib_Device`，文档类名为 `LIB_Device`；冷启动约 2s 内会抛"库列表尚未初始化"，需重试）。
>   `search` 返回的每项含 `libraryUuid` + `name`（库内唯一）+ `supplierId`（C 号）。
> - **`get` 返回的 `value` 没有顶层 `libraryUuid`/`name`**（都是 undefined）——器件名在
>   `value.properties.Name`，Device UUID 在 `properties.Device`。因此**不要用 `get` 的结果去填
>   `replace` 的 `name`**：填 `properties.Name`（如 "RES"）会 `DEVICE_AMBIGUOUS`，填 Device UUID 会
>   `DEVICE_NOT_FOUND`。这两条是实测踩过的坑。
> - **替换必须引脚兼容**：实测把 0603 两脚电阻换成 BGA 10k 得 `REPLACE_REJECTED`「引脚号集合不一致」；
>   换成官方库 `10K`（R0805，libraryUuid=0819f05c…）成功，SCH 352,931→394,398 B，
>   `consistent.ok`/`persist.ok` 均为 true。拒绝路径下工程 sha/size **完全一致**（零改动）。
>
> **`add` 的已知陷阱**：会改 Unique ID，破坏与 PCB 的关联；`properties` 里保留键处理不当时
>    整次调用被拒。因此 `sch.addDecap` 目前只做"建议 + 定位"，不实装 `add`。

> **供应链前提**：本仓库 `rules/supply-chain.json` 快照为空，**没有"料号 → libraryUuid/name"的
> 事实来源**。因此 `sch.replacePart` 的 MVP 要求 `libraryUuid` / `name` 由提案（proposal.json）
> 人工提供，**agent 与 LLM 一律不得自选料号**；也不做供应链候选推荐——那需要先采集数据。

> **`setNoConnect` 的界限**：仅验证写入成功；**该 op 本身不消除 `Import Changes` 错误**，DRC 归零依赖 `pcb.importChanges`。（04 实测：打 NC 后 DRC 仍 `false → false`。）

---

## 二、错误写法对照（照抄会跑不通）

| 错误写法 | 正确写法 | 说明 |
|---|---|---|
| `createproject` | `createProject` | 驼峰，`P` 大写 |
| `pcb_drc.check` | `pcb_Drc.check` | 类名是 `PCB_Drc`，运行时对象是 `pcb_Drc`（大写字头小写域） |
| `drc_check` | `drc.js` | 本地检查脚本是 `easyeda-eprj3` 的 `scripts/drc.js`，**不是** EDA API |
| `sch_SourcePin.setNoConnect`（当类名用） | 类名 `SCH_SourcePin` / 运行时 `eda.sch_SourcePin` | 文档类名全大写前缀；运行时对象小写域 |
| `waitForPersistReady`（当画布屏障） | 落盘用 `waitForPersistReady`，画布/网表一致性用 `waitForAllDocsConsistent` | 两个屏障互不替代 |
| `saveFile`（当无头写盘） | `saveFileToFileSystem` | `saveFile` 会弹保存对话框，CLI 场景必然失败 |

---

## 三、版本门槛汇总

| 能力 | 最低版本 |
|---|---|
| CLI 整体 | 4.1.70 |
| `dmt_Project.waitForReady` / `DMT_EditorControl.waitForDocumentReady` | 4.1.79 |
| 原理图 Source 写接口 | 4.1.83 |
| 经客户端解析系统库器件（`ic`） | 4.1.94 |
| `SCH_SourceDocument.waitForPersistReady` | 4.1.106 |
| `SCH_SourcePin.setNoConnect` | 4.1.116 |
| `SCH_Document.waitForAllDocsConsistent` | 4.1.118 |

---

## 四、判定口径（硬规则）

1. **DRC 通过/失败只认 `pcb_Drc.check(true, false, false)` 的布尔返回值。**
2. **API 返回 `true` ≠ 落盘成功。** `importChanges` / `save()` 都可能返回 `true` 而磁盘一字节未变
   （2026-12-09 实测：`importChanges` 报 `true`，PCB sha256 与改前完全相同）。任何"改工程成功"的结论
   必须以目标文件的 sha256 / size 实际变化为依据，否则就是**假成功**——这是审查 Agent 最危险的失效模式。
3. 本地 `drc.js` 的数字一律标 `advisory`，**不得**参与判定。它在同一块板上的表现：10 mil → 57 项、8 mil → 33 项、6 mil → 9 项，而客户端同期只报 1 类 Netlist Error。数字随规则变化，正说明它只能作线索。
4. 网表一致性用 `netcheck`（原理图 ↔ PCB 逐脚比对），与 DRC 是两件事，不能互相替代。
5. 任何判定都必须能追到落盘证据（见 `decision-log.schema.json` 的 `evidence[].kind`）。

---

## 五、易混淆点（都是踩过的）

| 坑 | 真相 |
|---|---|
| `getBomFile` / `getPickAndPlaceFile` 存成 `.csv` | 返回的是 **xlsx 容器**（`PK` 头 + `[Content_Types].xml`），存 `.csv` 会让 Excel 报格式错误。01 踩过，已改名 `.xlsx` |
| `open --path` 指向不存在的目录 | **不会建工程**，只开一个空编辑器（`getCurrentProjectInfo()` 返回 `undefined`） |
| `saveFileToFileSystem` 的 `uri` | 结尾带 `/` 视为**目录**，此时由 `fileName` 决定文件名；否则 `uri` 就是完整文件名 |
| `pcb_Drc.check` 的返回类型 | 随 `includeVerboseError` 变化：`false`→boolean，`true`→数组（且顶层是类别数） |
| `createProject` 的 `fileFormat` | 仅半离线/离线生效，ONLINE 下被忽略 |
| 自动布线器遵守谁的间距 | 遵守工程自身的规则配置，**不遵守** `design.json` 的 `pcb.rules` |
| `waitForReady` 返回 `true` ≠ 工程树就绪 | 紧接着调 `getAllPcbsInfo()` / `getAllSchematicPagesInfo()` **仍可能返回空数组**；必须轮询（500ms × 最多 40 次）后才能取 uuid |
| `open --path` 的目录名 | **必须**以 `.eprj/.eprj2/.eprj3` 结尾；`xxx.snapshot` 这类名字会直接报 `INVALID_ARGS` |
| `open --path` 传相对路径 | 相对路径按**客户端进程自己的 cwd** 解析，不是调用方 cwd；会打开错误工程（表现为工程树永远为空）。**必须传绝对路径** |
| `importChanges` 的前置 | 必须 PCB 文档已激活（`openDocument` + `waitForDocumentReady`），且 `force=true` 才不会弹「导入更新」窗 |
| **`importChanges` 只改内存** | 必须接着调 `pcb_Document.save()` 才落盘；只调屏障（`waitForAllDocsConsistent` / `waitForPersistReady`）**不覆盖 PCB 内存模型** |
| **`save()` 的返回值** | 返回 `true` 仅表示"保存链路未报错"，**不代表磁盘已更新**；须读 sha256/size 复核 |
| **verbose DRC 在 4.1.128 挂死** | `pcb_Drc.check(true,false,true)` 可能 300s 超时（4.1.126 约 1s）；**判定只用 `check(true,false,false)`**，类别名单独会话 + 60s 预算，拿不到写 `null` |

---

## 六、本地脚本（非 EDA API）

来自官方 `easyeda-eprj3` skill，不属于编辑器 API，但实现会调用：

| 脚本 | 作用 | 备注 |
|---|---|---|
| `scripts/build.js` | 由 `design.json` 构造 `.eprj3`，支持 `--geometry` / `--plan` / `--report` / `--force` | 工程唯一生成入口 |
| `scripts/eda.js` | 客户端桥：`doctor` / `netlist` / `sch-drc` / `screenshot` / `pour` / `route` / `run` | `run` 可执行自定义 JS |
| `scripts/drc.js` | 本地 AABB 近似 DRC | **advisory only** |
| `scripts/netcheck.js` | 原理图 ↔ PCB 网表比对 | 判定用 |

---

## 七、本地 `.epcb2` 文件格式（只读几何判定的坐标基础）

`scripts/pcb_silk.py` 直接解析 `.epcb2` 做丝印压焊盘判定，不调用客户端。以下结构经
2026-12-10 在真实工程上逐行核对，改动解析逻辑前必读：

| 事实 | 内容 |
|---|---|
| 行格式 | 每行是 `{"head"}||{"attr"}` 的 JSON 串，段间 `||` 分隔，用 `json.loads` 逐段解析；解析失败段忽略 |
| 文档分块 | 以 `{"type":"DOCHEAD"}` 开头切块，其 `attr.docType` 为 `FOOTPRINT` / `DEVICE` / `PCB`。**一个工程内同名图元 id 会在不同块重复**（如 `e1` 出现 4 次），判定必须按块隔离，绝不跨块混算——早期原型的 41 处假阳性就是这么来的 |
| FOOTPRINT 块 | `attr.uuid` 是封装 uuid；`ATTR(key=Footprint)` 是封装名；`PAD` 带局部 `centerX/centerY/defaultPad.width/height/padAngle`；丝印是 `POLY(layerId 3 顶 / 4 底, path, width)`。`ATTR(key=Designator/Footprint)` 的 `x/y` 为 null（位号位置由组件决定），不做几何判定 |
| `POLY.path` 命令式 | `[x1,y1,"L",x2,y2,...]` 直线；`[x1,y1,"ARC",<参数>,x2,y2]` 圆弧。**ARC 参数语义未公开**，解析器跳过弧段并计数，不得把参数当坐标（否则制造假阳性） |
| 组件实例 | PCB 区 `COMPONENT` 带绝对 `x/y/angle`，`attrs.DeviceName` 是含 `uuid` 的 JSON 串（DEVICE uuid） |
| 引用链 | `COMPONENT.DeviceName.uuid` → `DEVICE` 块 → `META.attributes.Footprint`（FOOTPRINT uuid）→ FOOTPRINT 块局部几何。组件↔焊盘绑定在 `PAD_NET`：`id=["PAD_NET",<组件ID>,<引脚号>,<焊盘局部id>]` |
| **坐标不变性（关键）** | 丝印压焊盘是**封装内部**的相对关系，组件的平移/旋转不改变它，因此**直接在封装局部坐标判定即可，无需 COMPONENT 绝对坐标变换**。早期"必须做坐标变换否则不可靠"的判断是误判，已在 2026-12-10 纠正 |
| 单位 | 几何数值单位为 mil；阈值取 `rules/dfm.json` 的 `silkscreenToPad`（默认 4 mil） |
| 保守边界 | `padAngle≠0` 的旋转焊盘用 AABB 外接矩形会偏保守、可能误报，结果里以 `rotatedPads` 标注需人工复核；全圆弧丝印的适用封装判 `indeterminate`，不判 pass |

