"""结构断言：校验 .review/decision-log.schema.json 的关键约定。

用法（仓库根目录）：
    python tests/schema_checks.py .review/decision-log.schema.json
"""
import json
import sys

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def main(path):
    d = json.load(open(path, encoding='utf-8'))

    # --- 顶层 ---
    check(d['$schema'].endswith('draft-07/schema#'), 'draft-07')
    check(d['additionalProperties'] is False, 'top-level must be strict')
    check(set(d['required']) == {'schemaVersion', 'project', 'entries'}, 'top required')

    # --- 状态矩阵 ---
    m = d['x-stateTransitions']['matrix']
    expect = {'null', 'inspect', 'plan', 'await_confirm', 'apply', 'verify', 'rejected', 'aborted'}
    check(set(m) == expect, ('matrix keys', set(m) ^ expect))
    check(m['await_confirm'] == ['apply', 'rejected', 'aborted'], 'gate')
    check(m['apply'] == ['verify', 'aborted'], 'apply only to verify')
    check(m['rejected'] == ['plan', 'aborted'], 'rejected must return to plan')
    check(m['aborted'] == [], 'terminal')
    check('scripts/state.py' in json.dumps(d['x-stateTransitions']), 'transition owner')

    # --- entry 必填字段 ---
    e = d['definitions']['entry']
    check(e['additionalProperties'] is False, 'entry strict')
    for k in ('seq', 'id', 'ts', 'state', 'fromState', 'actor', 'target',
              'evidence', 'entryHash', 'prevHash'):
        check(k in e['required'], ('missing required', k))

    # --- 哈希链 ---
    eh = e['properties']['entryHash']
    ph = e['properties']['prevHash']
    check(eh['pattern'] == '^[0-9a-f]{64}$', 'entryHash must be sha256 hex')
    check(ph['pattern'] == '^[0-9a-f]{64}$', 'prevHash must be sha256 hex')
    check('null' in ph['type'], 'first entry prevHash may be null')
    check('哈希链' in d['x-appendOnly']['rule'], 'append-only must mention hash chain')
    check('state.py' in d['x-appendOnly']['enforcement'], 'chain enforcement owner')

    # --- 时间与路径 ---
    ts = e['properties']['ts']
    check(ts['format'] == 'date-time' and 'Z|' in ts['pattern'], 'ts must carry timezone')
    pp = d['properties']['project']['properties']['path']
    check('(?!/)' in pp['pattern'] and '(?![A-Za-z]:)' in pp['pattern'], 'path must be relative')

    # --- 证据种类 ---
    kinds = e['properties']['evidence']['items']['properties']['kind']['enum']
    check('local-drc-advisory' in kinds and 'client-drc' in kinds, 'evidence kinds')

    # --- apply 门禁 ---
    cond = e['allOf'][0]
    check(cond['if']['properties']['state']['const'] == 'apply', 'apply conditional')
    check(set(cond['then']['required']) == {'approvedBy', 'approvalSource', 'diffHash'},
          'apply must be approved + bound')

    # --- 本轮 schema 变更（第三轮评审 P2-7：schema_checks 原未覆盖这些字段） ---
    ic = e['properties']['id']
    check(ic['pattern'] == '^[A-Za-z0-9_-]{3,32}$',
          'id 正则须允许 state.py 生成的 e001（4 位），不得回到 {6,32}')
    env = e['properties']['environment']
    check(set(env['required']) == {'tty', 'hostname', 'pid', 'python'},
          'environment.required 只约束 4 个稳定字段，时间语义字段可选（兼容旧日志 tsMonotonic）')
    check('number' in env['properties']['tsSkewSec']['type'],
          'tsSkewSec 必须是 number（时间偏移秒数）')
    check('tsMonotonic' in env['properties'],
          'tsMonotonic 作为 deprecated 可选字段保留，旧版日志不被 additionalProperties 拒绝')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('usage: python tests/schema_checks.py <schema.json>')
        raise SystemExit(2)
    main(sys.argv[1])
    print('STRUCTURAL CHECKS PASSED (%d checks)' % CHECKS)
