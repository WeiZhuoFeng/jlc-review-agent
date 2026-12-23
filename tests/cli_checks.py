"""回归断言：独立 CLI 入口 jlc-review.py。

用法（仓库根目录）：
    python tests/cli_checks.py

纯本地用例（不启动客户端；部分用 subprocess 真跑 CLI，但都是无客户端路径）：
  - 八个子命令都映射到正确的底层脚本
  - 参数原样透传、approve/log 的固定前缀正确
  - 后门参数（--force/--yes/--skip-approve/--no-verify 等）一律拒绝
  - approve 必须有 human: 主体、diff-hash、合法 approval-source、target
  - --help 示例/子命令帮助/缺参提示/端到端落盘（覆盖"文档命令照抄跑不通"类问题）
  - 只依赖 Python 标准库（不 import 任何 DSH / WorkBuddy / 第三方模块）
"""
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile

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
        'init': 'state.py',
        'check': 'check_project.py',
        'inspect': 'state.py',
        'plan': 'plan.py',
        'apply': 'apply.py',
        'verify': 'verify.py',
        'approve': 'state.py',
        'log': 'state.py',
    }
    check(set(cli.ROUTES) == set(expected), '八个有序子命令集合正确')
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
    for flag in ['--force', '--yes', '--skip-approve', '--no-verify',
                 '--no-approve', '--auto-approve']:
        raises(lambda f=flag: cli.build_command(['apply', f]),
               '禁止跳过类参数', '拒绝后门 %s' % flag)
    # --force=true 形式也要拦（不能只精确匹配整个 token）
    raises(lambda: cli.build_command(['apply', '--force=true']),
           '禁止跳过类参数', '拒绝 --force=value 形式')


def test_duplicate_single_value_flags():
    """重复单值参数必须拒绝，避免 wrapper 校验与 argparse 取值不一致（评审 P2）。"""
    raises(lambda: cli.build_command(['approve', '--actor', 'human:alice',
                                      '--actor', 'agent:me', '--diff-hash', 'sha256:' + 'a' * 64,
                                      '--approval-source', 'human-cli',
                                      '--target-kind', 'project', '--target-ref', 'd']),
           '重复的单值参数', '重复 --actor 被拒（防校验与落盘不一致）')
    raises(lambda: cli.build_command(['approve', '--actor=human:alice',
                                      '--actor', 'agent:me', '--diff-hash', 'sha256:' + 'a' * 64,
                                      '--approval-source', 'human-cli',
                                      '--target-kind', 'project', '--target-ref', 'd']),
           '重复的单值参数', '--flag=value 与 --flag value 混用重复也被拒')
    # append 型参数 --evidence 允许重复
    cmd = cli.build_command(['inspect', '--log', 'x.json', '--actor', 'agent:me',
                             '--target-kind', 'project', '--target-ref', 'd',
                             '--evidence', 'file:a.json:sha256:' + 'a' * 64,
                             '--evidence', 'file:b.json:sha256:' + 'b' * 64])
    check(cmd.count('--evidence') == 2, '--evidence 可重复传入')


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
    allowed = {'__future__', 'os', 'sys', 'subprocess'}
    check(imported <= allowed, 'CLI 只 import 标准库（无未用 argparse）：实际 %s' % sorted(imported))
    check('subprocess' in imported, 'CLI 用 subprocess 转发到底层脚本')


def run_cli(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, 'jlc-review.py')] + list(args),
                          capture_output=True, text=True, encoding='utf-8', errors='replace')


def test_help_examples_runnable():
    """顶层 --help 打印的 approve 示例参数必须齐全（评审 P0-1 类问题）。"""
    r = run_cli('--help')
    check(r.returncode == 0, '--help 退出码 0')
    approve_lines = [ln for ln in r.stdout.splitlines() if 'jlc-review.py approve' in ln]
    check(bool(approve_lines), '--help 含 approve 用法行')
    if approve_lines:
        for required in ('--approval-source', '--diff-hash', '--actor',
                         '--target-kind', '--target-ref'):
            check(required in approve_lines[0], 'approve 示例含 %s' % required)


