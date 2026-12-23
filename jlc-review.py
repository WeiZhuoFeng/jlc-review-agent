#!/usr/bin/env python3
"""jlc-review —— 嘉立创 EDA 工程审查的独立 CLI 入口。

把核心链路 check → init → inspect → plan → approve → apply → verify → log
封装为命令行子命令，让审查能力**不依赖 DSH / WorkBuddy 宿主的 Skill 自动加载机制**。
（check 产出 inspect.json 与 init 建链互不依赖，与 run.sh 顺序一致；plan 需两者齐备。）

设计约定（诚信红线，勿改）：
  1. 本文件只做「参数转发 + 友好提示 + 防后门」，不重新实现任何判定逻辑；
     实际工作仍由 scripts/ 下已通过回归的脚本完成，保证 CLI 与 Skill 行为一致。
  2. 子命令除参数名外的部分原样透传给底层脚本，零重复维护。
  3. apply 的人工门禁由 state.py / apply.py 强制；CLI 额外提供显式 approve
     子命令并要求 human: 主体，但绝不提供 --yes/--force/--skip-approve 后门。
  4. 只依赖 Python 标准库。

用法：
  python jlc-review.py --help
  python jlc-review.py init    --log <log.json> --project-path <仓库相对路径>.eprj3 --name <工程名>
  python jlc-review.py check   --project <工程>.eprj3 --out <证据目录> [--client ...]
  python jlc-review.py inspect --log <log.json> --actor agent:me --target-kind project --target-ref <工程名>
  python jlc-review.py plan    --inspect <inspect.json> --out <目录> --log <log.json> --actor agent:me [--proposal ...]
  python jlc-review.py approve --log <log.json> --diff-hash sha256:... --actor human:<id> --approval-source human-cli --target-kind project --target-ref <name>
  python jlc-review.py apply   --log <log.json> --diff <diff.json> --project <工程> --snapshot <快照目录> --actor agent:me
  python jlc-review.py verify  --log <log.json> --project <工程> --out <目录> --actor agent:me
  python jlc-review.py log     --log <log.json> [--verify-evidence]
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, 'scripts')

# 子命令 -> (底层脚本, 固定前缀参数)。前缀参数插在透传参数之前。
# approve/log 复用 state.py，只是选择不同的子命令与状态。
ROUTES = {
    'init':    ('state.py', ['init']),
    'check':   ('check_project.py', []),
    'inspect': ('state.py', ['append', '--state', 'inspect', '--from', 'null']),
    'plan':    ('plan.py', []),
    'apply':   ('apply.py', []),
    'verify':  ('verify.py', []),
    'approve': ('state.py', ['append', '--state', 'apply', '--from', 'await_confirm']),
    'log':     ('state.py', ['check']),
}

# 禁止的跳过类参数。与 apply.py:637 的 forbidden 对齐（并多禁几个同义写法）。
# 注意：这里拒绝的是"命令行参数层面"的跳过；human: 前缀本身只是格式约束、
# 无身份认证——门禁真正防的是漏批/跳批，不是伪造批准（见 README FAQ）。
FORBIDDEN_FLAGS = {'--force', '--yes', '--skip-approve', '--no-verify',
                   '--no-approve', '--auto-approve'}

# 允许重复出现的参数（action='append'）。其余单值参数一旦重复，wrapper 校验的
# 可能是第一个、argparse 取的却是最后一个，会造成门禁与落盘不一致（评审 P2）。
REPEATABLE_FLAGS = {'--evidence'}

# 子命令独立帮助：只列用户该填的参数，不转发底层 state.py 的 --state/--from
# 等内部参数，避免"帮助泄漏实现且真正需要的参数反而不直观"（评审 P2）。
SUBCOMMAND_HELP = {
    'init': """usage: jlc-review.py init --log <log.json> --project-path <rel.eprj3> --name <name>

初始化审批链（首条记录为 inspect）。纯本地，不碰工程。
  --log           审批日志路径
  --project-path  仓库内相对工程路径，如 examples/li-ion-555-breathing.eprj3
  --name          工程名
""",
    'check': """usage: jlc-review.py check --project <工程.eprj3> --out <证据目录> [--client lceda-pro] [--json]

只读检查并落盘 inspect.json（权威判定需客户端会话）。
  --project   本地 .eprj3 工程路径（文件夹）
  --out       证据输出目录
  --client    客户端命令，默认探测 lceda-pro
  --json      精简 JSON 输出
""",
    'inspect': """usage: jlc-review.py inspect --log <log.json> --actor agent:<id> --target-kind project --target-ref <name>

向审批链追加 inspect 状态（真正的产品检查是 check 子命令）。
  --log / --actor / --target-kind / --target-ref  必填
  [--note <说明>]  可选备注
""",
    'plan': """usage: jlc-review.py plan --inspect <inspect.json> --out <目录> --log <log.json> --actor agent:<id> [--proposal <json>]

基于有效 inspect.json 生成改版方案并进入 await_confirm；工程零改动。
  --inspect    check 产出的 inspect.json
  --out        方案输出目录（diff.json / report.html）
  --log        审批日志
  --actor      执行主体，如 agent:me
  --proposal   可选的人工变更清单；无此文件时仅对有机器可验证引用的 finding 出方案
""",
    'approve': """usage: jlc-review.py approve --log <log.json> --diff-hash sha256:<64hex> --actor human:<id> --approval-source human-cli --target-kind project --target-ref <name>

