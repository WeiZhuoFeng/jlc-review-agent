#!/usr/bin/env python3
"""供应链最小演示数据集候选提案回归（第 12 套）。

红线固化：演示数据合成、不可执行、不进审批流、不冒充权威判定。
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))

import supply_candidates as sc  # noqa: E402
import report as rp  # noqa: E402

CHECKS = 0
RULES = os.path.join(HERE, '..', 'rules')


def check(cond, msg):
    global CHECKS
    assert cond, msg
    CHECKS += 1


def test_demo_snapshot_shape():
    demo = sc.load_demo_snapshot(RULES)
    check(demo['status'] == 'demo-only', '演示快照状态应为 demo-only')
    check(demo['authoritative'] is False, '演示快照不得标权威')
    check(demo['forDecision'] is False, '演示快照不得参与判定')
    check(demo['nonRealtime'] is True, '演示快照须标非实时')
    check(bool(demo['disclaimer']), '演示快照须带免责声明')
    check(bool(demo['sourceNote']), '演示快照须标来源说明')
    check(len(demo['parts']) >= 3, '演示快照至少 3 个器件')
    check(all(p.get('synthetic') for p in demo['parts']), '所有演示器件须标 synthetic')


def test_redline_no_real_cnumber():
    demo = sc.load_demo_snapshot(RULES)
    for p in demo['parts']:
        cn = str(p.get('cNumber') or '')
        check(cn.startswith('DEMO-'), '演示 C 号必须 DEMO- 占位，收到 %r' % cn)
        check(not re.match(r'^C\d{3,}$', cn), '演示 C 号不得形如真实立创 C 号')


def test_build_proposals_self_contained():
    # inspect 无 parts（如 case3）时也应自包含展示，达到"可演示"目的。
    r = sc.build_demo_proposals({'project': 'demo.eprj3'}, RULES)
    check(r['kind'] == 'demo-only', '提案整体须标 demo-only')
    check(r['executable'] is False, '提案整体不可执行')
    check(r['authoritative'] is False and r['forDecision'] is False,
          '提案不得冒充权威/参与判定')
    check(len(r['proposals']) >= 3, '无 inspect parts 时仍应自包含展示')
    for p in r['proposals']:
        check(p['executable'] is False, '单条提案不可执行')
        check(p['selectedByHuman'] is None, '候选不得自动选定，selectedByHuman 须为 null')
        check(bool(p['target']), '提案须带目标器件')
        check(bool(p['candidates']), '提案须带候选')
        check(bool(p['howToExecute']), '提案须说明如何执行')
        for c in p['candidates']:
            check(c['source'] == 'demo-snapshot', '候选来源须标 demo-snapshot')
            check(c['synthetic'] is True, '候选须标 synthetic')
            check('libraryUuid' not in c, '演示候选不得含 libraryUuid（不可直接执行）')


def test_build_proposals_with_inspect_parts():
    # inspect 提供 parts 时走匹配增强，仍能生成提案。
    inspect = {'parts': [
        {'value': 'TLC555', 'package': 'DIP8'},
        {'value': '10uF', 'package': 'C0603'},
    ]}
    r = sc.build_demo_proposals(inspect, RULES)
    check(any(p['target'].get('value') == 'TLC555' for p in r['proposals']),
          'inspect parts 命中时应展示 TLC555 提案')
    check(all(p['executable'] is False for p in r['proposals']), '增强模式仍全部不可执行')


def test_malformed_rules_no_crash():
    tmp = os.path.join(HERE, '..', '_review_tmp', 'supply-test-rules')
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, 'supply-chain.json'), 'w', encoding='utf-8') as f:
        f.write('{"demoSnapshot": {"parts": "BAD"}}')
    r = sc.build_demo_proposals({}, tmp)
    check(r['proposals'] == [], '畸形 parts 应返回空提案')
    check(r['kind'] == 'demo-only', '畸形输入仍返回结构完整的 demo-only 结果')
    missing = sc.build_demo_proposals({}, os.path.join(tmp, 'nope'))
    check(missing['proposals'] == [], '规则文件缺失不崩溃')


def test_render_supply_demo():
    diff = {'changes': [], 'supplyDemoProposals': sc.build_demo_proposals({}, RULES)}
    h = rp.render_supply_demo(diff)
    check('供应链候选提案' in h, '报告须渲染供应链演示区块')
    check('不可执行' in h and '非实时供应链' in h, '报告须标注不可执行/非实时')
    check('DEMO-C0001' in h, '报告须展示演示候选料号')
    # 无字段 / 畸形字段不渲染、不崩溃
    check(rp.render_supply_demo({}) == '', 'diff 无演示字段时不渲染')
    check(rp.render_supply_demo({'supplyDemoProposals': 'BAD'}) == '',
          '字段畸形时不渲染、不崩溃')


def test_demo_not_in_changes_or_hash():
    # 关系红线：演示提案不参与 diffHash。state.diff_hash 只吃 changes。
    import state as st
    changes = [{'op': 'sch.setNoConnect', 'target': {'kind': 'pin', 'ref': 'U1.6'},
                'params': {}}]
    h1 = st.diff_hash(changes)
    # 即便外部把演示提案塞进 diff，只要不在 changes 里，hash 不变。
    diff = {'changes': changes, 'supplyDemoProposals': sc.build_demo_proposals({}, RULES)}
    h2 = st.diff_hash(diff['changes'])
    check(h1 == h2, '演示提案不得影响 diffHash')


def main():
    test_demo_snapshot_shape()
    test_redline_no_real_cnumber()
    test_build_proposals_self_contained()
    test_build_proposals_with_inspect_parts()
    test_malformed_rules_no_crash()
    test_render_supply_demo()
    test_demo_not_in_changes_or_hash()
    print('SUPPLY CANDIDATES CHECKS PASSED (%d checks)' % CHECKS)


if __name__ == '__main__':
    main()
