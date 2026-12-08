# 嘉立创 EDA 审查改版 Agent

**参赛话题：`#嘉立创EDA AI生态热身赛`**

> 本仓库参加 oshwhub「AI 驱动硬件开发工具生态热身赛」（报名期 2026-12-03 ~ 2027-02-12），赛道：**AI Agent 赛道**。

---

## 项目简介

一个接入 DSH（DeepSeek Harness）的硬件工程审查 Agent：在对话中读取嘉立创 EDA 专业版工程，先做**只读检查**（规则引擎 + LLM 语义分析），给出可审阅的**改版方案 diff**，经工程师**明确审批**后才执行白名单内的写入，写入后自动复验（网表比对 + DRC）。

核心取向是**人在回路**：Agent 不替工程师拍板，只负责把「哪里有问题、建议怎么改、改完验证了什么」讲清楚，把决定权留在人手上。

> 当前状态：**立项与脚手架阶段**。仓库结构、工程数据路线、依赖来源已确定；审查逻辑与测试案例尚未实现，详见 [状态](#状态与路线图)。

## 使用场景

| 场景 | 说明 |
|---|---|
| 原理图评审 | 检查未连接引脚、网络命名冲突、极性接反、缺少去耦、分压比与参考电压不匹配 |
| PCB 评审 | 检查间距、线宽、板边、钻孔、丝印压焊盘等可制造性问题 |
| 改版建议 | 针对发现的问题生成结构化 diff，逐条说明依据与影响面 |
| 变更复验 | 审批通过并写入后，重跑网表比对与 DRC，输出前后对照 |

## 安装步骤

前置条件：

| 依赖 | 要求 |
|---|---|
| 嘉立创 EDA 专业版桌面客户端 | **≥ 4.1.70**（CLI 门槛）；Source API 需 ≥ 4.1.83；Not-Connect 标记需 ≥ 4.1.116 |
| Node.js | ≥ 18（用于运行官方 `easyeda-eprj3` 脚本） |
| DSH | DeepSeek Harness，用于承载 Agent 与工具调用 |
| 操作系统 | Windows / macOS / Linux（本文以 Windows 为例） |

```bash
# 1. 克隆仓库
git clone https://github.com/WeiZuoFeng/jlc-review-agent.git
cd jlc-review-agent

# 2. 放置官方 Skill（两个都来自嘉立创官方 GitHub 组织）
#    easyeda-cli  -> %USERPROFILE%\.claude\skills\easyeda-cli
#    easyeda-eprj3 -> 任意工具目录，或本仓库 tools/

# 3. 确认客户端可用
lceda-pro doctor        # 期望 ok:true、connected:true、versionMatch:true
lceda-pro mode query    # 记录运行模式（ONLINE / HALF_OFFLINE / OFFLINE）
```

## 运行命令

```bash
# 环境自检
lceda-pro doctor
lceda-pro session list

# 由 design.json 构造本地 .eprj3 工程（不写客户端工程库）
node scripts/build.js --design design.json --dir <project>.eprj3 --plan
node scripts/build.js --design design.json --dir <project>.eprj3 --report build.json

# 在客户端打开本地工程（双向同步）
lceda-pro open --path <project>.eprj3

# 客户端权威 DRC（本地 drc.js 仅作近似参考）
node scripts/eda.js run --dir <project>.eprj3 --file check.js --pcb

# 导出制造文件
node scripts/eda.js run --dir <project>.eprj3 --file export.js --pcb --save
```

> 上述 `scripts/build.js`、`scripts/eda.js` 来自官方 `easyeda-eprj3` skill，本仓库后续会以 `skills/` 形式固化调用封装。

## 测试案例与预期结果

赛事要求 ≥3 个可运行测试案例。下列为**规划中的验收标准**，当前尚未实现（实现后此表会更新为可通过的命令与真实输出）：

| # | 案例 | 输入 | 预期结果 | 状态 |
|---|---|---|---|---|
| 1 | 未连接引脚检出 | 含 1 个悬空引脚的原理图 | 报出 `E001` 级别问题，定位到 器件+引脚，且不误报显式 NC 引脚 | 规划中 |
| 2 | 极性接反检出 | LED / 电解电容正极接地的原理图 | 报出极性反转问题，并给出正确接法 | 规划中 |
| 3 | 改版后复验 | 审批通过的最小 diff | 写入后网表与 DRC 复验通过，输出前后对照 | 规划中 |
| 4 | 只读不写 | 任意工程 | 检查阶段结束后工作区文件哈希不变 | 规划中 |

## 工程数据决策：一律使用本地 `.eprj3`

这是踩过坑之后**拍板**的路线，不是偏好：

1. **不依赖 `createProject`**。客户端处于 ONLINE 模式时，`dmt_Project.createProject` 的 `fileFormat: EPRJ3` 会被忽略，工程不会生成本地文件夹；且 ONLINE 无法切换到半离线/离线。
2. **CLI 没有"另存为本地 `.eprj3`"接口**（实测 `saveAs` / `exportProject` / `download` / `eprj` 均无命中），因此无法把云端工程导出成本地文件夹。
3. **落地方式**：工程目录由官方 `easyeda-eprj3` skill 的 `build.js` 从 `design.json` 构造，再用 `lceda-pro open --path` 打开，进入双向同步。
4. **DRC 口径**：以客户端 `pcb_Drc.check` 为权威；本地 `drc.js` 是 AABB 简化几何近似，仅作快速参考。两者冲突时以客户端为准。

## 已知限制

- **ONLINE 模式与本地 `.eprj3` 互斥**：如上，需绕开 `createProject` 才能拿到本地工程。
- **客户端自动布线器不遵守 `design.json` 的间距规则**：实测路由器按自身更小间距布线，本地 DRC 会报大量间距项，而客户端 DRC 通过。要 10 mil 干净需手写走线或改工程规则配置。
- **No-Connect 与 `"NC"` 不等价**：`design.json` 里标 `"NC"` 只保证不生成连线，不会在图页生成 No-Connect 图元，客户端仍可能报空网络焊盘。
- **本地 DRC 为近似**：AABB 包络在斜角、圆弧、异形焊盘处偏保守。
- **审查逻辑尚未实现**：当前仓库只有立项脚手架、工程数据路线与依赖说明。

## 依赖的官方 Skill 与许可

| Skill | 来源 | 许可 | 用途 |
|---|---|---|---|
| `easyeda-cli` | https://github.com/easyeda/easyeda-cli-skill （本地位于 `C:\Users\hp\.claude\skills\easyeda-cli`） | Apache-2.0 | 通过客户端内置 CLI 驱动编辑器（doctor / open / invoke / doc / 导出） |
| `easyeda-eprj3` | https://github.com/easyeda/easyeda-eprj3-skill | MIT | 由 `design.json` 构造 `.eprj3` 工程并做本地检查 |
| `easyeda-format` | https://github.com/easyeda/easyeda-format-skill | MIT | 设计文件格式定义与校验（生成图元时参考） |

上述 Skill 均为嘉立创（EasyEDA）官方仓库发布。本仓库**引用而不复制**其实现；如需随仓库分发，会在 `skills/` 下保留原始 LICENSE 与出处。

## 目录结构

```
.
├── README.md
├── DEVLOG.md          # 从项目启动起的真实连续记录（评审用）
├── .gitignore
├── skills/            # 对官方 Skill 的封装与调用约定
├── rules/             # 审查规则（硬指标：DRC/ERC/网表类）
├── scripts/           # 可执行脚本（构造、检查、导出）
├── tests/             # 可运行测试案例
├── examples/          # 示例工程与最小复现
└── .review/           # 审查结果、diff 与审批记录（运行期产物）
```

> `.review/` 用于落地「审批状态机」：每条改版建议都有 `proposed → approved/rejected → applied → verified` 的落盘记录。

## 状态与路线图

- [x] 环境自检（`lceda-pro doctor` 通过，4.1.126）
- [x] 官方 CLI 工具链跑通（本地 `.eprj3` 构造 → 客户端布线 → Gerber/BOM/坐标导出）
- [x] 工程数据路线拍板（本地 `.eprj3`）
- [x] 仓库脚手架与记录归档
- [ ] 只读检查器（规则引擎部分）
- [ ] LLM 语义审查层
- [ ] 改版 diff 生成与审批状态机
- [ ] 写入白名单与复验闭环
- [ ] ≥3 个可运行测试案例

## 记录约定

- `DEVLOG.md`：里程碑、决策、踩坑与纠错——**只追加，不改写历史**，保证评审可追溯。
- `.workbuddy/memory/<date>.md`：日常流水，不进入本仓库。

## 联系与致谢

感谢嘉立创 EDA 团队开放 CLI、Source API 与官方 Skill。问题反馈请开 Issue。
