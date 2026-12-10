"""回归断言：独立 CLI 入口 jlc-review.py。

用法（仓库根目录）：
    python tests/cli_checks.py

纯本地用例，不启动客户端、不真实执行子命令，只锁：
  - 六个子命令都映射到正确的底层脚本
  - 参数原样透传、approve/log 的固定前缀正确
  - 后门参数（--force/--yes/--skip-approve 等）一律拒绝
  - approve 必须有 human: 主体、diff-hash、合法 approval-source、target
  - 只依赖 Python 标准库（不 import 任何 DSH / WorkBuddy / 第三方模块）
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 文件名带连字符，用 importlib 从路径加载。
_spec = importlib.util.spec_from_file_location('jlc_review_cli',
                                               os.path.join(ROOT, 'jlc-review.py'))
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def raises(fn, needle, msg):
    try:
        fn()
    except cli.CliError as exc:
        check(needle in str(exc), '%s（实际异常：%s）' % (msg, exc))
        return
    raise AssertionError('%s —— 但函数没有抛异常' % msg)


def script_of(cmd):
    """取命令里的底层脚本 basename。"""
    return os.path.basename(cmd[1])


def test_routes():
    expected = {
        'check': 'check_project.py',
        'plan': 'plan.py',
        'apply': 'apply.py',
        'verify': 'verify.py',
        'approve': 'state.py',
        'log': 'state.py',
    }
    check(set(cli.ROUTES) == set(expected), '六个子命令集合正确')
    for sub, script in expected.items():
        args = [sub]
        if sub == 'approve':
            args += ['--actor', 'human:alice', '--diff-hash', 'sha256:' + 'a' * 64,
                     '--approval-source', 'human-cli',
                     '--target-kind', 'project', '--target-ref', 'demo']
        cmd = cli.build_command(args)
        check(script_of(cmd) == script, '%s 映射到 %s' % (sub, script))
        check(cmd[0] == sys.executable, '%s 使用当前 Python 解释器' % sub)


def test_passthrough():
    cmd = cli.build_command(['check', '--project', 'P.eprj3', '--out', 'O',
                             '--client', 'lceda-pro', '--no-silk', '--json'])
    for token in ['--project', 'P.eprj3', '--out', 'O', '--client', 'lceda-pro',
                  '--no-silk', '--json']:
        check(token in cmd, '参数原样透传：%s' % token)
    check(cmd[-1] == '--json' or '--json' in cmd, '末尾参数未丢失')


def test_fixed_prefix():
    cmd = cli.build_command(['log', '--log', 'x.json'])
    check('check' in cmd, 'log 前缀含 state.py check 子命令')
    cmd = cli.build_command(['approve', '--log', 'x.json', '--actor', 'human:alice',
                             '--diff-hash', 'sha256:' + 'a' * 64,
                             '--approval-source', 'human-cli',
                             '--target-kind', 'project', '--target-ref', 'demo'])
    for token in ['append', '--state', 'apply', '--from', 'await_confirm']:
        check(token in cmd, 'approve 前缀含 %s' % token)


def test_no_backdoor():
    for flag in ['--force', '--yes', '--skip-approve', '--no-approve', '--auto-approve']:
        raises(lambda f=flag: cli.build_command(['apply', f]),
               '人工审批不可绕过', '拒绝后门 %s' % flag)


def test_approve_gate():
    base = ['approve', '--diff-hash', 'sha256:' + 'a' * 64,
            '--approval-source', 'human-cli',
            '--target-kind', 'project', '--target-ref', 'demo']
    raises(lambda: cli.build_command(base),
           'human:', 'approve 缺 human: 主体被拒')
    raises(lambda: cli.build_command(['approve', '--actor', 'agent:self',
                                      '--diff-hash', 'sha256:' + 'a' * 64,
                                      '--approval-source', 'human-cli',
                                      '--target-kind', 'project', '--target-ref', 'd']),
           'human:', 'agent 自批被拒')
    raises(lambda: cli.build_command(['approve', '--actor', 'human:alice',
                                      '--approval-source', 'human-cli',
                                      '--target-kind', 'project', '--target-ref', 'd']),
           'diff-hash', 'approve 缺 diff-hash 被拒')
    raises(lambda: cli.build_command(['approve', '--actor', 'human:alice',
                                      '--diff-hash', 'sha256:' + 'a' * 64,
                                      '--target-kind', 'project', '--target-ref', 'd']),
           'approval-source', 'approve 缺 approval-source 被拒')
    # 外部审批锚定来源应被接受
    cmd = cli.build_command(['approve', '--actor', 'human:alice',
                             '--diff-hash', 'sha256:' + 'a' * 64,
                             '--approval-source', 'external-ticket',
                             '--target-kind', 'project', '--target-ref', 'd'])
    check(script_of(cmd) == 'state.py', 'external-ticket 来源可用（外部锚定）')
    # approvedBy 缺省时用 actor 补齐（底层 apply 门禁强制该字段）
    check('--approved-by' in cmd and 'human:alice' in cmd,
          'approve 缺省 --approved-by 时用 human: actor 补齐')
    # 显式给的 approvedBy 优先，不重复添加
    cmd2 = cli.build_command(['approve', '--actor', 'human:alice',
                              '--approved-by', 'human:bob',
                              '--diff-hash', 'sha256:' + 'a' * 64,
                              '--approval-source', 'human-cli',
                              '--target-kind', 'project', '--target-ref', 'd'])
    check(cmd2.count('--approved-by') == 1 and 'human:bob' in cmd2,
          '显式 approvedBy 优先且不重复')


def test_unknown_sub():
    raises(lambda: cli.build_command(['frobnicate']), '未知子命令', '未知子命令被拒')
    raises(lambda: cli.build_command([]), '缺少子命令', '空参数被拒')


def test_stdlib_only():
    import ast
    src = open(os.path.join(ROOT, 'jlc-review.py'), encoding='utf-8').read()
    tree = ast.parse(src)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split('.')[0])
    allowed = {'__future__', 'os', 'sys', 'argparse', 'subprocess'}
    check(imported <= allowed, 'CLI 只 import 标准库：实际 %s' % sorted(imported))
    check('subprocess' in imported, 'CLI 用 subprocess 转发到底层脚本')


def main():
    test_routes()
    test_passthrough()
    test_fixed_prefix()
    test_no_backdoor()
    test_approve_gate()
    test_unknown_sub()
    test_stdlib_only()
    print('CLI CHECKS PASSED (%d checks)' % CHECKS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
