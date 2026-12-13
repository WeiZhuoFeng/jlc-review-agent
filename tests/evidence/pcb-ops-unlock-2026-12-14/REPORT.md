# 三个 PCB op 解锁：API 探测与端到端证据（2026-12-14）

用户授权「解锁」。本轮完成 `pcb.silkAvoid / pcb.edgeFit / pcb.keepout` 的实装，但**三条路径并不相同**，如实记录如下。所有写入都在 `examples/li-ion-555-breathing.eprj3` 的临时副本上进行，正式工程未触碰；客户端 `doctor` 复测前后全绿（4.1.128.eafc08c8）。

## 1. API 探测结论（原始信封与脚本见本目录 `invoke*.json` / `probe-pcb*.js`）

| 画布级类 | getAll 实测 | 写 API | 结论 |
|---|---|---|---|
| `pcb_PrimitiveString` | 0（上轮复测） | create/modify/delete 全可用 | 文本图元，与三个 op 无关 |
| `pcb_PrimitiveLine` | 133 条，仅层 1(124)/2(9) | `create('',1,...)` 成功；`create('',3,...)` 报 `Cannot read properties of undefined (reading 'primitiveId')` | **只管铜层导线**，不承载丝印/板框 |
| `pcb_PrimitivePolyline` | **1 条，层 11（板框）**，`polygon=["R",0,1500,2400,1500,0,0]` | modify(lineWidth) 成功、get 读回一致 | **板框走这里** |
| `pcb_PrimitiveRegion` | 0 | create/modify/get/getAll 全成功 | **keepout 走这里** |
| `pcb_PrimitiveImage` | 0 | 未测 | 无关 |

另有两个实测坑：
- `pcb_PrimitivePolyline.getAll('', 3)` 与 `getAll('', 11)` 都返回 0，而不带参数能拿到层 11 的那条 —— **按层过滤参数不可靠**，实装时不依赖过滤，直接取全部后自行处理。
- `pcb_PrimitiveRegion.get()` 不返回 `regionName`，故 `modify` 的 `regionName` 生效与否不作为判据。
- 层枚举（`TPCB_LayersOfLine`）：3=顶层丝印、11=板框层，来自 `doc api --class-name TPCB_LayersOfLine`。

**封装内丝印 POLY 不暴露为画布级图元**：`pcb_silk.py` 判定的违规丝印是 FOOTPRINT 块内 `POLY(id=e1, layerId=3, path=[-19.69,-19.69,"L",-19.69,19.69])`，画布级三个类都拿不到它。因此 `pcb.silkAvoid` 不能走 beta 写 API，改走本地确定性文本修复。

## 2. 三条实装路径

| op | 路径 | 落盘判据 |
|---|---|---|
| `pcb.silkAvoid` | `scripts/silk_avoid.py`：用 `pcb_silk.detect()` 找违规 → 候选轴向平移搜索 → 只替换目标行 `"path":[...]` → **复跑 detect 要求违规数下降** | sha256 变化 + 业务复检；含 ARC 的丝印保守跳过；找不到可行平移向量直接报错 |
| `pcb.edgeFit` | `apply._op_edge_fit`：`pcb_PrimitivePolyline.modify(id, {polygon: createPolygon(...)})` → get 读回 polygon → `pcb_Document.save()` → 一致性等待 | `.epcb2` sha256+size 变化 + 读回 polygon 与期望一致 |
| `pcb.keepout` | `apply._op_keepout`：`pcb_PrimitiveRegion.create/modify` → get → save → 一致性等待 | 同上，且返回 primitiveId / layer / ruleType |

参数驱动边界：`edgeFit` 与 `keepout` 必须由调用方在 `params` 里给出明确的 `primitiveId` / `polygon` / `layer` / `ruleType` 等目标值，**不含自动计算避让或贴合算法**；`silkAvoid` 是唯一自动算平移量的 op。三者的 `execution` 均从 manual-only 升为 auto，白名单 handler 不再是 `_not_implemented`。

## 3. 端到端结果（`e2e-results.json`）

在干净副本上依次跑三个 handler：

1. `pcb.silkAvoid {}` → `applied`，违规 1→0，`path` x 平移 +18，sha `d096c5e7…`→`3315983…`，size -2（最小 diff，仅目标行变化）。
2. `pcb.edgeFit` 改板框宽 2400→2500、lineWidth 10→12 → 读回 polygon 一致，sha→`c73b579…`，+13。
3. `pcb.keepout` 创建层 1、规则 [2,5] 的禁布区 → 返回 `primitiveId=f7967e959dcf849e`，sha→`5bf1c570…`，+243。

三次写入的 sha 均真实变化；客户端全程未崩溃。回归 `tests/pcb_ops_checks.py`（59 项）另用 fake 会话验证「API 返回 saved=true 但磁盘没变」时两个客户端 op 都必须报错，并用变异测试确认该断言不是恒真。

## 4. 不夸大的边界

- 只在 4.1.128.eafc08c8 上实测；未测其他 bridge 版本、GUI 交互路径、跨会话持久性。
- `silkAvoid` 直接改本地 `.epcb2`，**执行期间不应有客户端会话打开同一工程**（与经客户端写的两个 op 不同）；`.epcb2` 为文本 JSON 行格式，改坐标只替换目标行 `path` 字段。
- `edgeFit` / `keepout` 是参数驱动，不是自动算法；「自动算板框贴合尺寸」「自动决定 keepout 区域」仍未实现。
- 三个 op 的回归使用 fake 会话做纯本地 CI 验证；真实客户端端到端证据在本目录，CI 不跑客户端。
