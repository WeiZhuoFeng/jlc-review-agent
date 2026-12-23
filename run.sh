#!/usr/bin/env bash
# run.sh —— 从安装开始，一路跑到「方案待批准」的一键脚本（本机 Windows / Git Bash）
#
# 覆盖范围（诚信红线：绝不自动 apply、绝不自动批准）：
#   1. 安装环境（--strict）：探测 node / lceda-pro / python → 下载嘉立创官方 Skill → doctor → env.json；门禁不过直接退出
#   2. 安装审查 Skill：复制 SKILL.md / reference / 仓库指针 / START_PROMPT
#   3. 安装自检：selftest --run-tests，要求 ok:true
#   4. 只读审查到方案：check → init → inspect → plan，停在 await_confirm
#
# 停下后由你本人审阅 diff.json，手动批准并执行 apply / verify（命令会打印在最后）。
#
# 用法：
#   bash run.sh                                   # 用默认示例工程
#   bash run.sh --project path/to/board.eprj3     # 指定工程
#   bash run.sh --proposal path/to/proposal.json  # 提供人工变更清单（否则只按可修 finding 出方案）
#   bash run.sh --skip-install                    # 已装好，只跑自检 + 审查
#   bash run.sh --help
#
# 环境变量（覆盖探测）：NODE_EXE / LCEDA_EXE / PYTHON_EXE / BRIDGE_JS / DESIGN_JSON
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO"

PYTHON_EXE="${PYTHON_EXE:-}"
NODE_EXE="${NODE_EXE:-}"
LCEDA_EXE="${LCEDA_EXE:-}"
BRIDGE_JS="${BRIDGE_JS:-}"
DESIGN_JSON="${DESIGN_JSON:-$REPO/examples/design.json}"
PROJECT=""
PROPOSAL=""
SKIP_INSTALL=0
EVIDENCE_DIR="$REPO/_review_tmp/run-evidence"
LOG_FILE="$EVIDENCE_DIR/decision-log.json"

usage() { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
  case "$1" in
    --project)       PROJECT="${2:?--project 需要一个路径}"; shift 2 ;;
    --proposal)      PROPOSAL="${2:?--proposal 需要一个路径}"; shift 2 ;;
    --skip-install)  SKIP_INSTALL=1; shift ;;
    -h|--help)       usage; exit 0 ;;
    *) echo "未知参数：$1（用 --help 查看用法）" >&2; exit 2 ;;
  esac
done

step()  { printf '\n===== %s =====\n' "$1"; }
die()   { echo "错误：$1" >&2; exit 1; }
oknote(){ echo "  ✓ $1"; }
warn()  { echo "  ! $1（不阻塞，继续）" >&2; }

# ---------- 0. 基础探测 ----------
step "0/4 探测运行环境"
if [ -z "$PYTHON_EXE" ]; then
  for c in python python3; do
    if command -v "$c" >/dev/null 2>&1; then PYTHON_EXE="$(command -v "$c")"; break; fi
  done