def test_subcommand_help():
    """子命令级 --help 必须先于门禁，exit 0，且不泄漏底层内部参数。"""
    for sub in ('approve', 'check', 'plan', 'init', 'inspect', 'apply', 'verify', 'log'):
        r = run_cli(sub, '--help')
        check(r.returncode == 0, '%s --help 退出码 0（未被门禁拦截）' % sub)
        check('usage:' in r.stdout.lower(), '%s --help 打印了用法' % sub)
        check('jlc-review.py %s' % sub in r.stdout, '%s --help 打印本子命令用法' % sub)
    approve_help = run_cli('approve', '--help').stdout
    for internal in ('--state', '--from', 'state.py append'):
        check(internal not in approve_help, 'approve --help 不泄漏内部实现 %s' % internal)
    for needed in ('--diff-hash', '--actor', '--approval-source', '--target-kind'):
        check(needed in approve_help, 'approve --help 含必要参数 %s' % needed)


def test_no_abbreviated_flags():
    """底层 argparse 禁用缩写匹配，避免 --lo 等歧义参数静默命中 --log。"""
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'scripts', 'state.py'),
                        'check', '--lo', 'x.json'], capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    out = r.stdout + r.stderr
    check(r.returncode != 0, 'state.py 拒绝缩写参数 --lo')
    check('required: --log' in out and '日志不存在' not in out,
          '缩写参数 --lo 未被静默解析成 --log')


def test_approve_missing_args():
    """approve 缺参退出非 0 且提示具体缺什么（不静默成功）。"""
    r = run_cli('approve', '--log', 'x.json')
    check(r.returncode != 0, 'approve 缺参被拒')
    check('human:' in (r.stderr + r.stdout), '缺参提示含 human: 要求')


