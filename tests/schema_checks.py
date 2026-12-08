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


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('usage: python tests/schema_checks.py <schema.json>')
        raise SystemExit(2)
    main(sys.argv[1])
    print('STRUCTURAL CHECKS PASSED (%d checks)' % CHECKS)
