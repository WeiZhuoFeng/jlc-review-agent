"""state.py 行为验证：正例走通、反例必须被拒绝。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

PY = sys.executable
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, '..', 'scripts', 'state.py')
SCHEMA = os.path.join(HERE, '..', '.review', 'decision-log.schema.json')

PASS = 0


def run(*args):
    # 固定 encoding + errors：用户环境若设 PYTHONIOENCODING=gbk 等，默认 text=True
    # 会按本地编码解码子进程输出而抛 UnicodeDecodeError，导致断言误判。
    return subprocess.run([PY, STATE] + list(args), capture_output=True, text=True,
                          encoding='utf-8', errors='replace')


def expect_ok(label, *args):
    global PASS
    r = run(*args)
    assert r.returncode == 0, '%s 期望成功，实际 %d\n%s%s' % (label, r.returncode, r.stdout, r.stderr)
    PASS += 1
    return r


def expect_fail(label, *args):
    global PASS
    r = run(*args)
    assert r.returncode != 0, '%s 期望被拒绝，实际成功\n%s' % (label, r.stdout)
    PASS += 1
    return r


def main():
    tmp = tempfile.mkdtemp(prefix='state-test-')
    log = os.path.join(tmp, 'decision-log.json')
    try:
        expect_ok('init', 'init', '--log', log, '--project-path',
                  'examples/demo.eprj3', '--name', 'demo')
        expect_ok('inspect', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'inspect', '--from', 'null', '--actor', 'agent:test',
                  '--target-kind', 'project', '--target-ref', 'demo.eprj3')
        expect_ok('plan', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'plan', '--from', 'inspect', '--actor', 'agent:test',
                  '--target-kind', 'pin', '--target-ref', 'U1.6')
        expect_ok('await_confirm', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'await_confirm', '--from', 'plan', '--actor', 'agent:test',
                  '--target-kind', 'pin', '--target-ref', 'U1.6',
                  '--diff-hash', 'sha256:' + 'a' * 64)

        # 反例 1：apply 缺批准
        expect_fail('apply-no-approval', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6',
                    '--diff-hash', 'sha256:' + 'a' * 64)

        # 反例 2：apply 的 diffHash 与 await_confirm 不一致
        expect_fail('apply-wrong-diff', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6',
                    '--diff-hash', 'sha256:' + 'b' * 64,
                    '--approved-by', 'human:tester', '--approval-source', 'human-cli')

        # 正例：带批准且 diffHash 一致
        expect_ok('apply', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                  '--target-kind', 'pin', '--target-ref', 'U1.6',
                  '--diff-hash', 'sha256:' + 'a' * 64,
                  '--approved-by', 'human:tester', '--approval-source', 'human-cli')
        expect_ok('verify', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'verify', '--from', 'apply', '--actor', 'agent:test',
                  '--target-kind', 'pin', '--target-ref', 'U1.6')

        # 反例 3：非法状态转换（verify -> apply 不允许）
        expect_fail('illegal-transition', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'verify', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6')

        expect_ok('check-clean', 'check', '--log', log, '--schema', SCHEMA)

        # 反例 4：篡改历史条目内容，哈希链必须报错
        data = json.load(open(log, encoding='utf-8'))
        data['entries'][1]['actor'] = 'agent:tampered'
        json.dump(data, open(log + '.tampered', 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=2)
        expect_fail('tamper', 'check', '--log', log + '.tampered', '--schema', SCHEMA)

        # 反例 5：删除中间条目，seq 连续性必须报错
        data = json.load(open(log, encoding='utf-8'))
        del data['entries'][2]
        json.dump(data, open(log + '.deleted', 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=2)
        expect_fail('deleted-entry', 'check', '--log', log + '.deleted', '--schema', SCHEMA)

        print('STATE CHECKS PASSED (%d cases)' % PASS)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