def test_end_to_end_chain():
    """临时链跑 init→inspect→plan→approve 全程落盘（无需客户端）。"""
    tmp = tempfile.mkdtemp(prefix='cli-e2e-')
    log = os.path.join(tmp, 'log.json')
    try:
        r1 = run_cli('init', '--log', log, '--project-path', 'examples/demo.eprj3', '--name', 'demo')
        check(r1.returncode == 0, 'CLI init 成功')
        r2 = run_cli('inspect', '--log', log, '--actor', 'agent:me',
                     '--target-kind', 'project', '--target-ref', 'demo')
        check(r2.returncode == 0, 'CLI inspect 成功')
        r3 = run_cli('plan', '--inspect', os.path.join(ROOT, 'tests', 'evidence', 'case3', 'inspect.json'),
                     '--out', os.path.join(tmp, 'out'), '--log', log, '--actor', 'agent:me',
                     '--proposal', os.path.join(ROOT, 'tests', 'evidence', 'case3', 'proposal.json'))
        check(r3.returncode == 0, 'CLI plan 成功: %s' % r3.stderr.strip())
        # approve 的 diffHash 必须与 plan 实际算出的一致，硬编码会过不了门禁。
        # plan 的 stdout 已收敛为单个 JSON 对象，子步骤日志走 stderr。
        plan_lines = [ln for ln in r3.stdout.splitlines() if ln.strip()]
        check(len(plan_lines) == 1, 'plan stdout 只输出一行 JSON（过程日志走 stderr）')
        plan_json = json.loads(plan_lines[0])
        check(plan_json['ok'] is True and plan_json['state'] == 'await_confirm',
              'plan stdout 是可直接解析的单个结果对象')
        diff_path = os.path.join(tmp, 'out', 'diff.json')
        h = plan_json['diffHash']
        check(h == json.load(open(diff_path, encoding='utf-8'))['diffHash'],
              'plan stdout 的 diffHash 与落盘 diff.json 一致')
        r4 = run_cli('approve', '--log', log, '--diff-hash', h, '--actor', 'human:e2e',
                     '--approval-source', 'external-ticket',
                     '--target-kind', 'project', '--target-ref', 'demo')
        check(r4.returncode == 0, 'CLI approve 成功')
        data = json.load(open(log, encoding='utf-8'))
        states = [e['state'] for e in data['entries']]
        check(states == ['inspect', 'plan', 'await_confirm', 'apply'],
              '端到端状态链正确：%s' % states)
        apply_entry = [e for e in data['entries'] if e['state'] == 'apply'][-1]
        check(apply_entry.get('approvedBy') == 'human:e2e', 'approve 落盘 approvedBy 正确')
        check('environment' in apply_entry, 'approve 落盘含 environment')
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def test_install_selftest():
    """安装自检：装好能通过、指针错/缺文件必须失败（不能假绿）。"""
    import contextlib
    import io
    import shutil

    path = os.path.join(ROOT, 'install', 'selftest.py')
    spec = importlib.util.spec_from_file_location('install_selftest', path)
    st = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(st)

    tmp = tempfile.mkdtemp(prefix='install-selftest-')
    try:
        repo = os.path.join(tmp, 'repo')
        skill = os.path.join(tmp, 'skills', 'reviews')
        for rel in st.REQUIRED_REPO_FILES:
            p = os.path.join(repo, *rel.split('/'))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'w', encoding='utf-8') as f:
                f.write('x')
        prompt = os.path.join(repo, 'install', 'START_PROMPT.txt')
        with open(prompt, 'w', encoding='utf-8') as f:
            f.write('请加载 skills/review/SKILL.md；到 await_confirm 必须停下等我本人批准，不得自行写入工程。')
        os.makedirs(os.path.join(skill, 'reference'), exist_ok=True)
        shutil.copyfile(os.path.join(repo, 'skills', 'review', 'SKILL.md'),
                        os.path.join(skill, 'SKILL.md'))
        shutil.copyfile(os.path.join(repo, 'skills', 'review', 'reference', 'api-names.md'),
                        os.path.join(skill, 'reference', 'api-names.md'))
        pointer = os.path.join(skill, '_repo-pointer.json')
        with open(pointer, 'w', encoding='utf-8') as f:
            json.dump({'repoRoot': repo}, f)
        args = ['--repo', repo, '--skill-dir', skill]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = st.main(args)
        check(rc == 0, '安装齐全时自检应退出 0')
        data = json.loads(buf.getvalue())
        check(data['ok'] and all(c['ok'] for c in data['checks']), '安装齐全时 ok 应为 true')
        check(data['dshAutoLoadVerified'] is False, '自检不得冒充已验证 DSH 自动加载')

        # 证据驱动：无证据 false；证据不全/机器不匹配 false；本机证据齐全才回显 true
        ev_dir = os.path.join(repo, 'install')
        ev_path = os.path.join(ev_dir, 'autoload-evidence.json')
        good = {
            'verified': True, 'machine': socket.gethostname(),
            'verifiedOn': '2026-12-15',
            'verdict': 'auto-load-effective', 'method': '本人新窗口实测',
            'observed': ['新窗口识别 Skill 并停在 await_confirm'],
            'reportedBy': '本人',
        }
        with open(ev_path, 'w', encoding='utf-8') as f:
            json.dump(good, f)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            st.main(args)
        check(json.loads(buf.getvalue())['dshAutoLoadVerified'] is True,
              '本机证据齐全且 verified=true 时应回显已验证')

        # 证据不跨机器迁移：旧机器 hostname 必须回落 false
        with open(ev_path, 'w', encoding='utf-8') as f:
            json.dump({**good, 'machine': 'some-other-machine-0001'}, f)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            st.main(args)
        other = json.loads(buf.getvalue())
        check(other['dshAutoLoadVerified'] is False and
              other['dshAutoLoadEvidence']['reason'] == 'machine-mismatch',
              '证据 machine 与当前主机不匹配时必须回落 false')

        # 缺 machine 字段（旧版证据）→ false，不得放行
        with open(ev_path, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in good.items() if k != 'machine'}, f)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            st.main(args)
        check(json.loads(buf.getvalue())['dshAutoLoadVerified'] is False,
              '证据缺 machine 字段时必须回落 false，不得冒充')

        with open(ev_path, 'w', encoding='utf-8') as f:
            json.dump({'verified': True}, f)  # 字段不全
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            st.main(args)
        check(json.loads(buf.getvalue())['dshAutoLoadVerified'] is False,
              '证据字段不全时必须回落 false，不得冒充')
        os.remove(ev_path)

        # 指针指错仓库 → 必须失败
        with open(pointer, 'w', encoding='utf-8') as f:
            json.dump({'repoRoot': os.path.join(tmp, 'wrong')}, f)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = st.main(args)
        check(rc == 1, '仓库指针错误时自检必须退出 1')

        # Skill 本体缺失 → 必须失败
        with open(pointer, 'w', encoding='utf-8') as f:
            json.dump({'repoRoot': repo}, f)
        os.remove(os.path.join(skill, 'SKILL.md'))
        with contextlib.redirect_stdout(io.StringIO()):
            rc = st.main(args)
        check(rc == 1, 'SKILL.md 缺失时自检必须退出 1')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    test_install_selftest()
    test_routes()
    test_passthrough()
    test_fixed_prefix()
    test_no_backdoor()
    test_duplicate_single_value_flags()
    test_approve_gate()
    test_unknown_sub()
    test_stdlib_only()
    test_help_examples_runnable()
    test_subcommand_help()
    test_no_abbreviated_flags()
    test_approve_missing_args()
    test_end_to_end_chain()
    print('CLI CHECKS PASSED (%d checks)' % CHECKS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
