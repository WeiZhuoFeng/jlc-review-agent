#!/usr/bin/env bash
# 一键安装（macOS / Linux / Git Bash）
# 用法：bash install/install.sh [--strict]
#   --strict：关键依赖缺失 / 版本不足 / 官方 Skill 下载失败 / doctor 未三项全绿时
#             非 0 退出（适合自动化门禁）；默认模式仍写 env.json 并汇总环境状态。
# 做什么：探测 node 与 lceda-pro 路径 → 下载三个嘉立创官方 Skill → doctor 自检 → 生成 env.json
# 不做什么：不装 lceda-pro 客户端（必须用户自己安装并登录）、不改工程。

set -u
STRICT=false
for arg in "$@"; do
  case "$arg" in
    --strict) STRICT=true ;;
    -h|--help) sed -n '2,7p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "未知参数：$arg（仅支持 --strict）" >&2; exit 2 ;;
  esac
done
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="$REPO/tools"
ENV_JSON="$REPO/env.json"
STRICT_FAILS=()
fail() { echo "错误：$*" >&2; STRICT_FAILS+=("$*"); }

echo "== 1/4 探测工具路径 =="
find_exe() {
  local name="$1"
  command -v "$name" 2>/dev/null && return 0
  local roots=("$HOME/.nvm" "/usr/local" "/opt" "${LCEDA_PRO_DIR:-}" "${NODE_EXE_DIR:-}")
  for root in "${roots[@]}"; do
    [ -n "$root" ] && [ -d "$root" ] || continue
    local hit
    hit="$(find "$root" -maxdepth 6 -type f -name "$name" -print -quit 2>/dev/null)"
    [ -n "$hit" ] && { echo "$hit"; return 0; }
  done
  return 1
}

NODE_EXE="$(find_exe node)" || { echo "未找到 node；请装 Node.js >=18 或设 NODE_EXE_DIR" >&2; fail "缺少 node（需 >=18）"; }
CLI_EXE="$(find_exe lceda-pro)" || { echo "未找到 lceda-pro；请安装嘉立创 EDA 专业版 >=4.1.116 并登录" >&2; fail "缺少 lceda-pro 客户端"; }
echo "node    : ${NODE_EXE:-未找到}"
echo "lceda   : ${CLI_EXE:-未找到}"
if [ -n "${NODE_EXE:-}" ]; then
  NODE_VER="$("$NODE_EXE" --version 2>/dev/null || true)"
  NODE_MAJOR="$(printf '%s' "$NODE_VER" | sed -n 's/^v\([0-9][0-9]*\).*/\1/p')"
  if [ -z "$NODE_MAJOR" ] || [ "$NODE_MAJOR" -lt 18 ] 2>/dev/null; then
    fail "Node.js 版本不足（需 >=18，当前：${NODE_VER:-未知}）"
  else
    echo "node ver: $NODE_VER（>=18）"
  fi
fi

echo "== 2/4 下载官方 Skill =="
mkdir -p "$TOOLS"
# 可选锁定：EASYEDA_SKILL_PINS="easyeda-cli=<sha>,easyeda-eprj3=<sha>,easyeda-format=<sha>"
# 可按仓库独立 pin（三个官方仓库 commit 不同，不能共用一个全局 SHA）；
# EASYEDA_SKILL_COMMIT=<sha> 作为单值回退。无论是否锁定，都把实际 commit 记入
# env.json 的 officialSkillCommits，避免上游静默变更。
PINS="${EASYEDA_SKILL_PINS:-}"
GLOBAL_PIN="${EASYEDA_SKILL_COMMIT:-}"
SKILL_COMMITS=""
for spec in \
  "easyeda-cli|https://github.com/easyeda/easyeda-cli-skill" \
  "easyeda-eprj3|https://github.com/easyeda/easyeda-eprj3-skill" \
  "easyeda-format|https://github.com/easyeda/easyeda-format-skill"; do
  name="${spec%%|*}"; url="${spec#*|}"
  if [ -d "$TOOLS/$name/.git" ]; then
    echo "$name: 已存在，跳过"
  else
    echo "$name: git clone $url"
    git clone --depth 1 "$url" "$TOOLS/$name" || \
      { echo "警告：$name 下载失败（网络？），请手动放到 tools/$name" >&2; fail "官方 Skill 下载失败：$name"; }
  fi
  pin=""
  IFS=';,' read -r -a pin_items <<< "$PINS"
  for item in "${pin_items[@]}"; do
    if [ "${item%%=*}" = "$name" ]; then pin="${item#*=}"; break; fi
  done
  [ -n "$pin" ] || pin="$GLOBAL_PIN"
  if [ -n "$pin" ] && [ -d "$TOOLS/$name/.git" ]; then
    if ! git -C "$TOOLS/$name" cat-file -e "$pin^{commit}" 2>/dev/null; then
      git -C "$TOOLS/$name" fetch --depth 1 origin "$pin" >/dev/null 2>&1 || true
    fi
    if ! git -C "$TOOLS/$name" checkout -q "$pin" 2>/dev/null; then
      echo "警告：无法将 $name 锁定到 $pin（网络或 commit 不存在）" >&2
      fail "官方 Skill 版本锁定失败：$name@$pin"
    fi
  fi
  rev="$(git -C "$TOOLS/$name" rev-parse HEAD 2>/dev/null || echo '')"
  if [ -n "$rev" ]; then
    echo "$name: commit $rev"
    SKILL_COMMITS="$SKILL_COMMITS,$name=$rev"
  fi