fi
[ -n "$PYTHON_EXE" ] || die "未找到 python；请安装 Python 3 或设 PYTHON_EXE"
# Git Bash 的 /c/... 形式 Windows 原生 python 不认；转 C:/... 供 subprocess 使用。
py_win="$PYTHON_EXE"
if command -v cygpath >/dev/null 2>&1; then
  case "$PYTHON_EXE" in /?/*) py_win="$(cygpath -w "$PYTHON_EXE")"; esac
fi
py_win="${py_win//\\//}"
oknote "python = $py_win"

if [ -z "$NODE_EXE" ]; then
  if command -v node >/dev/null 2>&1; then NODE_EXE="$(command -v node)"; fi
fi
node_win="$NODE_EXE"
if command -v cygpath >/dev/null 2>&1 && [ -n "$NODE_EXE" ]; then
  case "$NODE_EXE" in /?/*) node_win="$(cygpath -w "$NODE_EXE")"; esac
fi
node_win="${node_win//\\//}"
oknote "node   = ${node_win:-未找到（DRC 会记 indeterminate）}"

if [ -z "$LCEDA_EXE" ]; then
  if command -v lceda-pro >/dev/null 2>&1; then LCEDA_EXE="$(command -v lceda-pro)"; fi
fi
oknote "lceda  = ${LCEDA_EXE:-未找到（doctor 会记失败）}"

# ---------- 1. 安装环境 ----------
if [ "$SKIP_INSTALL" -eq 1 ]; then
  step "1/4 安装环境（跳过：--skip-install）"
else
  step "1/4 安装环境（官方 Skill + doctor + env.json）"
  bash "$REPO/install/install.sh" --strict || die "install.sh --strict 失败；先看上面报错（常见：node/lceda-pro 未安装或未登录）"
  oknote "环境安装脚本执行完毕"
fi

# ---------- 2. 安装审查 Skill ----------
if [ "$SKIP_INSTALL" -eq 1 ]; then
  step "2/4 安装审查 Skill（跳过：--skip-install）"
else
  step "2/4 安装审查 Skill（SKILL.md + 指针 + 启动提示词）"
  bash "$REPO/install/install-skill.sh" || die "install-skill.sh 失败"
  oknote "审查 Skill 已装到用户级技能目录"
fi

# ---------- 3. 自检 ----------
step "3/4 安装自检（十二套回归）"
selftest_out="$("$py_win" "$REPO/install/selftest.py" --run-tests 2>&1)" || true
echo "$selftest_out" | tail -n 30
# 断言 ok:true（用 python 解析最后一段 JSON，避免 grep 误判）
printf '%s' "$selftest_out" | "$py_win" -c '
import sys, json
raw = sys.stdin.read()
try:
    data = json.loads(raw)
except Exception:
    # 前面可能有非 JSON 噪声，取最后一个 { 开头的块
    i = raw.find("{")
    data = json.loads(raw[i:]) if i >= 0 else {}
sys.exit(0 if data.get("ok") is True else 1)
' || die "自检 ok!=true：环境未就绪，先按上面报错修复（装 node/lceda-pro、装审查 Skill）"
oknote "自检 ok:true"

# ---------- 4. 只读审查到方案 ----------
step "4/4 只读审查到方案（check → init → inspect → plan）"

# 默认工程：示例工程（只读样例，脚本不会改它）
if [ -z "$PROJECT" ]; then
  PROJECT="$REPO/examples/li-ion-555-breathing.eprj3"
fi
[ -d "$PROJECT" ] || die "工程目录不存在：$PROJECT"
oknote "工程 = $PROJECT"

# bridge：只认仓库内 tools/（由 install.sh 下载）或环境变量 BRIDGE_JS；
# 不回退到同级目录，避免执行意料之外的外部代码。
if [ -z "$BRIDGE_JS" ] && [ -f "$REPO/tools/easyeda-eprj3/scripts/eda.js" ]; then
  BRIDGE_JS="$REPO/tools/easyeda-eprj3/scripts/eda.js"
fi
if [ -n "$BRIDGE_JS" ]; then oknote "bridge = $BRIDGE_JS"; else warn "未找到 eda.js；客户端 DRC 会记 indeterminate（不默认通过）"; fi

rm -rf "$EVIDENCE_DIR"
mkdir -p "$EVIDENCE_DIR"

# 4a) 只读检查
echo "  · check_project（只读，落盘证据）"
"$py_win" "$REPO/scripts/check_project.py" \
  --project "$PROJECT" --out "$EVIDENCE_DIR" \
  ${LCEDA_EXE:+--client "$LCEDA_EXE"} \
  ${BRIDGE_JS:+--bridge "$BRIDGE_JS"} \
  ${node_win:+--node "$node_win"} \
  --design "$DESIGN_JSON" || die "check_project 失败"
oknote "inspect.json 已生成"

# 4b) 初始化审批链 + inspect 状态
PROJECT_REL="${PROJECT#$REPO/}"
PROJECT_NAME="$(basename "$PROJECT" .eprj3)"
echo "  · 初始化审批链（inspect）"
"$py_win" "$REPO/scripts/state.py" init \
  --log "$LOG_FILE" --project-path "$PROJECT_REL" --name "$PROJECT_NAME" || die "state init 失败"
"$py_win" "$REPO/scripts/state.py" append \
  --log "$LOG_FILE" --state inspect --from null \
  --actor "agent:run-sh" --target-kind project --target-ref "$PROJECT_NAME" || die "state append inspect 失败"

# 4c) 生成方案（plan）。无 proposal 且无可修 finding、或 DRC indeterminate 时 plan 会非 0 退出：
#     必须非 0 结束，不能打印不存在的 diff 路径与 approve 模板（诚信红线）。
echo "  · 生成方案（plan → await_confirm）"
plan_args=(--inspect "$EVIDENCE_DIR/inspect.json" --out "$EVIDENCE_DIR" --log "$LOG_FILE" --actor "agent:run-sh")
[ -n "$PROPOSAL" ] && [ -f "$PROPOSAL" ] && plan_args+=(--proposal "$PROPOSAL")
if "$py_win" "$REPO/scripts/plan.py" "${plan_args[@]}"; then
  oknote "方案已生成，停在 await_confirm（工程零改动）"
else
  echo "错误：plan 未生成方案，未进入 await_confirm，不打印 approve/apply 模板。" >&2
  echo "      常见原因：客户端未打开该工程（DRC indeterminate）、无可修项且未提供 --proposal。" >&2
  echo "      处理：在客户端打开该工程后重跑，或准备 proposal.json 后加 --proposal <file>。" >&2
  exit 1
fi

# ---------- 收尾：链校验（失败即停） + 人工门禁提示 ----------
echo "  审批链校验："
"$py_win" "$REPO/scripts/state.py" check --log "$LOG_FILE" 2>&1 | sed 's/^/    /' || die "审批链校验失败，停止，不打印 approve/apply 模板"
step "完成：以下由你本人决定，脚本到此为止"
echo "  证据目录 : $EVIDENCE_DIR"
echo "  审批日志 : $LOG_FILE"
echo "  方案文件 : $EVIDENCE_DIR/diff.json"
echo "  报告     : $EVIDENCE_DIR/report.html（若有）"
echo
echo "  ┌─────────────────────────────────────────────────────────────┐"
echo "  │ 硬门禁：本脚本绝不自动批准、绝不执行 apply。                 │"
echo "  │ 请本人审阅 diff.json 后，再手动执行 approve → apply → verify。│"
echo "  └─────────────────────────────────────────────────────────────┘"
echo "  下一步命令（模板，GENERATED_DIFF_HASH 用 diff.json 里的 diffHash 替换）："
echo "    python jlc-review.py approve --log \"$LOG_FILE\" --diff-hash sha256:<...> \\"
echo "      --actor human:<你的名字> --approval-source human-cli \\"
echo "      --target-kind project --target-ref \"$PROJECT_NAME\""
echo "    python jlc-review.py apply --log \"$LOG_FILE\" --diff \"$EVIDENCE_DIR/diff.json\" \\"
echo "      --project \"$PROJECT\" --snapshot <快照目录> --actor agent:me"
echo "    python jlc-review.py verify --log \"$LOG_FILE\" --project \"$PROJECT\" \\"
echo "      --out \"$EVIDENCE_DIR\" --actor agent:me"
echo
echo "  提示：apply 前必须先做完整工程快照；快照失败不得写入。"