人工批准已审阅的 diff（格式约束，无身份认证；防漏批不防伪造批准）。
  --diff-hash        必须取自已审阅的 diff.json 中的 diffHash
  --actor            必须 human:<id>，禁止 agent 自批
  --approval-source  human-chat / human-cli / human-ui / external-ticket
  --target-kind / --target-ref  审批目标
  [--approved-by <human:id>]    可选，缺省用 --actor
""",
    'apply': """usage: jlc-review.py apply --log <log.json> --diff <diff.json> --project <工程> --snapshot <快照目录> --actor agent:<id>

在显式人工批准后执行白名单写入，失败按三方快照字节级恢复。
  --log / --diff / --project / --snapshot / --actor  必填
""",
    'verify': """usage: jlc-review.py verify --log <log.json> --project <工程> --out <目录> --actor agent:<id>

写入后复验（网表比对 + 客户端 DRC），失败回溯触发它的 apply 条目。
  --log / --project / --out / --actor  必填
""",
    'log': """usage: jlc-review.py log --log <log.json> [--verify-evidence]

校验审批链的只追加性、哈希链、上下文 stale 与环境变更提示。
  --log              审批日志
  --verify-evidence  同时重算每条 evidence 文件的 sha256
""",
}

# 每个子命令成功后的「下一步」提示（写到 stderr，不污染底层脚本的 JSON 输出）。
NEXT_HINT = {
    'init':    '审批链已初始化。下一步跑 inspect 写入首个状态（plan 还需 check 产出的 inspect.json）。',
    'inspect': 'inspect 状态已落盘；确认有效 inspect.json 后跑 plan 生成方案。',
    'check':   '下一步：init + inspect 写入审批链起点，再跑 plan（check 与 init 互不依赖）。',
    'plan':    '已停在 await_confirm，工程零改动。需人工审阅 diff 后跑 approve。',
    'approve': '已落盘人工批准（apply 状态）。现在可跑 apply 执行白名单写入。',
    'apply':   '写入完成（成功或已干净回滚）。现在跑 verify 做客户端 DRC 复验。',
    'verify':  '复验完成。若 passed=false 回到 inspect 重新迭代，勿直接再 apply。',
    'log':     '链校验通过。',
}


class CliError(Exception):
    """用户可理解的 CLI 层错误；直接打印消息并以非 0 退出。"""


def _flag_value(tokens: list[str], flag: str) -> str | None:
    """取 --flag value 或 --flag=value 两种 argparse 常规形式的值。

    只认 --flag value 会漏掉 --flag=value：approve --actor=human:alice 被误判为
    没给 actor；更糟的是 --approved-by=human:bob 被判"没给"后又被自动补上
    --approved-by human:<actor>，argparse 取后者，静默覆盖用户显式值（评审 P2）。
    """
    for i, tok in enumerate(tokens):
        if tok == flag:
            return tokens[i + 1] if i + 1 < len(tokens) else None
        if tok.startswith(flag + '='):
            return tok[len(flag) + 1:]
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

    # 防后门：任何子命令都不得携带跳过类参数（含 --force=true 形式）。
    # 措辞刻意精确：拒绝的是命令行参数，不宣称"审批不可绕过"——human: 前缀
    # 无身份认证，这是格式约束而非强认证（见 README FAQ）。
    for token in rest:
        if token.split('=', 1)[0] in FORBIDDEN_FLAGS:
            raise CliError('CLI 禁止跳过类参数 %s（审批门禁见 state.py）' % token)

    # 重复单值参数会让 wrapper 校验与 argparse 取值不一致（例如 approve 重复
    # --actor 时校验第一个、落盘最后一个），统一在 CLI 层拒绝。
    counts: dict[str, int] = {}
    for token in rest:
        if not token.startswith('--'):
            continue
        flag = token.split('=', 1)[0]
        if flag in REPEATABLE_FLAGS:
            continue
        counts[flag] = counts.get(flag, 0) + 1
    dupes = [f for f, n in counts.items() if n > 1]
    if dupes:
        raise CliError('重复的单值参数：%s（同一参数只能传一次；可重复参数：%s）'
                       % (', '.join(dupes), ', '.join(sorted(REPEATABLE_FLAGS))))

    script, prefix = ROUTES[sub]
    script_path = os.path.join(SCRIPTS, script)
    if not os.path.isfile(script_path):
        raise CliError('底层脚本不存在：%s' % script_path.replace('\\', '/'))

    # approve 的额外门禁：主体必须是 human:<id>，且要绑定 diffHash 与目录。
    # 注意这只是提前给出友好错误；真正的强校验在 state.py check_apply_gate。
    if sub == 'approve':
        actor = _flag_value(rest, '--actor')
        if not actor or not actor.startswith('human:'):
            raise CliError('approve 的 --actor 必须是 human:<id> 格式'
                           '（格式约束，无身份认证；防漏批不防伪造批准）')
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

    # 子命令级 --help：先于门禁，打印本子命令的独立帮助。
    # 不转发到底层 state.py append --help，避免泄漏 --state/--from 等内部参数。
    want_help = any(t in ('-h', '--help') for t in argv[1:])
    if want_help and argv[0] in ROUTES:
        print(SUBCOMMAND_HELP[argv[0]], end='')
        return 0

    try:
        cmd = build_command(argv)
    except CliError as exc:
        print('jlc-review: %s' % exc, file=sys.stderr)
        return 2

    try:
        rc = subprocess.run(cmd).returncode
    except OSError as exc:
        print('jlc-review: 无法启动底层脚本：%s' % exc, file=sys.stderr)
        return 2
    if rc == 0 and not want_help:
        print('jlc-review[%s]: %s' % (argv[0], NEXT_HINT.get(argv[0], '完成。')),
              file=sys.stderr)
    return rc


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
