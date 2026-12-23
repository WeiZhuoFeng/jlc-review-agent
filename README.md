# 嘉立创 EDA 审查改版 Agent

**参赛话题：`#嘉立创EDA AI生态热身赛`**

> 本仓库参加 oshwhub「AI 驱动硬件开发工具生态热身赛」（报名期 2026-12-03 ~ 2027-02-12），赛道：**AI Agent 赛道**。

---

## 项目简介

一个接入 DSH（DeepSeek Harness）的硬件工程审查 Agent：在对话中读取嘉立创 EDA 专业版工程，先做**只读检查**（**确定性规则引擎 + 证据引用门禁；代码零 LLM 依赖**，语义判断交给宿主或人工），给出可审阅的**改版方案 diff**，经工程师**明确审批**后才执行白名单内的写入，写入后自动复验（网表比对 + DRC）。

核心取向是**人在回路**：Agent 不替工程师拍板，只负责把「哪里有问题、建议怎么改、改完验证了什么」讲清楚，把决定权留在人手上。

> 当前状态（截至 2026-12-23）：**核心闭环已打通（2026-12-09）**。审查 Skill 契约、规则表、`scripts/` 下 15 个模块、4 个实测案例与十三套 706 项本地回归均已实现；审批门禁（哈希链、无后门、白名单）可验证；`apply` 已接入真实 EDA 会话，`sch.setNoConnect` + `pcb.importChanges` 实测让客户端 DRC 归零（`passed:true`）；`sch.replacePart` 受限 MVP 已实装并本机实测落盘。白名单 9 个 op 中现有 7 个可自动写入（含 2026-12-14 解锁的三个 PCB op）；`sch.addDecap` 只出建议、`sch.fixNetLabel` 仍为占位，属已知限制，详见 [审查 Skill](#审查-skill) 与 [状态](#状态与路线图)。

## 目标验收表

对照立项时填写的项目目标逐条列出验收标准与当前完成情况，供评审逐项核验。图例：✅ 达成 / 🟡 部分达成（难点已定位） / ⬜ 待办。

| # | 立项目标 | 验收标准 | 当前状态 | 证据 |
|---|---|---|---|---|
| 1 | 人在回路审查 Agent：检查→方案→审批→改版→复验 | 自然语言发起检查，输出带证据的问题清单与 diff，审批后才改，改完自动复验 | ✅ **达成**：核心闭环全链实测通过（打通时 3 个入库 op：setNoConnect / importChanges / replacePart，现为 7 个），`verify` 拿到 `passed:true` 且重开不回退；`sch.addDecap` 只出建议、`sch.fixNetLabel` 仍为占位，属已知限制；方案在审批前按执行能力分区标注，独立 CLI 不依赖宿主加载 | [闭环已打通](#闭环已打通2026-12-09)、[case3](tests/case3.md) |
| 2 | 检查范围：DRC / DFM / 供应链 / 叠层阻抗 / 需求一致性 | 每项有判定依据；确定性项走规则、语义项走 LLM；证据落盘 | ✅ 达成（**口径已调整**：不引入 LLM 语义层，需求一致性由宿主/人工判断，见[边界决定](#boundary-decisions)）：五项判定依据齐备（3 份规则表 + 证据引用门禁 + 证据落盘）；DRC/DFM 有实测证据，供应链/叠层缺真实输入时按规则输出 `indeterminate`（非失败，不推测） | [rules/](rules/)、[判定来源](skills/review/SKILL.md)、[证据目录](tests/evidence/) |
| 3 | 改版边界：原理图级 + PCB 局部；禁止全自动布局布线与从零生成整板 | 写操作白名单机器可读，列表外一律拒绝 | ✅ 完成 | [apply.py](scripts/apply.py)、[SKILL.md](skills/review/SKILL.md) |
| 4 | 审批门禁：显式批准、落盘可审计、可回滚 | 未批准零改动；无跳过参数；哈希链可发现朴素改写；改前快照 + 失败三方比对恢复（只回滚 agent 写入态、保留用户手动微调、证据不全标不可判定不回滚）。**无密钥哈希链不防有权重写**，见 FAQ | ✅ 完成并通过门禁回归 | [case3](tests/case3.md)、[schema](.review/decision-log.schema.json) |
| 5 | EDA 接入：本地 `.eprj3` + CLI + 官方 API | 不依赖云端工程；DRC 只认客户端结果 | ✅ 完成 | 见下方「工程数据决策」节 |
| 6 | 平台无关：同一份 SKILL.md 跨宿主可用 | 不调用宿主专有 API、无机器绝对路径 | ✅ 完成 | [SKILL.md](skills/review/SKILL.md) 第 7 节 |
| 7 | 开源交付物：公开仓库 + 连续 commit + 中文 README + ≥3 案例 | 仓库公开、从立项起连续 commit、README 含安装/运行/预期、3 案例可跑 | ✅ 完成（自 2026-12-08 立项起连续 commit；数量随迭代增长，详见 git log） | 本文件、[DEVLOG.md](DEVLOG.md)、[tests/](tests/) |
| 8 | 模型验证：基于 DSH（DeepSeek）运行全部案例 | 记录模型版本、运行命令与结果 | ✅ 完成（宿主模型 DeepSeek-V4.1-Flash；**这是宿主运行记录，本仓库脚本本身不调用任何 LLM API**，不依赖特定模型） | [三个案例](#测试案例与预期结果)、DEVLOG.md |

> 目标 1 核心闭环已打通，唯一未实装的 `sch.fixNetLabel`（另 `sch.addDecap` 仅建议）如实列为已知限制；目标 2 的五项判定依据齐备，其中供应链/叠层缺真实输入时按规则输出 `indeterminate`（**有判定依据但不猜测**，非失败、非隐瞒），详见「已知限制」。其余目标均可按表中证据核验。

## 使用场景

| 场景 | 说明 |
|---|---|
| 原理图评审 | 检查未连接引脚、网络命名冲突、极性接反、缺少去耦、分压比与参考电压不匹配 |
| PCB 评审 | 检查间距、线宽、板边、钻孔、丝印压焊盘等可制造性问题 |
| 改版建议 | 针对发现的问题生成结构化 diff，逐条说明依据与影响面 |
| 变更复验 | 审批通过并写入后，重跑网表比对与 DRC，输出前后对照 |

## 安装步骤（别人照着做即可）

本作品不是装进嘉立创的插件，而是跑在 DSH / WorkBuddy 里的**工作流 Skill** + 一组脚本。完整配置分三层：① 装依赖与官方 Skill → ② 接入本作品的审查 Skill → ③ 检查你自己的板。**三层缺一不可**——只做第 ① 层（clone + doctor）是配不好这个 Skill 的。

前置条件（新电脑缺哪装哪，AI 可用系统自带 `winget` 代装）：

| 依赖 | 要求 | 用途 |
|---|---|---|
| 嘉立创 EDA 专业版桌面客户端 | **≥ 4.1.70**（CLI 门槛）；Source API ≥ 4.1.83；Not-Connect 标记 ≥ 4.1.116（建议装最新稳定版） | 唯一能读写 `.eprj3` 的通道；`lceda-pro` CLI 内置其中、无需单独下载，**只有桌面版有，网页版不行** |
| Node.js | ≥ 18 | 运行官方 `easyeda-eprj3` 脚本 |
| Python | 3 标准库 | 运行本仓库脚本 |
| Git（含 Git Bash） | 任意版本 | clone 仓库、跑 `.sh` 脚本 |
| DSH 或 WorkBuddy | 任一宿主 | 承载审查 Skill、跑对话；独立 CLI 不依赖它 |

下文命令以 Windows / Git Bash 为例，macOS / Linux 同样适用。

### 新电脑从零开始？

两种方式，任选其一——**都是"AI 干绝大部分，你只做装客户端那一步"**：

- **方式一（省事，推荐）**：把下面这段发给 DSH / WorkBuddy，让它自己 clone、装 Git/Python/Node、下载官方 Skill、自检、跑到方案。**只有"装嘉立创 EDA 专业版客户端 + 打开一个工程窗口"必须你本人做**（GUI 授权，AI 绕不过也不能虚报 `connected:true`）：

  ```text
  请从零配置审查 Skill 并跑通示例工程，仓库地址：
  https://github.com/WeiZhuoFeng/jlc-review-agent.git

  自动做这些，每步如实报告，失败就停、不要假装成功：
  1. clone 仓库，读 README.md 和 install/新电脑从零安装.md。
  2. 检查 git/python/node，缺的用 winget 自动装（Git.Git / Python.Python.3.12 / OpenJS.NodeJS.LTS），
     装完重开终端验证版本。python --version 若弹商店或报 9009 是占位命令，卸载后重装官网包并勾 Add to PATH；
     弹 UAC 就告诉我需要我本人点「是」。
  3. 查 lceda-pro doctor：若客户端没装，把 https://lceda.cn/page/download 发我、停下让我本人装专业版（非标准版）；
     若 connected:false，让我打开一个工程窗口。只有 ok:true 且 connected:true 才继续。
  4. 跑 bash install/install.sh --strict → install/install-skill.sh（--strict 会在缺依赖/下载失败/doctor 未三项全绿时非 0 退出，避免自动化误判装好）。
  5. 跑 python install/selftest.py --run-tests，要求 ok:true。
  6. 跑 bash run.sh，停在 await_confirm 出方案；DRC 报 indeterminate 要如实说明，不当成功。
  7. 不要手动改 install/autoload-evidence.json：selftest 已按 machine（hostname）校验，仅防跨机误报、不防冒充，旧机器证据在本机自动回落 false；等本人在新窗口实测后再回填。
  8. 汇总：哪些成功、哪些要我本人处理。

  红线：客户端 GUI 安装/登录/开窗口只能我本人做，不许虚报 connected:true；
  没有我本人在新窗口实测，不许写 dshAutoLoadVerified:true；绝不自动 approve/apply。
  ```

- **方式二（自己照着点）**：按 [`install/新电脑从零安装.md`](install/新电脑从零安装.md) 一步步来——打开哪个网站、下载哪个包、怎么装、怎么验证，写得很全。

> 自动配置的详细分工、你本人那一步的操作、配好后验证命令，见工作区 `DSH交接/12-给AI的自动配置提示词-2026-12-16.md`。**换机器注意**：clone 下来的 `install/autoload-evidence.json` 是旧机器的实测证据，`selftest.py` 已按 `machine`（当前 hostname）强制校验，不匹配自动输出 `false`，不需要手动改名；等本人在新窗口实测后再回填。

### 环境已就绪：两条命令

- **只装环境**（探测路径 + 下载官方 Skill + doctor + `env.json`）：Windows PowerShell 用 `powershell -ExecutionPolicy Bypass -File install\install.ps1`，macOS / Linux / Git Bash 用 `bash install/install.sh`。脚本只探测标准路径、不写死机器绝对路径；自定义位置用环境变量 `LCEDA_PRO_DIR`、`NODE_EXE_DIR`。**不装客户端**（GUI 授权必须本人做）。自动化/CI 门禁请加 `--strict`：缺 node/Python 或版本不足、官方 Skill 下载失败、doctor 未 `ok/connected/versionMatch` 三项全绿时非 0 退出；默认模式仍写 `env.json` 但会明确汇总未就绪项。`env.json` 与 `tools/` 为安装生成物，已 `.gitignore`。`env.json` 的 `officialSkillCommits` 记录三个官方 Skill 的实际 commit；要跨机器复现同一版本，用 `EASYEDA_SKILL_PINS="easyeda-cli=<sha>;easyeda-eprj3=<sha>;easyeda-format=<sha>"` 按仓库分别锁定（单值回退 `EASYEDA_SKILL_COMMIT`），锁定失败在 `--strict` 下会非 0 退出
- **一路跑到方案**（推荐）：`bash run.sh` 串起「装环境 → 装审查 Skill → 十三套自检 → `check` → `init`/`append inspect` → `plan`」，停在 `await_confirm` 出 diff 等你批准。参数 `--project <工程>` / `--proposal <json>` / `--skip-install` / `--help`；路径可用 `NODE_EXE`/`LCEDA_EXE`/`PYTHON_EXE`/`BRIDGE_JS`/`DESIGN_JSON` 覆盖。**硬门禁：绝不自动批准、绝不执行 apply；`plan` 未生成方案或审批链校验失败时脚本非 0 退出，不打印不存在的 diff/approve 模板。** 已实测 `--skip-install` 在 DRC `indeterminate` 时退出 1 并说明原因、不伪绿。

下面三层是**手工配置**细节（脚本跑过后可跳过）；approve/apply/verify 由你本人审阅 diff 后手动执行。

> 两个 `.ps1` 均为 **UTF-8 with BOM** 编码（含中文注释），需 **PowerShell 5.1+**；若另存为无 BOM，5.1 会按 ANSI(GBK) 解码导致语法错误。脚本写出的 `env.json` 反过来是**无 BOM UTF-8**（Python `json.load` 读 BOM 会崩），两者不矛盾。

### 第一层：依赖与官方 Skill

手工步骤（脚本跑过后可跳过）：

```bash
# 1. 克隆仓库
git clone https://github.com/WeiZhuoFeng/jlc-review-agent.git
cd jlc-review-agent

# 2. 下载两个嘉立创官方 Skill（来自官方 GitHub 组织，Apache-2.0 / MIT）
#    easyeda-cli:   https://github.com/easyeda/easyeda-cli-skill
#    easyeda-eprj3: https://github.com/easyeda/easyeda-eprj3-skill
#    easyeda-format（可选，格式参考）: https://github.com/easyeda/easyeda-format-skill
#
#    放置位置：
#    - easyeda-cli  -> %USERPROFILE%\.claude\skills\easyeda-cli（Claude Code 的加载路径；
#                      DSH/WorkBuddy 下由第 4 步的 Skill 加载动作接管，放哪都行）
#    - easyeda-eprj3 -> 任意工具目录，或本仓库 tools/；后续命令引用它的 scripts/eda.js

# 3. 确认客户端可用（若 lceda-pro 不在 PATH，换成客户端安装目录下的全路径，
#    Windows 例："D:/soft/lceda-pro/lceda-pro.exe"）
lceda-pro doctor        # 期望 ok:true、connected:true、versionMatch:true
lceda-pro mode query    # 记录运行模式（ONLINE / HALF_OFFLINE / OFFLINE）
```

### 第二层：接入本作品的审查 Skill（关键，最易漏）

上面第 2 步放的是**嘉立创官方 Skill**，不是本作品的审查 Skill。你的审查 Skill 在仓库内 `skills/review/SKILL.md`，必须**显式加载进宿主**才生效：

- 在 DSH / WorkBuddy 里把 `skills/review/SKILL.md`（连同 `skills/review/reference/api-names.md`）作为 Skill 加载，或直接在会话里喂给它并说"按这个 SKILL.md 执行"
- WorkBuddy 侧可跑 `install/install-skill.ps1`（或 `.sh`），把 Skill 复制到用户级技能目录 `~/.workbuddy/skills/reviews/` 尝试自动加载；脚本同时生成 `install/START_PROMPT.txt`，DSH 新窗口可直接粘贴
- **安装自检（正式步骤）**：`python install/selftest.py --run-tests`，输出 `ok:true` 才算装好；它检查 Skill 本体、仓库指针、规则/schema/测试/CLI 和十三套回归。字段 `dshAutoLoadVerified` 由实测证据文件 `install/autoload-evidence.json` 驱动——**无证据、字段不全或 `machine` 与当前主机不匹配一律 `false`，自检脚本绝不冒充已验证**。可用 `--skill-dir` 指定非默认目录，`--out` 落盘 JSON 证据
- **DSH 自动加载：已于 2026-12-15 由本人新窗口实测确认生效**（新窗口无需粘贴即识别 Skill、按 `inspect→plan→await_confirm` 走并停在确认处、不自行写工程；审批链 3 条哈希校验通过）。证据见 `install/autoload-evidence.json`，宿主版本号截图未显示故记为"未记录"，不臆造。步骤与判定标准见工作区 `DSH交接/10-…`、`11-…`。证据绑定 `machine`（hostname，仅防跨机误报、不防冒充）、不跨机器迁移（由 selftest 程序强制校验），换环境/换机器需各自实测
- 加载后 Agent 才具备 `inspect → plan → await_confirm → apply → verify` 的全流程能力

### 第三层：检查你自己的板

先让你的工程在编辑器里可达，再在对话里发起检查：

```bash
# 1. 用客户端打开你自己的工程（本地 .eprj3 目录）
lceda-pro open --path <你的工程>.eprj3
# 2. 确认连接正常（三项全绿）
lceda-pro doctor
```

然后在 DSH / WorkBuddy 对话里说：

> 用审查 Skill 检查 `<你的工程>.eprj3`，给出问题清单和改版方案

**检查的是"工程"，不是当前打开的那一张原理图或一块 PCB。** 脚本按 `.eprj3` 文件夹读取里面的 `sch/`（原理图）与 `pcb/`（PCB），检查会同时覆盖 PCB 的 DRC、原理图 ↔ PCB 网表比对、DFM 等。所以对话里要说"工程"并给出本地路径，别说"我打开了一张原理图/PCB"——那样既拿不到路径，也只检查一半。"打开"其实是两件事：在客户端打开工程窗口让 `doctor` 的 `connected:true`（你本人做），以及把工程路径告诉 Agent（让它知道读哪个文件夹），两者都给才顺畅。

没有本地工程可用嘉立创 EDA 专业版打开后另存为本地，或用官方 `easyeda-eprj3` skill 由 `design.json` 构造。Agent 按 `inspect → plan → await_confirm → apply → verify` 走、在确认处停下等你批准的完整流程，见下面[路径 A：对话式](#路径-a对话式主用法)。

### 常见坑与故障排查

- **API 参考（唯一事实来源）**：所有 EDA 调用名与参数一律查 [`skills/review/reference/api-names.md`](skills/review/reference/api-names.md)；`SKILL.md` 不内联 API 拼写
- **客户端连接失败**：先跑 `lceda-pro doctor`，要求 `ok:true` / `connected:true` / `versionMatch:true`。`connected:false` 说明没有可用的客户端会话——启动嘉立创 EDA 专业版并打开一个工程窗口；`lceda-pro` 不在 PATH 则换成客户端安装目录下的全路径；版本不匹配则升级客户端（CLI 内置于 ≥ 4.1.70 的专业版）
- **常见判定与错误码**：`indeterminate` = 缺可信输入（如客户端未开、供应链/叠层无数据），**不是失败也不是通过**，按诚信设计不猜测；`REPLACE_REJECTED` = 换料被内部容差判定拒绝，工程零改动，`libraryUuid` + `name` 必须由人工提供；`aborted` = 失败终态，附三方比对恢复报告（只回滚 agent 写入态、保留用户手动修改）
- DRC 只认客户端结果，本地 `drc.js` 仅供参考
- Windows 下 `$(command -v node)` 可能返回 `/c/.../node` 形式，Python 不认，脚本里直接写 `node.exe` 绝对路径
- `importChanges` / `save()` 返回 `true` 不算落盘，成功看磁盘 sha/size 是否真的变了
- **证据文件怎么读**：`inspect.json` / `diff.json` / `verify.json` / `decision-log.json` 等各文件含义与哈希链说明见下面[「证据与记录」](#证据与记录)；HTML 报告的证据对照卡片见同节
- **退出码约定**（`jlc-review.py` 透传底层脚本；`run.sh` 同口径）：

  | 码 | 含义 |
  |---|---|
  | `0` | 成功（`run.sh` 表示已停在 `await_confirm` 出方案，工程零改动） |
  | `1` | 业务拒绝：审批链/哈希校验失败、`plan` 拒绝基于 `indeterminate` 出方案、`selftest` / `validate-rules` 不通过、安装 `--strict` 依赖未就绪 |
  | `2` | 参数或前置错误：缺/未知子命令、后门或重复单值参数、approve 门禁前置不满足、argparse 报错、`check` 的 `doctor` 前置未通过 |
  | `3` | `apply` / `verify` 执行失败（含无客户端会话、写入失败回滚 `aborted`、复验不通过） |
  | `130` | `apply` 被用户中断（Ctrl+C），已按三方快照恢复 |

## 如何调用审查 Skill

前置条件与安装见上面[安装步骤](#安装步骤别人照着做即可)（不再重复）。装好后按下面两条路径之一检查你自己的板——仓库随附的示例工程只是试手和评审复现用，不是必选项。

### 路径 A：对话式（主用法）

```text
1. 按「安装步骤」配好三层（含加载 skills/review/SKILL.md）
2. 用客户端打开你的工程：lceda-pro open --path <你的工程>.eprj3
3. 在对话里说："用审查 Skill 检查 <你的工程>.eprj3，给出问题清单和改版方案"
4. Agent 按 inspect → plan → await_confirm → apply → verify 走：先只读检查给出问题清单和方案 diff，不会动你的工程
5. 到 await_confirm 停下，必须你本人回"批准"才真实改工程并复验；回"驳回"则带理由重出方案
6. 改完自动复验：网表比对 + 客户端 DRC，前后对照落盘到 tests/evidence/ 供你核对
```

**上面的 `<你的工程>.eprj3` 路径到底是什么、去哪找？** `.eprj3` 不是一个单独的文件，而是一个**工程文件夹**（名字以 `.eprj3` 结尾，里面装着 `sch/` 原理图和 `pcb/` PCB）。三种办法拿到它的路径：

- **最直接**：在 Windows 文件资源管理器里找到这个文件夹 → 按住 `Shift` 右键 →「复制文件地址（作为路径）」，粘贴到对话里即可。
- **拖进去**：把这个 `.eprj3` 文件夹直接拖进 DSH / WorkBuddy 输入框，路径会自动填好。
- **从客户端看**：用嘉立创 EDA 专业版打开该工程后，标题栏/最近打开的工程里能看到它所在的目录。

路径**带空格或中文时用英文引号包起来**，例如 `"D:\我的板子\my-board.eprj3"`；在仓库目录里也可用相对路径 `examples/li-ion-555-breathing.eprj3`（示例工程，可先拿它试手）。给相对路径时以运行命令的当前目录为基准，拿不准就用完整绝对路径。第 2 步 `lceda-pro open --path` 和第 3 步对话里，填的是**同一个路径**。

### 路径 B：独立 CLI（不依赖宿主自动加载，推荐给评审/CI）

仓库根的 `jlc-review.py` 把核心链路封装成 `init / check / inspect / plan / approve / apply / verify / log`
八个有序子命令，**不需要 DSH/WorkBuddy 自动加载 Skill**。它只做参数转发，实际判定仍由
`scripts/` 下已通过回归的脚本完成；人工审批门禁由 `state.py` 强制，
CLI 额外要求 `approve` 用 `human:` 主体（仅格式约束，无身份认证），**没有任何跳过审批的后门**。

```bash
python jlc-review.py --help                                  # 看全部子命令
python jlc-review.py init    --log <log.json> --project-path <仓库相对路径>.eprj3 --name <工程名>
python jlc-review.py check   --project <工程>.eprj3 --out <证据目录> --client "$(command -v lceda-pro)"
python jlc-review.py inspect --log <log.json> --actor agent:me --target-kind project --target-ref <工程名>
python jlc-review.py plan    --inspect <证据目录>/inspect.json --out <证据目录> --log <log.json> --actor agent:me --proposal <提案.json>
python jlc-review.py approve --log <log.json> --diff-hash <计划输出的diffHash> \
    --actor human:你的名字 --approval-source human-cli --target-kind project --target-ref <工程名>
python jlc-review.py apply   --log <log.json> --diff <证据目录>/diff.json --project <工程> --snapshot <快照目录> --actor agent:me
python jlc-review.py verify  --log <log.json> --project <工程> --out <证据目录> --actor agent:me
python jlc-review.py log     --log <log.json>                 # 只校验审批链，无需客户端
```

顺序约束：`check`（产出 `inspect.json`）与 `init` → `append inspect`（建审批链起点）互不依赖，可先 `check` 再 `init`（`run.sh` 的顺序），也可先 `init` 再 `check`；但 `plan` 必须同时读到已落盘的 inspect 状态与有效 `inspect.json` 才生成方案。若跳过 `init`/`inspect`，`plan` 会因日志不存在或末状态不对而拒绝（exit 1）。

**哪几步需客户端（无 `lceda-pro` 时）**：`init / inspect / plan / approve / log` 五步纯本地可跑（CI 覆盖 `init / inspect / plan / approve` 四步的真实执行；`log` 只有 `--help` 用例，不做端到端执行）；`check / apply / verify` 三步需要嘉立创客户端会话——无客户端时 `check` 返回 `status-blocked`（`precheckFailed=['doctor']`），**仍会落一份 `status-blocked` 的 `inspect.json`（不是有效检查结果）**，`plan` 会拒绝它。所以"八步闭环"在有客户端环境才完整；无客户端请先跑五步纯本地链路，或直接跑下方十三套回归。**另注**：`inspect` 子命令只是把 `inspect` 状态写入审批链（`state.py append`），**真正的产品检查是 `check`**，别单跑 `inspect` 就以为查过板子。

> 外部审批锚定：`approve` 的 `--approval-source` 支持 `external-ticket`，配合下方「外部审批锚定」做法把哈希锚到 issue/commit；`plan/log` 不需要客户端，可任意环境运行，`check` 无客户端时只能产出无效的 `status-blocked` 结果。

**关于 `human:` 的边界**：`approve` 只校验 `--actor` 带 `human:` 前缀（格式约束），CLI 没有身份认证——能执行命令的人都能写 `human:任意名`。本门禁防的是"漏批 / 跳批"，**不防**有权访问文件系统者伪造批准；抗抵赖需配合下方外部锚定。

### 路径 C：评审复现（原始命令）

```bash
git clone https://github.com/WeiZhuoFeng/jlc-review-agent.git && cd jlc-review-agent
lceda-pro open --path <你的工程>.eprj3
lceda-pro doctor        # 期望 ok:true / connected:true / versionMatch:true
# 具体检查命令见「审查 Skill → 运行」，按你的工程路径替换参数
python tests/schema_checks.py .review/decision-log.schema.json   # 34 项断言
python tests/state_checks.py                                     # 45 项状态/门禁/环境上下文/时间戳/根因回溯/环境变更提示用例
python tests/report_checks.py                                    # 100 项报告回归断言（含前后证据对照卡片 + 根因/环境变更展示 + 供应链演示区块）
python tests/apply_checks.py                                     # 23 项 apply 回归
python tests/silk_checks.py                                      # 46 项 DFM-SLK 回归（无需客户端）
python tests/cli_checks.py                                       # 114 项独立 CLI（路由/防后门/help/端到端/自检证据驱动）
python tests/plan_checks.py                                      # 61 项执行能力标注/报告分区/防伪造回归
python tests/interface_checks.py                                 # 50 项接口级规则/证据卡片/stale 标记回归
python tests/pcb_ops_checks.py                                   # 59 项三个 PCB op/落盘判据/防伪造回归
python tests/restore_checks.py                                   # 62 项失败回滚三方比对/前置失败保留批准/I-O 失败注入回归
python tests/evidence_gate_checks.py                              # 28 项证据引用门禁/无引用降级/不进审批流回归
python tests/supply_candidates_checks.py                          # 63 项供应链演示快照/候选提案/不可执行红线回归
python tests/validate_rules_checks.py                             # 21 项规则表/状态转换矩阵确定性校验（防规则漂移与合成数据越界）
python install/selftest.py --run-tests                            # 安装自检（含以上十三套 + Skill/指针/规则校验，输出 ok:true）
```

#### CI 覆盖范围（自动）与需本地客户端的环境（手动）

| 范围 | 脚本 | 是否需嘉立创客户端 | 运行方式 |
|---|---|---|---|
| 结构/状态机/apply/报告/丝印/CLI/方案标注/接口级规则/PCB op/失败恢复/证据门禁/供应链演示/规则校验 | 上面 13 套 `tests/*_checks.py` | ❌ 不需要（纯标准库 + 本地文件） | **CI 强制**：push/PR 到 `main` 时由 [`.github/workflows/ci.yml`](.github/workflows/ci.yml) 在 `ubuntu-latest` + `windows-latest` × Python 3.11/3.12 矩阵自动跑；Windows 另含 `.ps1` 语法检查；本地也可手动跑 |
| 真实 EDA 落盘（setNoConnect/importChanges/replacePart） | `tests/case1.md` ~ `case4.md` | ✅ 需要 `lceda-pro` + 官方 bridge | **手动**：客户端环境不具备，CI 不跑；实测数字见各 case 文档与 `tests/evidence/` |

丝印、DFM 几何与 `pcb_ops_checks.py` 共用已入库的 `examples/li-ion-555-breathing.eprj3` 作 fixture（其 PCB 的 sha256 已作为断言写进 `silk_checks.py`，与历史 `case5` 为同一份），CI checkout 后能真跑 46/59 项，不会静默跳过造成假绿。新增的第 9 套用 fake 会话验证「API 返回成功但磁盘没变」必须报错，并用变异测试确认断言不是恒真；真实客户端端到端证据归档在 `tests/evidence/pcb-ops-unlock-2026-12-14/`，CI 不跑客户端。

跨平台一致性：`.gitattributes` 设 `* -text`，禁止 Windows `core.autocrlf=true` 把仓库内的 LF 工程文件/fixture 转成 CRLF（否则字节级 sha256 漂移、误报「无解时文件未被改写」）；各可执行入口强制 UTF-8 输出，避免英文 Windows 的 cp1252 管道在打印 `ensure_ascii=False` 中文 JSON 时抛 `UnicodeEncodeError`。`state_checks.py` 已加 cp1252 回归用例锁住后者。

### 两个必读说明

- **无 bridge 时输出 `indeterminate` 是正确行为，不是失败**：确定性判定要求 `doctor` 三项均正常；没有客户端会话时 Skill 会如实报"不可判定"，不会假装通过。
- **`apply` 已接入真实 EDA**（2026-12-09）：`sch.setNoConnect` 与 `pcb.importChanges` 均已实装，全链实测 `verify` 拿到 `passed:true`；`sch.replacePart` 受限 MVP 已实测落盘（需提案提供 libraryUuid+name；R1→10K 实测 SCH 352,931→394,398 B）。`sch.fixNetLabel` 仍为占位，走到会抛未实现 → 回滚 → 记 `aborted`；`sch.addDecap` 只出建议，这是**已知限制而非 bug**。
- **成功判据是磁盘，不是返回值**：`importChanges` / `save()` 返回 `true` 都不代表已写盘，op 成功一律看 `pcb/*.epcb2` 的 sha/size 是否真的变了。
- **环境前置失败不消耗批准**：`apply` 在零写入且客户端缺失、`verify` 在客户端/bridge 未就绪时，返回 `3` 并如实落盘 `preflightFailed` / `approvalPreserved`，审批链仍停在 `apply`、不写 `aborted`；环境就绪后可直接重跑，不必重走 `plan/approve`。真实写入失败或拿到客户端结果却不可判定仍按原逻辑 `aborted` 终态
- **审批链的语义边界（不虚报）**：7 状态机固定为 `inspect→plan→await_confirm→apply→verify`，`apply` 既是批准落点也是执行阶段；`verify` 只校验链末为 `apply` 且客户端 DRC 给出判定。若人工批准后绕过 `apply` 直接 `verify` 且 DRC 恰好通过，链仍可走到 `verify` 收尾——**链本身不能证明中间真的执行过写入**。真实落盘证据以 `apply --summary` 产出的 `apply-summary.json`（记录各 op 的磁盘 sha/size 复核数字）与工程文件为准；不新增 `executed` 状态或强门禁，以免破坏 7 状态承诺与历史日志兼容性。

## 能力矩阵：哪些能改、哪些只能报、哪些直接拒

一眼看清边界——这是"人在回路"的前提：**能力边界必须机器可读、可核对**。

| 类别 | 操作 | 状态 | 说明 |
|---|---|---|---|
| ✅ 能改（实测落盘） | `sch.setNoConnect` | 已实现 | 给引脚打 No-Connect；实测 SCH 352,931→354,339 B、`NO_CONNECT` 0→1 |
| ✅ 能改（实测落盘） | `pcb.importChanges` | 已实现 | 原理图→PCB 同步；必须显式 `pcb_Document.save()`，以磁盘 sha/size 为准 |
| ✅ 能改（非 EDA 写入） | `deliverable.rename` | 已实现 | 交付物改名；限工程根目录内、不覆盖已有文件 |
| ✅ 能改（实测落盘） | `sch.replacePart` | **已实测**（2026-12-10） | 用 `sch_SourcePrimitiveComponent.replace` 换器件；**`libraryUuid` + `name` 必须由提案人工提供**，agent/LLM 不得自选料号；内部容差判定拒绝时返回 `REPLACE_REJECTED` 且工程零改动 |
| ⚠️ 只能报（建议+定位） | `sch.addDecap` | **只出建议 + 安全手动清单** | `scripts/decap.py` 分析网表，报出缺去耦的电源引脚并给放置建议；方案/报告附 4 步手动清单与 Unique ID 关联风险；**不调用 `add`**（会改 Unique ID、破坏与 PCB 关联） |
| ✅ 能报（确定性判定，只读） | `DFM-SLK` 丝印压焊盘 | **已实现并实测**（2026-12-10） | `scripts/pcb_silk.py` 解析 `.epcb2` 封装局部几何，判定丝印是否压焊盘；`deterministic-script`，按 `rules/dfm.json` 的 `silkscreenToPad` 阈值；**纯只读，不改工程**；圆弧段不猜测、跳过并记账，宁可漏报不误报 |
| ⚠️ 只能报（几何线索，只读） | `DFM-TRK/CLR/EDG/DRL` 线宽/间距/孔径/板边距 | **已实现测量**（2026-12-11） | `scripts/pcb_dfm.py` 只读解析 `.epcb2`，给出实测最小值、阈值与命中数；`local-readonly-advisory`，**最终 pass/fail 仍只认客户端 DRC**；缺板框/缺阈值报 `indeterminate`，不默认通过 |
| ✅ 能报（接口级确定性，只读） | `IFACE-*` 10 条接口级规则 | **已实现**（2026-12-14） | `scripts/interface_check.py` 基于网表拓扑/参数检查 I2C 上拉、复位上拉/接死电平、BOOT 悬空、晶振负载电容、UART 交叉、USB-C CC、SWD 成对、CAN 终端、ESD；命中项必须带齐六要素证据字段，**缺证据降级 indeterminate、不进审批流**；不写工程、不覆盖客户端 DRC |
| ✅ 能改（已解锁，端到端实测落盘） | `pcb.silkAvoid` / `pcb.edgeFit` / `pcb.keepout` | **已实现**（2026-12-14） | 三条不同路径：`silkAvoid` 用 `scripts/silk_avoid.py` 本地确定性平移封装内丝印并以 `pcb_silk.detect()` 复检；`edgeFit` 用 `pcb_PrimitivePolyline.modify` 改板框（层 11）；`keepout` 用 `pcb_PrimitiveRegion.create/modify`。后两者参数驱动、显式 `save()`、以 sha/size 判落盘；证据见 `tests/evidence/pcb-ops-unlock-2026-12-14/REPORT.md` |
| ⚠️ 只能报（占位） | `sch.fixNetLabel` | 未实现 | 走到会拒绝执行并回滚、记 `aborted`，**不假装成功** |
| ⛔ 直接拒 | 白名单外的一切操作 | 拒绝 | `plan.py` 的 `OPS` 与 `apply.py` 的 `ALLOWED_OPS` 双重白名单；无 `--force` / `--yes` / `--skip-approve` 后门 |

### 规则覆盖对照：查了什么、没查什么（对标官方 Skill）

为避免"看起来什么都能查"的误解，明确当前确定性规则的覆盖面：官方 `easyeda-schematic-review-skill` 号称约 55 条内置规则（R001–R060），本作品**只移植了其中 10 条高价值接口级规则**（`rules/interface.json` + `scripts/interface_check.py`），不声称覆盖全部 55 条。本作品的定位仍是**通用 DFM + 人在回路的安全改版闭环**；未移植的接口级/器件参数/BOM 一致性规则由 LLM 语义层按 prompts 灵活判断，不冒充确定性判定。接口级规则的命中项以**只读证据卡片**呈现（六要素齐全才进报告），不进 `diff.changes`、不参与写入。

| 维度 | 本作品实际覆盖 | 判定强度 | 未覆盖 / 与本作品无关 |
|---|---|---|---|
| DRC（设计规则） | 以客户端 `pcb_Drc.check(true,false,false)` 布尔值为唯一判定 | 确定性（客户端） | 本地 `drc.js` 仅 AABB 近似、advisory，不作判定 |
| DFM 几何 | `DFM-SLK` 丝印压焊盘（`rules/dfm.json` 阈值，封装局部坐标）；`DFM-TRK/CLR/EDG/DRL` 线宽/间距/孔径/板边距 | 丝印=确定性脚本（`deterministic-script`）；其余=本地只读线索（`local-readonly-advisory`） | 丝印圆弧段跳过计数；线宽/间距/孔径/板边距只给实测值与阈值比对，最终判定仍以客户端 DRC 为准 |
| 角度 | DFM-ANG（< 阈值锐角） | 风格建议，不构成不通过 | 60°/75° 合法 |
| 接口级拓扑/参数 | `rules/interface.json` 10 条（I2C 上拉、复位、BOOT、晶振负载、UART 交叉、USB-C CC、SWD 对、CAN 终端、ESD） | 8 条确定性脚本 + 2 条 advisory；命中必须带六要素证据 | 不覆盖官方 55 条全集；缺 `pinRoles`/阻值/容值 → `indeterminate`，不猜测 |
| 网表一致性 | 原理图↔PCB 网表比对，驱动 `pcb.importChanges` | 确定性（比对 + 落盘 sha） | — |
| 去耦电容 | `decap.py` 基于网表报缺去耦的电源引脚 | 建议（suggest-only），不写工程 | 附 4 步安全手动清单与 Unique ID 关联风险；不自动放置 |
| 交付物 | 扩展名/容器格式一致性检查 | 确定性脚本 | — |
| 叠层与阻抗 | `rules/stackup.json` 声明目标与所需证据 | **待人工确认**（数据不足时如实报 indeterminate） | 不自动填叠层/算阻抗 |
| 供应链 | `rules/supply-chain.json` | **权威快照为空 → indeterminate（不推荐料号）**；另有独立 `demoSnapshot` 演示集 | 真实料号仍不推荐；演示候选为 DEMO- 占位、不可执行、不进判定，仅展示候选提案格式 |
| 接口级电气规则（I2C/复位/BOOT/晶振/USB-C CC…） | `rules/interface.json` + `scripts/interface_check.py` 已实装 10 条确定性规则（需 `--netlist`） | 确定性（网表拓扑/参数），证据卡片六要素齐全才进报告 | **不承诺覆盖官方 Skill 的 55 条**；需要时可把官方 `easyeda-schematic-review-skill` 作为前置检查层与本作品串联（本作品专注"发现问题后的安全改版闭环"） |

> 这张表是"查了什么/没查什么"的诚实清单：本作品的差异化在**可写入 + 审批门禁 + 回滚**，不在规则条数；确定性覆盖面刻意做窄、做实， wider 的语义问题如实标为待确认。

### 生态定位：官方只读审查 → 本 Agent 可执行下游（2026-12 核实）

> 结论先行：**不与官方审查 Skill 在"规则条数"上竞争**。本作品定位为官方只读审查的**可执行下游**——官方负责"查得全、报得准"，本作品负责"发现问题后能安全地改并复验"。两者串联，而非互相替代。

2026-12-14 对照一手来源核实（非二手传闻）：

| 生态项目 | 定位（一手来源核实） | 与本作品关系 |
|---|---|---|
| 官方 `easyeda-schematic-review-skill`（github.com/easyeda） | 只读原理图审查：55 条确定性规则 + 证据驱动的 AI review + HTML 报告+标注截图；**明令不写工程**；每条 finding 必须引用 uid/pin/net/property/drc/bom，无引用被拒 | **上游**：建议先跑它做全面只读审查；其"证据强制"原则已被本作品 `evidence_gate.py` 采纳（见下） |
| `easyeda-agent`（CLI/Skill/MCP + EdaDesk Desktop） | 全栈 AI 自动化：建库、原理图、PCB 布局布线、检查；**审查不是其核心叙事** | 方向不同：它做"自动化生成"，本作品做"人在回路的安全改版闭环" |
| `copper-pilot`（CLI/MCP） | `ask`（只读）/`plan`（只提议不应用）/`run`（才写）+ Manual/Auto/YOLO 审批门禁 | **同构佐证**：其审批模型与本作品 `inspect→plan→apply` 高度一致，说明"可写入 + 审批门禁"是被生态验证的方向 |
| `DRCY`（ACM 10.1145/3786335.3813218）、`Werkon`（ACM 10.1145/3829333.3847927） | 学术/大厂产物：多智能体逐引脚读数据手册做语义审查、evidence-guided backtracking；重资产、需外部数据管线 | **不照搬**：本作品零 LLM 依赖、离线可复现；只借鉴"证据可验证""根因可回溯"理念（对应 `evidence_gate.py` 与 `triggeredBy`） |

<a id="boundary-decisions"></a>
**据此作出三条边界决定**（避免为了对标而过度承诺）：
1. **不引入 LLM 语义层**：本作品的核心取舍是离线、确定性、零 token 成本、可复现。语义判断交给官方 Skill 或人工，本作品不重复建设。
2. **不做数据手册规格核对**：那是 DRCY 式外部数据管线的重活（评审自身也建议后置）；本作品的"审查深度"止于确定性拓扑/参数与证据引用门禁。
3. **采纳两条可落地内核**：① 官方"无引用 finding 被拒"→ 本作品 `scripts/evidence_gate.py` 把无机器可验证引用的 finding 降级为 `info`/`open_question` 且不进审批流；② Werkon 根因回溯 → decision-log 的 `triggeredBy` 字段让 verify 失败可指向触发它的 apply 审批（一步回溯，不建完整依赖图）。

> 演示视频不在本仓库交付、也不在 GitHub README 展示，由作者自行处理赛事视频材料。

### 能力路线图（哪些会从 ⚠️ 变 ✅）

| 操作 | 目标状态 | 前置条件 | 排期（明确边界） |
|---|---|---|---|
| `sch.replacePart` | ✅ 已能改（受限，已实测） | 提案提供 `libraryUuid`+`name` | 已交付（见 `tests/case4.md`） |
| `DFM-SLK` 丝印压焊盘检测 + `pcb.silkAvoid` 自动避让 | ✅ 已能报且能改（已实测落盘） | 判定已落地；自动避让用本地确定性平移 + `pcb_silk.detect()` 复检（违规 1→0），不经过画布 API | 已交付（`scripts/pcb_silk.py` / `scripts/silk_avoid.py`；证据见 `tests/evidence/beta-write-api-retest-2026-12-14/` 与 `pcb-ops-unlock-2026-12-14/`） |
| `IFACE-*` 接口级 10 条规则 | ✅ 已能报（只读证据卡片） | 需 `--netlist` 提供网表（可选字段见 `rules/interface.json`） | 已交付（`scripts/interface_check.py`，见 `tests/interface_checks.py`）；不覆盖官方 55 条全集 |
| `sch.addDecap` | ⚠️ 建议 →（本届内不承诺半自动） | `add` 会改 Unique ID、破坏与 PCB 关联，缺可靠修复方案 | **本届赛事范围内维持"只出建议"**；半自动改版列为赛后 TODO |
| `sch.fixNetLabel` | ⚠️ 占位 | 跨页网络引用一致性需权威 API，社区无可靠先例 | **明确不在本届赛事范围内** |
| `pcb.silkAvoid` / `pcb.edgeFit` / `pcb.keepout` | ✅ 已解锁（2026-12-14） | 复测确认 4.1.128 上 `pcb_PrimitivePolyline`（板框层 11）与 `pcb_PrimitiveRegion` 的 beta 写 API 可用，配合 `pcb_Document.save()` 真落盘；封装内丝印不暴露为画布图元，改走本地确定性文本修复 | 已交付（`scripts/silk_avoid.py` + `apply.py` 两个 handler；`execution` 升为 auto）；**边界**：`edgeFit`/`keepout` 为参数驱动、非自动算法；`silkAvoid` 执行期间不应有客户端打开同一工程 |
| 供应链候选料号推荐（真实料号） | — | **先采集 `rules/supply-chain.json` 权威快照** | 权威 `snapshot.parts` 为空前不做真实推荐，本届内不承诺；另有 DEMO- 占位演示集只展示提案格式、不可执行、不进判定 |

> **排期口径（2026-12-14 二次更新）**：本届赛事承诺上表已交付的 ✅（含 12-14 解锁的三个 PCB op）与"能报"类确定性检查；剩余 ⚠️ 项（`sch.addDecap` 只出建议、`sch.fixNetLabel` 占位）本届内不变。方案与报告会在审批前用 `execution` 字段明确标注哪些可自动、哪些需手动，避免"走到最后一步才被拒"。
>
> 原则：**每一步都先"能报"再"能改"，且始终保留人工审批**；未实测的能力一律标 ⚠️，不提前写成 ✅。12-14 先复测推翻「beta 写 API 崩溃」的旧结论，再在用户授权后实装并端到端验证三个 op，最后才把 `execution` 从 manual-only 升为 auto —— 三个环节各自有独立证据。

按审查维度的能力边界：

| 维度 | 能改 | 只能报 | 缺数据时的行为 |
|---|---|---|---|
| DRC | 经 `importChanges` 消除网表类错误 | 间距、丝印等类别名 | `determinate`，只认客户端布尔判定 |
| DFM | — | 间距 / 线宽 / 板边 / 钻孔 / **丝印压焊盘（DFM-SLK，已实装确定性判定）** | 按 `rules/dfm.json` 阈值判定；缺几何或无适用封装则 `indeterminate` |
| PCB 局部几何 | 三个解锁 op：丝印避让 / 板框折线 / 禁布区域 | — | 批准后按白名单写入，一律以磁盘 sha/size 变化判落盘；`silkAvoid` 另需 `pcb_silk.detect()` 复检违规数下降 |
| 供应链 | — | 可贴片性 | `indeterminate` + 附采集指引，不猜 C 号 |
| 叠层 / 阻抗 | — | 与目标值对照 | `indeterminate`，需工程先声明叠层 |
| 需求一致性 | — | 由宿主/人工做语义判断 | **不自动判定**：按[边界决定](#boundary-decisions)不引入 LLM 层，避免离线可复现性被 token 成本与外部依赖破坏 |

## 5 分钟快速体验（不用自己的板）

用仓库自带示例工程跑一遍只读检查 + 看 HTML 报告：

```bash
# 1. 复制到临时目录，保护仓库里的原示例不动
cp -r examples/li-ion-555-breathing.eprj3 <临时目录>/quickstart.eprj3

# 2. 打开工程（务必传绝对路径）+ 自检
lceda-pro open --path <临时目录>/quickstart.eprj3
lceda-pro doctor            # 三项全绿才有确定结论

# 3. 只读检查（inspect），一个字节都不会改工程
python scripts/check_project.py \
  --project <临时目录>/quickstart.eprj3 --out tests/evidence/quickstart \
  --client lceda-pro --bridge <easyeda-eprj3>/scripts/eda.js \
  --node "<NODE_EXE>" --design examples/design.json

# 4. 生成 HTML 报告，浏览器打开 tests/evidence/quickstart/report.html
python scripts/report.py --inspect tests/evidence/quickstart/inspect.json \
  --rules-dir rules --out tests/evidence/quickstart/report.html
```

想看"人工批准 → 真实改版 → 复验归零"的完整链，按 [case3](tests/case3.md) 一步步跑。

**单独跑丝印压焊盘检测（DFM-SLK，不用客户端、不联网、不改工程）**：

```bash
python scripts/pcb_silk.py --project <你的工程>.eprj3 --json
# 阈值默认取 rules/dfm.json 的 silkscreenToPad=4 mil；可 --threshold 6 覆盖
# 结果 status: pass / fail / indeterminate；violations 列出封装、丝印、焊盘与距离
```

`check_project.py` 默认会把它采集为 `inspect.json` 的 `dfmSilk` 字段（附证据 sha256），
加 `--no-silk` 可跳过。判定基于封装局部坐标（刚体变换不变），按 FOOTPRINT 块隔离；
圆弧段因公开文档未定义参数而跳过并记账——宁可漏报，不误报。

**单独跑 DFM 几何测量（线宽/间距/孔径/板边距，纯只读线索）**：

```bash
python scripts/pcb_dfm.py --project <你的工程>.eprj3 --json
# 阈值默认取 rules/dfm.json；可 --override clearance=8 覆盖
# 结果 status: advisory / indeterminate；metrics 给实测最小值与命中数
# 注意：最终 pass/fail 仍只认客户端 DRC，本脚本不越权判定
```

`check_project.py` 默认也会把它采集为 `inspect.json` 的 `dfmGeometry` 字段（附证据 sha256），
加 `--no-dfm` 可跳过。缺板框几何或阈值单位不是 mil 时输出 `indeterminate`，不默认通过。

**单独跑接口级规则（10 条，纯网表拓扑/参数，不用客户端）**：

```bash
python scripts/interface_check.py --netlist <你的网表>.json --json
# 网表可选字段：parts[].pinRoles / value / type / params（见 rules/interface.json）
# 输出 evidenceCards（六要素齐全才生成）与 indeterminate（无证据降级项）
```

`check_project.py` 提供 `--netlist` 时会自动跑并落 `interfaceChecks` 证据（附 sha256），
`--no-interface` 可跳过。命中项经 `plan.py` 复校后变成 diff 里的**只读 `evidenceCards`**
——不进 `changes`、不影响 `diffHash`、不参与写入；规则 id 不在引擎白名单或证据字段不全的卡片会被丢弃。

**审批失效标记（stale）**：`state.py` 在写入 `apply`（批准）条目时记录可选的 `contextHash`
（当时的工程关键文件 + `rules/*.json` 摘要，纳入 `entryHash`）。之后若 BOM、网表或规则表变了：

```bash
python scripts/state.py check --log <log.json>     # 输出 currentContextHash / staleCount / staleApprovals / envChangeCount / envChanges
python scripts/state.py context --log <log.json>   # 单看每条批准的 verifiable / stale
python scripts/state.py env --log <log.json>       # 单看批准环境（hostname/tty）变更提示
```

`stale` 只是**建议重新确认**，不改变链合法性、不强制撤销批准；工程目录不可定位时标 `verifiable:false`，不误报失效。

**批准环境变更提示（envChanges）**：`check` 还会比较相邻 `apply` 条目的 `hostname`/`tty`，来自不同机器/终端时提示"环境变更"，让已有 environment 字段从"存着"变成"可用信号"。**只提示、不判失败、不是身份认证**——换机器或终端可能是预期行为，判断权留给工程师；历史日志无 environment 字段的条目跳过，不误报。

## FAQ

**Q：为什么输出 `indeterminate`，是不是 AI 啥也没干？**
A：恰恰相反。缺判定所需的通道或数据时（如客户端未连接、供应链快照为空、工程未声明叠层），如实报"不可判定"是**正确行为**，不是失败。HTML 报告的"待人工确认"区块会列出缺什么、怎么补数据。

**Q：为什么某个 op 报"未实现"？**
A：见上方能力矩阵。剩余非写入项只有 2 个（`sch.addDecap` 只出建议、`sch.fixNetLabel` 占位）。从 2026-12-11 起，**方案（diff.json）给每条变更打执行能力标记**，HTML 报告在审批前就把方案分区为「可自动修复」与「仅建议/需手动操作」——你不用走到 `apply` 才失望。即便误批准了占位项，`apply` 也会拒绝并回滚、记 `aborted`，绝不假装成功。这是诚信红线，不是 bug。

**Q：哪些能自动改、哪些只能手动？我怎么提前知道？**
A：看 diff.json 每条变更的 `execution` 字段（`auto` / `advisory` / `manual-only`）与 `autoExecutable` 布尔值；HTML 报告「三、改版方案」按这三态分区着色。只有 `auto`（当前 7 个 op）会写工程，其余一律只出建议或提示手动。

**Q：为什么 `doctor` 三项不全绿就没有结论？**
A：本作品的 DRC 判定**只认客户端** `pcb_Drc.check(true,false,false)` 的布尔值；本地 `drc.js` 是 AABB 近似，只作线索、`advisory`，不参与判定。客户端连不上时无法给出确定结论。

**Q：为什么 `apply` 返回成功还要看 sha / size？**
A：官方 API 明确：`importChanges` 只改编辑器内存，`save()` 返回 `true` 也只表示"保存链路未报错"。**唯一成功判据是磁盘文件 sha256 / size 真的变了**。返回 true 但磁盘没变，就是本作品重点防的"假成功"。

**Q：每个新窗口都要重新加载 SKILL.md 吗？**
A：WorkBuddy 侧不用了——跑一次 `install/install-skill.ps1`（或 `.sh`），它会把审查 Skill 装到用户级 `~/.workbuddy/skills/reviews/`，并写 `_repo-pointer.json` 指向仓库根（`rules/`、`schema`、`tests/` 仍从仓库读，不复制）。DSH 是否自动扫描技能目录未确认：若新窗口没自动加载，粘贴 `install/START_PROMPT.txt` 的内容即可。手动方式仍然有效：把 `skills/review/SKILL.md` 喂给宿主并说"按这个执行"。

**Q：Docker / WSL 能封装掉环境配置吗？**
A：不能。`lceda-pro` 是连接**本机 GUI 客户端**的 CLI，`doctor` 要求 `connected:true`，容器里没有那个客户端进程。真正痛点是 Windows 下 `node.exe` 绝对路径，用 `--node` 参数直接指定即可。

**Q：一定要用示例工程吗？我没有自己的板。**
A：不用。示例工程只是给你试手和评审复现用的；检查你自己的板只需把路径换成你的 `.eprj3`。

**Q：哈希链能"防篡改"吗？批准人写 `human:xxx` 就代表真人批准了吗？**
A：要说清边界，避免夸大：`entryHash`/`prevHash` 是无密钥 SHA-256，能发现**朴素改写**（改了内容没重算哈希）和删条目、重排；但**不防**拿到文件写权限后"改内容 + 从该条起重算整条链"的有意重写，`state.py check` 仍会通过。同理，`approvedBy: human:xxx` 只是格式校验，CLI 没有身份认证，能执行命令的人都能写任意人名——本门禁防的是"漏批 / 跳批 / agent 写 agent:self"，**不防伪造批准**。需要抗抵赖时，请配合外部证据。从 2026-12-11 起 `apply` 条目额外记录 `environment`（tty/hostname/pid/python/tsSkewSec——与上条时间戳的真实偏移秒数）且纳入哈希链，并拒绝墙钟回拨——这仍不是身份认证（各字段都可由执行者自行构造），只是提高伪造心理成本与事后追溯颗粒度。

要校验证据文件本身没被换过，用 `python scripts/state.py check --log <log> --verify-evidence`，它会重算每条 evidence 的 sha256。

#### 外部审批锚定：可复制的具体做法

把"批准"绑到仓库外的可信载体，之后任何"改内容+重算链"都无法同时改掉锚点。注意两个不同维度：**批准来源**（approve 的 `approval-source`）与**锚定载体**（commit / 审批单），下面按时间顺序给出。这段是模板，**必须先按注释把第 0 步的 `LOG` 和 `DH` 换成你自己工程的值**再执行——直接复制仓库样例路径会因链状态不符被拒：

```bash
# 0) 路径变量（改成你的实际路径与 plan 输出的 diffHash）
#    注意：LOG 必须是「停在 await_confirm、尚未批准」的日志；不要填仓库里
#    tests/evidence/case3/decision-log.json——那是已走完 verify 的终态样例，
#    拿它执行 step 1 会因「链上当前状态 verify 与 --from await_confirm 不符」被拒。
WORK="/path/to/your/project"   # ← 改成你的工程目录（本模板不再依赖外部定义的 $WORK）
LOG="$WORK/log.json"
DH='sha256:把plan输出的diffHash填这里'

# 1) 批准【之前】：把 $DH 原文贴到内部 issue / 审批单评论里，记下审批单链接，
#    再用 external-ticket 来源落盘批准（此时链末状态从 await_confirm → apply）：
python jlc-review.py approve --log "$LOG" --diff-hash "$DH" \
  --actor human:你的id --approval-source external-ticket \
  --target-kind project --target-ref 工程名

# 2) 批准【之后】：取出 apply 条目的 entryHash（此刻才存在）
EH=$(python -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print([e for e in d['entries'] if e['state']=='apply'][-1]['entryHash'])" "$LOG")

# 3) 锚到签名 commit message（推荐：GitHub 上带署名、有时间戳）
git commit --allow-empty -S -m "approve(diff): $EH"   # -S 需配好 GPG 签名密钥

# 4) 事后核对：链里的 entryHash 必须与锚点 $EH 一致
python scripts/state.py check --log "$LOG"
python -c "import json,sys; d=json.load(open(sys.argv[1],encoding='utf-8')); print([e for e in d['entries'] if e['state']=='apply'][-1]['entryHash'])" "$LOG"
```

要点：`approve` 必须在取 `entryHash` **之前**（approve 落盘才有 apply 条目）；文件路径用位置参数 `"$LOG"` 传入（不要写成 `python -c "..." <file>`，那个 `<` 是 shell 重定向、脚本的 `sys.argv[1]` 会取不到）；`encoding='utf-8'` 必须有，否则 Windows 默认 GBK 遇到中文 note 会抛 `UnicodeDecodeError`。

> 若不用 GPG，`git commit --allow-empty -m "approve(diff): $EH"` 也能留下平台侧时间戳；但无签名的 commit 作者可伪造，强度低于 `-S`。锚定是把"链内哈希"绑到"链外信用"，不是给哈希链加密钥。

## 验收与交付指引（需本人环境配合的一项）

> 演示视频不在本仓库交付、也不在 GitHub README 中展示，由作者自行处理赛事视频材料。

### DSH 自动加载行为实测（2026-12-15 已实测：生效）

本作品不依赖宿主自动加载——独立 CLI（`python jlc-review.py`）在任何宿主下都能跑。DSH 对话式用法已于 **2026-12-15 由本人在全新窗口实测**，结论：**自动加载生效**。

**实测过程与结论**：
1. 跑 `install/install-skill.ps1`（或 `.sh`），再跑 `python install/selftest.py --run-tests`，JSON `ok:true`、`dshAutoLoadVerified` 当时为 `false`（自检此刻尚无证据，如实输出）。
2. 开一个**全新对话窗口**（不是当前窗口），不 `@` 任何文件、不粘贴 `START_PROMPT.txt`，直接输入："用审查 Skill 检查示例工程 examples/li-ion-555-breathing.eprj3"。
3. 观察：新窗口无需粘贴即识别审查 Skill（"已加载 rules，用时 3 分 18 秒"），按 `inspect→plan` 产出检查结论与改版方案，**停在 `await_confirm`**，明确写明"没有写入工程，也没有代行批准"；审批链 3 条、哈希校验 `ok:true`，产物生成于副本工程、示例原样未改 → **自动加载生效**。
4. 结论已回填本 README、`install/autoload-evidence.json`（证据源）与工作区 DEVLOG。**宿主 DSH/WorkBuddy 版本号在截图中未显示，记为"未记录"，不臆造具体版本**。

**复测方法**（换机器/换环境需重新实测，证据绑定 `machine`（hostname）不跨环境迁移）：按上面 1–3 在新窗口再跑一次；把结论写入 `install/autoload-evidence.json`（`verified:true` + `machine`（当前 hostname）+ 日期 + observed），`selftest.py` 才会回显 `dshAutoLoadVerified:true`；无证据、字段不全或机器不匹配一律 `false`（`reason=machine-mismatch`）。完整步骤见工作区 `DSH交接/10-…`、`11-…`。

> 无论实测结果如何，独立 CLI 都是不依赖该机制的兜底入口。

## 官方工具链参考（构造/导出工程用）

> 以下是嘉立创官方 `easyeda-eprj3` skill 的命令，用于**构造和导出**工程，不是本审查 Agent 的入口。本作品的运行入口见下方 [审查 Skill → 运行](#运行)。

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

> 上述 `scripts/build.js`、`scripts/eda.js` 来自官方 `easyeda-eprj3` skill，本仓库通过 BRIDGE 参数引用它们，不复制其实现。

## 测试案例与预期结果

赛事要求 ≥3 个可运行测试案例。三个案例均已实现并在真实工程上跑通，输入为仓库内 `examples/li-ion-555-breathing.eprj3`（反面教材），预期结果与实际输出见各案例文档：

| # | 案例 | 验证点 | 预期结果 | 文档 |
|---|---|---|---|---|
| 1 | 检查能力与防误报 | U1.6 无 NC 标记；TLC555 不误报；扩展名已修正 | 客户端 `passed:false` / 1 类 Netlist Error；`findings:[]`；只读不改工程 | [case1.md](tests/case1.md) |
| 2 | DRC 判定口径 | 只认客户端，本地 33 处仅 advisory | 客户端 1 类 Netlist Error / 0 间距违规；本地 33 处不参与判定 | [case2.md](tests/case2.md) |
| 3 | 审批门禁 + 真实改工程 | 没批准不许动工程；批准后白名单写入并复验 | 未批准零改动、无后门、`diffHash` 校验；批准后 `apply` 真实落盘（PCB 243,892→253,483），`verify` 得 `passed:true` 且重开不回退 | [case3.md](tests/case3.md) |

> 无 bridge 时输出 `indeterminate` 是**正确行为**，不算案例失败——确定性判定要求 `lceda-pro doctor` 三项均正常。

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
- **核心闭环已打通**：`sch.setNoConnect` + `pcb.importChanges` 已接入真实 EDA 会话，实测让 DRC 归零；关键是 `importChanges` 只改内存、必须显式 `save()` 且以磁盘 sha 为准；详见 [审查 Skill → 已知限制](#已知限制)。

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
├── jlc-review.py      # 独立 CLI 入口（check/plan/approve/apply/verify/log，不依赖宿主加载）
├── .gitignore
├── .github/workflows/ # CI：push/PR 自动跑 13 套纯本地回归（Windows/Linux × Py3.11/3.12）
├── LICENSE            # MIT 许可证
├── pyproject.toml     # 项目元数据与 Python>=3.10 声明（纯标准库、无第三方依赖）
├── skills/            # 对官方 Skill 的封装与调用约定
├── rules/             # 审查规则（DFM 几何/丝印/接口级/叠层/供应链）
├── scripts/           # 可执行脚本（构造、检查、导出）
├── tests/             # 可运行测试案例 + 13 套回归脚本
├── examples/          # 示例工程与最小复现（含丝印测试 fixture）
├── install/           # 一键安装 + Skill 自动加载脚本（探测路径，不写死绝对路径）
└── .review/           # 审查结果、diff 与审批记录（运行期产物）
```

> `.review/` 用于落地「审批状态机」：每条改版建议都有 `proposed → approved/rejected → applied → verified` 的落盘记录。

## 状态与路线图

- [x] 环境自检（`lceda-pro doctor` 通过，4.1.126）
- [x] 官方 CLI 工具链跑通（本地 `.eprj3` 构造 → 客户端布线 → Gerber/BOM/坐标导出）
- [x] 工程数据路线拍板（本地 `.eprj3`）
- [x] 仓库脚手架与记录归档
- [x] 只读检查器（规则引擎部分，含 DFM/交付物检查）
- [x] 改版 diff 生成与审批状态机（7 状态 + 哈希链 + 环境前置失败保留批准，十三套自检 34/45/100/23/46/114/61/50/59/62/28/63/21 项全通过，CI 自动跑）
- [x] 写入白名单与快照 + 失败三方比对恢复（byte-exact 回滚、保留用户手动修改）
- [x] ≥3 个可运行测试案例（真实工程实跑）
- [x] **边界决定：不引入 LLM 语义层**（需求一致性由宿主/人工判断，见「生态定位与边界」；保住离线、确定性、零 token 成本）
- [x] 写入白名单接真实 EDA + 网表同步（Import Changes），打通复验闭环（2026-12-09，`passed:true`）
- [x] 证据可视化：HTML 审查报告 + 待人工确认区块 + 审批链时间线 + 实测数字 + 前后截图对照（2026-12-10）+ 前后证据对照卡片（结构化对照、非截图，2026-12-14）
- [x] 一键安装脚本（路径自动探测）+ Skill 自动加载脚本（2026-12-10）
- [x] `apply.py` 加 `--summary`：新跑次成功后可直接落盘 apply-summary.json（`sourceType=apply-runtime`）；**仓库内 case3 样例仍是早期 DEVLOG 转录**（`transcribed-from-devlog`），未用新参数重跑，故保留历史来源标注
- [x] 复测 beta 写 API 并解锁三个 PCB op（2026-12-14，用户授权；`silkAvoid` 本地确定性 + `edgeFit`/`keepout` 客户端参数驱动，端到端落盘证据齐备）
- [ ] 供应链数据采集（当前快照为空）

## 记录约定

- `DEVLOG.md`：里程碑、决策、踩坑与纠错——**只追加，不改写历史**，保证评审可追溯。
- `.workbuddy/memory/<date>.md`：日常流水，不进入本仓库。

## 联系与致谢

感谢嘉立创 EDA 团队开放 CLI、Source API 与官方 Skill。问题反馈请开 Issue。

---

## 审查 Skill

本节描述已落地的审查 Skill。**契约、门禁、真实 EDA 写入（setNoConnect / importChanges 实测通过，replacePart 受限 MVP 已实测落盘）与复验闭环均已实现**；`sch.addDecap` 只出建议、`sch.fixNetLabel` 仍为占位（见「已知限制」）。

### 目录

```
skills/review/
├── SKILL.md                  # 平台无关契约：7 状态机、门禁、禁用清单、判定口径
└── reference/api-names.md    # 真实 API 拼写与参数（唯一事实来源）
rules/
├── dfm.json                  # DFM 阈值与判定方式（不含任何具体板的数字）
├── stackup.json              # 叠层/阻抗目标，半确定
└── supply-chain.json         # 供应链判定依据（权威快照为空 → indeterminate；另有 DEMO- 占位演示集）
scripts/
├── state.py                  # 审批链状态机 + 哈希链
├── check_project.py          # inspect：只读检查
├── plan.py                   # plan：方案 + diffHash
├── apply.py                  # apply：白名单 + 快照 + 失败三方比对恢复（保留用户修改）
├── verify.py                 # verify：客户端 DRC 复验（判定字段先算再落盘）
├── eda_cli.py                # lceda-pro CLI 通道：DRC 采集与 doctor 口径
├── pcb_silk.py               # DFM-SLK：只读解析 .epcb2，丝印压焊盘确定性判定（可独立运行）
├── pcb_dfm.py                # DFM 几何测量：线宽/间距/孔径/板边距（只读线索，判定仍归 DRC）
├── silk_avoid.py             # pcb.silkAvoid：本地确定性平移封装内丝印 + detect 复检（最小 diff）
├── interface_check.py        # 接口级确定性规则引擎：10 条网表拓扑/参数检查 + 证据卡片
├── evidence_gate.py          # 证据引用门禁：无机器可验证引用的 finding 降级、不进审批流
├── supply_candidates.py      # 供应链最小演示数据集候选提案（DEMO- 占位/不可执行/不进判定）
├── decap.py                  # 去耦建议（suggest-only）+ 安全手动清单
├── report.py                 # 证据 JSON → 单页 HTML 报告（只读，含待确认+审批时间线+接口证据卡片+前后证据对照卡片+供应链演示区块）
├── validate_rules.py         # 规则表与状态转换矩阵确定性校验 CLI（只读，输出单个 JSON）
└── _drc_probe.js             # 客户端 DRC 探测（供 eda.js run 执行）
tests/
├── case1.md ~ case4.md       # 四个可运行案例（case4 为 replacePart 实测）
├── schema_checks.py          # 审批链 schema 结构断言（34 项）
├── state_checks.py           # 状态机/门禁/环境上下文/时间戳/根因回溯/环境变更提示 45 个正反用例
├── report_checks.py          # 报告诚信/健壮性/严重级别分组回归（100 项，含丝印/DFM 渲染 + 前后证据对照卡片 + 根因/环境变更展示 + 供应链演示区块；执行能力分区断言在 plan_checks）
├── apply_checks.py           # apply 白名单/replacePart 回归（23 项）
├── silk_checks.py            # DFM-SLK + DFM 几何测量回归（46 项，纯本地无客户端）
├── cli_checks.py             # 独立 CLI + 安装自检回归（114 项）
├── plan_checks.py            # 执行能力标注/报告分区/防伪造（61 项，含报告分区三态与防 diff 伪造断言）
├── interface_checks.py       # 接口级规则/证据卡片/stale 标记（50 项）
├── pcb_ops_checks.py         # 三个 PCB 解锁 op + 落盘判据 + 防伪造（59 项）
├── restore_checks.py         # 失败三方比对恢复 + 前置失败保留批准 + I/O 失败注入（62 项）
├── evidence_gate_checks.py   # 证据引用门禁/无引用降级/不进审批流（28 项）
├── supply_candidates_checks.py # 供应链演示快照/候选提案/不可执行红线（63 项）
├── validate_rules_checks.py  # 规则表/状态转换矩阵校验正反用例（21 项）
└── evidence/                 # 运行证据（含成功链与各轮失败归档，JSON 文本）
```

### 工作流

`inspect`（只读）→ `plan`（方案 + 证据）→ `await_confirm`（**等人批准**）→ `apply`（快照 + 白名单写入）→ `verify`（客户端 DRC 复验）。
`verify` 不通过回 `inspect`；`rejected` 回 `plan` 重出方案；`aborted` 为终态。

### 运行

```bash
# 1. 让编辑器可达
lceda-pro open --path <PROJECT>
lceda-pro doctor          # 期望 ok:true / connected:true / versionMatch:true

# 2. 只读检查
#    NODE：Windows 下 `$(command -v node)` 常返回 /c/.../node 形式，Python subprocess 不认，
#          会报 node-not-found → indeterminate。请直接写 node.exe 的绝对路径，例如
#          --node "D:/tools/node/node.exe"；macOS/Linux 可用 "$(command -v node)"。
python scripts/check_project.py \
  --project <PROJECT> --out tests/evidence/case1 \
  --client "$(command -v lceda-pro)" \
  --bridge <easyeda-eprj3>/scripts/eda.js \
  --node "<NODE_EXE>" \
  --design <DESIGN>

# 3. 初始化审批链并记录 inspect
python scripts/state.py init --log tests/evidence/decision-log.json \
  --project-path examples/demo.eprj3 --name demo
python scripts/state.py append --log tests/evidence/decision-log.json \
  --state inspect --from null --actor agent:review \
  --target-kind project --target-ref demo.eprj3

# 4. 生成方案（停在 await_confirm，不写工程）
python scripts/plan.py --inspect tests/evidence/case1/inspect.json \
  --out tests/evidence/plan --log tests/evidence/decision-log.json \
  --actor agent:review --proposal tests/evidence/proposal.json

# 5. 人工批准（由人执行，agent 不得代填）
python scripts/state.py append --log tests/evidence/decision-log.json \
  --state apply --from await_confirm --actor human:<id> \
  --target-kind pin --target-ref U1.6 --diff-hash <sha256:...> \
  --approved-by human:<id> --approval-source human-cli

# 6. 执行与复验
python scripts/apply.py --log tests/evidence/decision-log.json \
  --diff tests/evidence/plan/diff.json --project <PROJECT> \
  --snapshot jlc-practice_tmpcases/snap --actor agent:review \
  --summary tests/evidence/case3/apply-summary.json   # 成功后直接落盘实测数字
python scripts/verify.py --log tests/evidence/decision-log.json \
  --project <PROJECT> --out tests/evidence/verify --actor agent:review \
  --bridge <easyeda-eprj3>/scripts/eda.js
```

**`apply.py` 没有任何跳过审批的参数**（不存在 `--force` / `--yes` / `--skip-approve`），批准只认落盘的 `apply` 条目。

### 测试案例

| 案例 | 验证点 | 预期 |
|---|---|---|
| [case1](tests/case1.md) | 检查能力 + 防误报 | U1.6 无 NC 标记被识别（客户端 1 类 Netlist Error）；TLC555 不被误报；交付物扩展名已修正故 pass |
| [case2](tests/case2.md) | DRC 判定口径 | 客户端 1 类 Netlist Error / 0 间距违规；本地 33 处（8 mil）仅 advisory |
| [case3](tests/case3.md) | 审批门禁 + 真实改工程 | 未批准一步不动；批准后 `apply` 写入 NC 并同步 PCB，`verify` 得 `passed:true`（实测数字见该文档） |

### 自检命令

```bash
python tests/schema_checks.py .review/decision-log.schema.json   # 约束 schema 结构（34 项断言）
python tests/state_checks.py                                     # 状态机/门禁/环境上下文/时间戳/根因回溯/环境变更提示（45 项）
python tests/report_checks.py                                    # 报告诚信/健壮性/严重级别分组回归（100 项，含前后证据对照卡片 + 根因/环境变更 + 供应链演示区块）
python tests/apply_checks.py                                     # apply 白名单/replacePart 回归（23 项）
python tests/silk_checks.py                                      # DFM-SLK + DFM 几何测量回归（46 项，无需客户端）
python tests/cli_checks.py                                       # 独立 CLI + 安装自检回归（114 项）
python tests/plan_checks.py                                      # 执行能力标注/报告分区/防伪造（61 项）
python tests/interface_checks.py                                 # 接口级规则 + 证据卡片 + stale 标记（50 项）
python tests/pcb_ops_checks.py                                   # 三个 PCB op + 落盘判据 + 防伪造（59 项）
python tests/restore_checks.py                                   # 失败三方比对恢复 + 前置失败保留批准 + I/O 失败注入（62 项）
python tests/evidence_gate_checks.py                              # 证据引用门禁/无引用降级/不进审批流（28 项）
python tests/supply_candidates_checks.py                          # 供应链演示快照/候选提案/不可执行红线（63 项）
python tests/validate_rules_checks.py                             # 规则表/状态转换矩阵校验正反用例（21 项）
python -m py_compile scripts/*.py jlc-review.py                   # 脚本语法（bash/Git Bash；PowerShell 不展开 *，需逐个列出）
```

`tests/schema_checks.py` 校验 `.review/decision-log.schema.json` 的关键约定：7 状态白名单、`rejected → plan`、`apply` 必带批准、`ts` 带时区、路径为仓库相对、`entryHash`/`prevHash` 哈希链。改动 schema 后应先跑它。

`tests/report_checks.py` 把三轮独立评审发现的诚信/健壮性问题固化成断言：徽章 bool 上色、转录数字不得谎称"已按磁盘复核"、两种 `diskChanged` 结构的 size / `NO_CONNECT` 对齐、无扩展名截图降级、`collect_pending` 三类不确定来源、Windows 盘符路径的证据引用解析、非字符串 `rationale` 不崩溃、`sch.addDecap` 不被误写成占位 op。P1 方案 A 的前后证据对照卡片另有断言：期望/实测按 op 对齐、同名 op 不错配、transcribed 不声称已复核、无 summary 不编造实测、畸形字段不崩溃。改动 `report.py` / `verify.py` 后应先跑它。

`tests/silk_checks.py` 把 DFM-SLK 实测踩坑固化成断言：按 FOOTPRINT 块隔离（不同封装同名图元不混算）、ARC 圆弧段跳过不误报、真实工程恰好 1 处真阳性、构造干净工程判 pass（非零非恒定）、不存在路径 `indeterminate`、阈值覆盖来源、无硬编码绝对路径。改动 `pcb_silk.py` 后应先跑它。

### 证据与记录

- 运行时证据落 `tests/evidence/<case>/`：`inspect.json`、`diff.json`、`decision-log.json`、`client-drc.raw.json`、`verify.json`、`apply-summary.json`（后者为 DEVLOG 转录，非运行时落盘）
- `decision-log.json` 的 `entries[]` **只追加**：`seq` 连续 + `entryHash`/`prevHash` 哈希链，由 `scripts/state.py` 校验
- `apply` 必须带 `approvedBy: human:<id>` 且 `approvalSource` 在 schema 枚举内——`state.py append` 与 `apply.py` 都会校验；`apply` 条目另记 `environment`（tty/hostname/pid/python/tsSkewSec——与上条的真实偏移秒数，纳入哈希链）并拒绝墙钟回拨。**边界要说清**：CLI 没有身份认证，`human:` 只是格式约束，能敲命令的人都可以写 `human:任意名`；`environment` 只是提高伪造心理成本、不是认证。本门禁防的是"漏批/跳批/agent 自己写 agent:self"，**不防**有权访问文件系统者伪造批准。需要抗抵赖时应配合外部审批锚定（见 FAQ「外部审批锚定：可复制的具体做法」）。
- `verify` 先把 `verify.json` 落盘，再把它的 `sha256` 写进状态条目的 `evidence`，判定可回溯到原始证据
- `apply` 前必做工程快照；失败时三方比对恢复：只回滚 agent 能证明写过且之后无人动过的文件（`restored: byte-exact`），审批等待期用户手动修改一律保留（`userEditsPreserved` / `unattributedChanges`），证据不全标 `unverifiable` 不动手。逐文件报告落 `_review_tmp/restore-reports/` 并作为 `artifact` evidence 写入 `aborted` 条目

**HTML 审查报告**：`scripts/report.py` 把证据 JSON 渲染成单页 HTML（含"待人工确认"区块、审批链时间线与第六节"改版前后证据对照卡片"），纯标准库、只读证据、离线可打开。第六节卡片把 `diff.json` 的期望侧与 `apply-summary.json` 的实测侧按 op 对齐，展示目标/期望/实测/落盘前后 sha/size 变化，并明确区分"已按磁盘复核（apply-runtime）"与"人工转录未复核（transcribed）"；它是**结构化对照，不是前后截图或自动高亮差异图**（`.eprj3` 无可高亮文本 diff，客户端截图导出 API 未实测）：

```bash
python scripts/report.py \
  --inspect tests/evidence/case3/inspect.json \
  --diff tests/evidence/case3/diff.json \
  --verify tests/evidence/case3/verify.json \
  --log tests/evidence/case3/decision-log.json \
  --apply-summary tests/evidence/case3/apply-summary.json \
  --rules-dir rules \
  --out tests/evidence/case3/report.html
# 可选：--before sch-before.png --after sch-after.png 生成前后截图并排对照（用户提供的真截图，第八节）
```

样例产物见 [tests/evidence/case3/report.html](tests/evidence/case3/report.html)。报告只负责展示，哈希链完整性请用 `scripts/state.py check` 独立校验。方案除按「执行能力分区」外，另按 `critical / warning / info` 分组：级别由权威 op 能力映射推导，**不采信 diff 明文里的 `severity` 字段**，手动项附可复制文字步骤（客户端无对象深链接接口，不虚构跳转能力）。

`inspect.json` 的 `timings` 字段记录各阶段耗时（毫秒：`precheck` / `clientDrc` / `localDrc` / `dfmSilk` / `dfmGeometry` / `deliverables` / `decoupling` / `interfaceChecks` / `total`），便于定位大工程的热点；耗时只作观测，不参与任何判定。

### 已知限制

| 限制 | 现状 | 下一步 |
|---|---|---|
| ~~`sch.setNoConnect` 等写入未接真实 EDA~~ | **已打通**（2026-12-09）：`sch.setNoConnect` + `pcb.importChanges` 已实装并通过全链，`verify` 拿到 `passed:true`；`replacePart` 受限 MVP 已实测落盘 | 仅剩 `sch.fixNetLabel` 占位，按需接入 |
| **入库 op 的落盘判据** | op 成功只认磁盘 sha/size 变化；`save()` 返回 true 不作数 | 新增 op 时必须沿用同一判据 |
| **供应链数据未采集** | 权威 `snapshot.parts` 为 `[]`、`status: not-collected` → 判定仍 `indeterminate`；另有 `demoSnapshot` 合成演示集（DEMO- 占位、非实时、不参与判定）仅展示候选提案格式 | 按 `collectionProtocol` 采集真实 C 号与库存填入权威快照；演示集不得冒充真实料号 |
| **叠层/阻抗无工程声明** | 缺数据即 `indeterminate` | 在工程中声明叠层后再对照 |
| 本地 DRC 仅近似 | AABB 近似，同一板 8 mil→33 处、默认规则→56 处 | 仅作线索，判定只认客户端 |
| ONLINE 模式 | 不可用 `createProject` 建本地工程 | 一律本地 `.eprj3` + `open --path` |
| 前后视觉对照无自动渲染 | 报告第六节是结构化证据对照卡片（op / 目标 / 期望 / 实测 / 落盘 sha / size），**不是前后截图或自动高亮差异图**；`.eprj3` 无可高亮文本 diff，客户端截图导出 API 未实测 | 如需真截图，用 `--before` / `--after` 提供用户自带图片走第八节并排；方案 B（客户端导出）/ C（本地 SVG）待评估，未实测前不宣称 |
| verbose DRC 在 4.1.128 会挂死 | 类别采集改为独立会话 + 60s 预算，拿不到写 `null` | 判定只用 `check(true,false,false)` 布尔值 |

### 闭环已打通（2026-12-09）

核心闭环 **检查 → 方案 → 人工批准 → 真实改工程 → 客户端 DRC 复验** 已在副本上完整跑通：

| 项 | 实测 |
|---|---|
| `apply` | `exit=0`、2 个 op、30s；SCH 352,931→354,339（`NO_CONNECT` 0→1）、PCB 243,892→253,483（+9,591） |
| `verify` | 16s，`passed:true`、`channel=lceda-pro-cli` |
| 重开工程后独立 DRC | 仍 `passed:true`，PCB sha 未回退（真持久化） |
| 审批链 | 5 条连续，`apply` 条目带 `approvedBy=human:weizhuo` 与一致的 `diffHash` |

根因经官方文档原文核验：`pcb_Document.importChanges` 只改**内存文档模型**，必须显式
`pcb_Document.save()` 才落盘；而 `save()` 返回 `true` 也**不等于**磁盘已更新——所以成功判据
是磁盘 sha/size 实际变化。完整证据见 [tests/evidence/case3](tests/evidence/case3)；
其中尺寸/sha 的前后对照在 [apply-summary.json](tests/evidence/case3/apply-summary.json)，
该文件**从 DEVLOG 人工转录**（当轮 apply 输出只打到 stdout、未持久化），已如实标注来源，
新增 op 时应改为由 `apply.py` 直接落盘同结构文件。

> 尚未验证：`sch_Document.save()` 是否需要（本轮 SCH 已实测落盘，属待独立复验的备忘，**不计为已验证**）。

> 供应链部分明确为**框架就绪、数据待采集**：`rules/supply-chain.json` 已记录一次实测探查（`design.json` 无 LCSC 字段、BOM 唯一 `Cxxxx` 为 `C0603` 封装名），因此权威快照没有任何真实料号，所有供应链判定一律 `indeterminate`。
>
> 为使这一维度**可演示**，另设独立的 `demoSnapshot`（`DEMO-C####` 合成占位、非实时、非权威、不参与任何判定），由 `scripts/supply_candidates.py` 在 `plan` 阶段生成结构化 `replacePart` 候选提案，挂到 `diff.json` 的只读字段 `supplyDemoProposals`（不进 diffHash / changes / 审批流 / 工程），报告第六节展示并醒目标注"演示数据、不可直接执行"。候选**不含 libraryUuid、selectedByHuman 恒为 null**，真实写入仍须工程师人工提供 `libraryUuid + name`——"agent 不自选料号"的红线不变。

