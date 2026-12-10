#!/usr/bin/env python3
"""jlc-review —— 嘉立创 EDA 工程审查的独立 CLI 入口。

把核心链路 check → plan → approve → apply → verify 封装为命令行子命令，
让审查能力**不依赖 DSH / WorkBuddy 宿主的 Skill 自动加载机制**。

设计约定（诚信红线，勿改）：
  1. 本文件只做「参数转发 + 友好提示 + 防后门」，不重新实现任何判定逻辑；
     实际工作仍由 scripts/ 下已通过回归的脚本完成，保证 CLI 与 Skill 行为一致。
  2. 子命令除参数名外的部分原样透传给底层脚本，零重复维护。
  3. apply 的人工门禁由 state.py / apply.py 强制；CLI 额外提供显式 approve
     子命令并要求 human: 主体，但绝不提供 --yes/--force/--skip-approve 后门。
  4. 只依赖 Python 标准库。

用法：
  python jlc-review.py --help
  python jlc-review.py check    --project <工程>.eprj3 --out <证据目录> [--client ...]
  python jlc-review.py plan     --inspect <inspect.json> --out <目录> --log <log.json> --actor agent:me [--proposal ...]
  python jlc-review.py approve  --log <log.json> --diff-hash sha256:... --actor human:<id> --target-kind project --target-ref <name>
  python jlc-review.py apply    --log <log.json> --diff <diff.json> --project <工程> --snapshot <快照目录> --actor agent:me
  python jlc-review.py verify   --log <log.json> --project <工程> --out <目录> --actor agent:me
  python jlc-review.py log      --log <log.json> [--verify-evidence]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, 'scripts')

# 子命令 -> (底层脚本, 固定前缀参数)。前缀参数插在透传参数之前。
# approve/log 复用 state.py，只是选择不同的子命令与状态。
ROUTES = {
    'check':   ('check_project.py', []),
    'plan':    ('plan.py', []),
    'apply':   ('apply.py', []),
    'verify':  ('verify.py', []),
    'approve': ('state.py', ['append', '--state', 'apply', '--from', 'await_confirm']),
    'log':     ('state.py', ['check']),
}

# 明确禁止的后门参数：人工审批不可绕过。
FORBIDDEN_FLAGS = {'--force', '--yes', '--skip-approve', '--no-approve', '--auto-approve'}

# 每个子命令成功后的「下一步」提示（写到 stderr，不污染底层脚本的 JSON 输出）。
NEXT_HINT = {
    'check':   '下一步：用 state.py init + append 写入 inspect 状态，再跑 plan。',
    'plan':    '已停在 await_confirm，工程零改动。需人工审阅 diff 后跑 approve。',
    'approve': '已落盘人工批准（apply 状态）。现在可跑 apply 执行白名单写入。',
    'apply':   '写入完成（成功或已干净回滚）。现在跑 verify 做客户端 DRC 复验。',
    'verify':  '复验完成。若 passed=false 回到 inspect 重新迭代，勿直接再 apply。',
    'log':     '链校验通过。',
}


class CliError(Exception):
    """用户可理解的 CLI 层错误；直接打印消息并以非 0 退出。"""


def _flag_value(tokens: list[str], flag: str) -> str | None:
    """取 --flag value 形式的值；不存在或没有值返回 None。"""
    if flag in tokens:
        idx = tokens.index(flag)
        if idx + 1 < len(tokens):
            return tokens[idx + 1]
    return None


def build_command(argv: list[str]) -> list[str]:
    """把 CLI 参数映射为要执行的底层命令（纯函数，便于本地回归）。

    argv 形如 ['check', '--project', 'X', ...]：第一个元素是子命令，其余原样透传。
    """
    if not argv:
        raise CliError('缺少子命令；用 --help 查看可用命令')
    sub = argv[0]
    if sub not in ROUTES:
        raise CliError('未知子命令 %r；可用：%s' % (sub, ', '.join(ROUTES)))
    rest = list(argv[1:])

    # 防后门：任何子命令都不得携带跳过审批的参数。
    for token in rest:
        if token in FORBIDDEN_FLAGS:
            raise CliError('禁止参数 %s：人工审批不可绕过' % token)

    script, prefix = ROUTES[sub]
    script_path = os.path.join(SCRIPTS, script)
    if not os.path.isfile(script_path):
        raise CliError('底层脚本不存在：%s' % script_path.replace('\\', '/'))

    # approve 的额外门禁：主体必须是 human:<id>，且要绑定 diffHash 与目录。
    # 注意这只是提前给出友好错误；真正的强校验在 state.py check_apply_gate。
    if sub == 'approve':
        actor = _flag_value(rest, '--actor')
        if not actor or not actor.startswith('human:'):
            raise CliError('approve 的 --actor 必须是 human:<id>，agent 不得自批')
        if not _flag_value(rest, '--diff-hash'):
            raise CliError('approve 必须提供 --diff-hash（绑定已审阅的 diff）')
        source = _flag_value(rest, '--approval-source')
        if source not in ('human-chat', 'human-cli', 'human-ui', 'external-ticket'):
            raise CliError('approve 必须提供 --approval-source'
                           '（human-chat/human-cli/human-ui/external-ticket）')
        if not _flag_value(rest, '--target-kind') or not _flag_value(rest, '--target-ref'):
            raise CliError('approve 必须提供 --target-kind 与 --target-ref')
        # 底层 state.py 的 apply 门禁强制 approvedBy（批准人）；approve 的 actor
        # 语义就是批准人，缺省时用 actor 补齐，避免用户漏写导致 approve 失败。
        # 显式给的 --approved-by 优先（仍须 human:，由底层强校验）。
        if not _flag_value(rest, '--approved-by'):
            rest = rest + ['--approved-by', actor]

    return [sys.executable, script_path] + prefix + rest


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    # 子命令级的 --help 交给底层脚本解释其完整参数说明。
    try:
        cmd = build_command(argv)
    except CliError as exc:
        print('jlc-review: %s' % exc, file=sys.stderr)
        return 2

    # 若用户请求子命令帮助，直接执行（底层 argparse 会打印后退出 0）。
    want_help = any(t in ('-h', '--help') for t in argv[1:])
    try:
        rc = subprocess.run(cmd).returncode
    except OSError as exc:
        print('jlc-review: 无法启动底层脚本：%s' % exc, file=sys.stderr)
        return 2
    if rc == 0 and not want_help:
        print('jlc-review[%s]: %s' % (argv[0], NEXT_HINT.get(argv[0], '完成。')),
              file=sys.stderr)
    return rc


if __name__ == '__main__':
    sys.exit(main())
