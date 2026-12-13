# beta 写 API 复测报告（2026-12-14）

用户于 00:22 授权「复测 beta 写 API」。本轮**只做复测与证据归档**，不改 `apply.py` 白名单、不改 `plan.py` 的 `EXECUTION` 语义、不实装任何自动改版 op。

## 1. 环境与授权边界

| 项 | 值 |
|---|---|
| 客户端 | `D:\soft\lceda-pro\lceda-pro.EXE` |
| doctor（复测前） | `ok:true, connected:true, bridgeVersion:4.1.128.eafc08c8, versionMatch:true, resultChannel:true` |
| doctor（复测后） | 同上，客户端未崩溃，仍在线 |
| 会话 | `060e6374-dc8e-409d-9152-6efd5b65668a`，`open --headless true` → `session close --destroy` |
| 靶子 | `examples/li-ion-555-breathing.eprj3` 的**临时副本**，正式工程未触碰；未改任何 ACL/系统设置 |

复测前另一次 doctor 为 `connected:false`（GUI 未启动）；用户启动并登录客户端后变为 `connected:true`，这是本次复测唯一的硬前提。

## 2. 方法

```
lceda-pro doctor
lceda-pro open --path <副本>.eprj3 --headless true
lceda-pro invoke --session <id> --code-file probe.js        --timeout 45000
lceda-pro invoke --session <id> --code-file probe-save.js   --timeout 140000
lceda-pro invoke --session <id> --code-file probe-delete.js --timeout 45000
lceda-pro session close --session <id> --destroy
```

三段脚本、三段 CLI 原始输出信封、以及 `baseline.json` / `after.json` / `after-save.json` 三份文件哈希状态均在本目录归档。API 签名来自 `lceda-pro doc api --class-name PCB_PrimitiveString --method-name create|modify|getAll|delete`（`callPath=pcb_PrimitiveString`，6 个方法全部标 beta），探测参数直接采用官方文档示例。

## 3. 结果

### 阶段 1：create / modify / get / getAll（13.279 s，全部 ok）

| 阶段 | 结果 |
|---|---|
| waitForReady / openPcbDocument | ok，`pcbUuid=d4b7e443244fe0e3` |
| getAll.before | count=0 |
| create | `primitiveId=abed12bd6e131289`，type=String，layer=3，text=`JLC_BETA_RETEST_PROBE`，fontSize=45 |
| get.afterCreate | text/fontSize 与创建值一致 |
| modify | `{text:'JLC_BETA_RETEST_UPDATED', fontSize:60}` 返回对象，读回为新值 |
| get.afterModify | text=`JLC_BETA_RETEST_UPDATED`，fontSize=60 |
| getAll.after | count=1 |

**落盘核对：5 个文件 sha256 全部与基线相同，size 变化均为 0。** 再次印证项目既有判据「API 返回 true 不等于已写盘」——`create/modify` 只改编辑器内存文档模型。

### 阶段 2：显式保存（542 ms，全部 ok）

`eda.pcb_Document.save()` → `saved:true`；`waitForAllDocsConsistent` → `ok:true, timeout:false`；`waitForPersistReady` → `ok:true, pendingDocs:[]`。

| 文件 | 基线 size / sha256(前 20) | save 后 size / sha256(前 20) | 结论 |
|---|---|---|---|
| `pcb/PCB1.epcb2` | 243892 / `d096c5e79bb446792814` | 244243 / `1c011b05ff626d336ba5` | **+351，真落盘** |
| `li-ion-555-breathing.eprj3` | 1713 / `01041ab30a9531460f88` | 1713 / `6152fe078206feeeac99` | 工程清单更新 |
| `sch/**` 三个文件 | — | — | 未变 |

`.epcb2` 内 `JLC_BETA_RETEST_UPDATED` 出现 1 次、原始 `JLC_BETA_RETEST_PROBE` 0 次（modify 生效而非新增）；副本仍可被 `scripts/pcb_dfm.py` 正常解析，格式未破坏。

### 阶段 3：delete + save（426 ms，全部 ok）

`delete([id])` → `deleted:true`；`getAll` 1→0；`save()` → `saved:true`。落盘后 `pcb/PCB1.epcb2` size=**243950**（比基线 +58），`JLC_BETA_RETEST` 字符串 0 次。

> 值得记入 P1（字节级恢复）的边界：删除确实生效、文本图元归零，但**文件没有回到原始字节**（残留 58 字节元数据/历史记录）。因此不能假设「delete 掉自己加的图元」就等于字节级还原。

## 4. 结论与不夸大的边界

- 在本机 4.1.128.eafc08c8 上，`pcb_PrimitiveString` 的 create / modify / get / getAll / delete **均可用且不崩溃**，配合 `eda.pcb_Document.save()` 能真实落盘。历史交接里「CLI/GUI/参数调整均复现崩溃、非用法问题」的陈述**在此环境/此版本下已不成立**，README 与 `plan.py` 注释据此纠偏；DEVLOG 历史条目保留原文不改，由新交接说明推翻关系。
- **未测**：线/圆弧/板框/keepout/填充等其他图元 API；`pcb.silkAvoid / pcb.edgeFit / pcb.keepout` 三个 op 实际需要的 API 组合；跨会话持久性；GUI 交互路径；其他 bridge 版本。结论限定于本次环境。
- **未做**：任何自动避让/贴合算法、白名单开放、回归用例与能力矩阵升级。三个 op 仍是占位/advisory，要解锁属于新一轮工作（改 `apply.py` 白名单、`plan.py` EXECUTION、补回归与文档），本轮未动。
- 复测全程未触碰正式工程；会话已 destroy，客户端 doctor 仍全绿。