done
SKILL_COMMITS="${SKILL_COMMITS#,}"

echo "== 3/4 doctor 自检 =="
DOCTOR_OK=false
if [ -n "${CLI_EXE:-}" ]; then
  doctor_out="$("$CLI_EXE" doctor 2>&1)"
  "$CLI_EXE" mode query
  if printf '%s' "$doctor_out" | grep -q '"ok"[[:space:]]*:[[:space:]]*true' && \
     printf '%s' "$doctor_out" | grep -q '"connected"[[:space:]]*:[[:space:]]*true' && \
     printf '%s' "$doctor_out" | grep -q '"versionMatch"[[:space:]]*:[[:space:]]*true'; then
    DOCTOR_OK=true
    echo "doctor: ok=true / connected=true / versionMatch=true，客户端连接正常"
  else
    echo "警告：doctor 未返回 ok/connected/versionMatch 均为 true，客户端可能未登录或版本不匹配。" >&2
    printf '%s\n' "$doctor_out" >&2
    fail "doctor 未三项全绿（ok/connected/versionMatch）"
  fi
else
  echo "跳过 doctor：客户端未找到"
fi

echo "== 4/4 写 env.json =="
# python3 可能不存在（如某些 Windows Git Bash）；缺失时明确报错退出，不静默跳过。
if command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN=python3
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN=python
else
  echo "错误：未找到 python3 / python，无法生成 env.json，请先安装 Python 3。" >&2
  fail "缺少 Python 3"
  if [ "$STRICT" = true ]; then exit 1; fi
  exit 1
fi
if ! "$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  fail "Python 版本不足（需 >=3.10，当前：$("$PYTHON_BIN" -V 2>&1)）"
fi

# Git Bash 下 $REPO 形如 /c/... ，Windows 原生 Python 不认 POSIX 路径；
# 用 cygpath -w 转成 C:\\... 再写进 env.json。非 Git Bash 保持原样。
BRIDGE_TOOLS="$TOOLS"
if command -v cygpath >/dev/null 2>&1; then
  case "$TOOLS" in
    /?/*) BRIDGE_TOOLS="$(cygpath -w "$TOOLS")" ;;
  esac
fi

"$PYTHON_BIN" - "$NODE_EXE" "$CLI_EXE" "$BRIDGE_TOOLS" "$ENV_JSON" "$DOCTOR_OK" "$SKILL_COMMITS" <<'PY'
import json, sys
node, client, tools, out, doctor_ok, commits_raw = sys.argv[1:7]
commits = {}
for item in (commits_raw or '').split(','):
    if '=' in item:
        k, v = item.split('=', 1)
        commits[k] = v
obj = {
    "node": node or None,
    "client": client or None,
    "bridge": "%s/easyeda-eprj3/scripts/eda.js" % tools if node else None,
    "skillsDir": tools,
    "doctorOk": doctor_ok == "true",
    "officialSkillCommits": commits,
}
with open(out, "w", encoding="utf-8") as f:
    json.dump(obj, f, ensure_ascii=False, indent=2)
print("已写入 %s" % out)
PY

if [ "${#STRICT_FAILS[@]}" -gt 0 ]; then
  echo "== 环境状态：未就绪（${#STRICT_FAILS[@]} 项）==" >&2
  for item in "${STRICT_FAILS[@]}"; do echo "  - $item" >&2; done
  if [ "$STRICT" = true ]; then
    echo "严格模式（--strict）：安装门禁未通过，非 0 退出，请勿把 env.json 当作可真实审查的环境。" >&2
    exit 1
  fi
  echo "提示：宽松模式仍已写出 env.json，仅可用于纯本地回归；真实 EDA 审查前请修复上述项，自动化请用 --strict 作门禁。" >&2
else
  echo "== 环境状态：就绪（node / lceda-pro / 官方 Skill / doctor 全通过）=="
fi
echo "下一步：按 README 第二层加载审查 Skill（install/install-skill.sh 可自动复制到 WorkBuddy 技能目录）"
