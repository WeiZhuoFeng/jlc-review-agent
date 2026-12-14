"""证据引用门禁回归：无引用 finding 降级、不进审批流。

用法（仓库根目录）：python tests/evidence_gate_checks.py
纯标准库、纯本地、不碰工程、不调客户端。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
import evidence_gate as eg  # noqa: E402
import plan  # noqa: E402
import check_project as cp  # noqa: E402

PY = sys.executable
PASS = 0


def check(cond, msg):
    global PASS
    assert cond, msg
    PASS += 1


def test_reference_detection():
    """引用字段 truthy 才算数；空值/非 dict 不算。"""
    check(eg.has_reference({'file': 'a.csv'}) is True, 'file 引用应通过')
    check(eg.has_reference({'evidence_ref': {'kind': 'file', 'value': 'x'}}) is True,
          'evidence_ref 引用应通过')
    check(eg.has_reference({'net': 'VBAT', 'pin': 'U1.6'}) is True, 'net/pin 引用应通过')
    check(eg.has_reference({'file': ''}) is False, '空 file 不算引用')
    check(eg.has_reference({'file': None, 'net': []}) is False, 'None/空列表不算引用')
    check(eg.has_reference('not-a-dict') is False, '非 dict 不算引用')
    check(eg.has_reference({}) is False, '空 dict 不算引用')


def test_gate_finding_downgrade():
    """无引用条目降为 open_question + info，有引用原样保留。"""
    ok = eg.gate_finding({'file': 'bad.csv', 'issue': 'extension-mismatch',
                          'severity': 'high'}, 'deliverables.findings')
    check(ok['disposition'] == 'supported', '有引用应 supported')
    check(ok['severity'] == 'high', '有引用应保留原 severity')
    bad = eg.gate_finding({'issue': 'extension-mismatch', 'severity': 'high'},
                          'deliverables.findings')
    check(bad['disposition'] == 'downgraded', '无引用应 downgraded')
    check(bad['severity'] == 'info', '无引用 severity 应降为 info')
    check(bad['reason'], '降级应给出原因')
    weird = eg.gate_finding('plain string', 'deliverables.findings')
    check(weird['disposition'] == 'downgraded', '非 dict finding 应降级不崩溃')


def test_audit_inspect():
    """audit 扫 deliverables.findings，统计降级数。"""
    inspect = {'deliverables': {'findings': [
        {'file': 'a.csv', 'issue': 'extension-mismatch'},
        {'issue': 'extension-mismatch'},
    ]}}
    rep = eg.audit(inspect)
    check(rep['stage'] == 'evidence-gate', '报告 stage 标识')
    check(rep['checked'] == 2, '应检查 2 条')
    check(rep['downgradedCount'] == 1, '应降级 1 条')
    check(rep['status'] == 'downgraded', '有降级时状态为 downgraded')
    clean = eg.audit({'deliverables': {'findings': [{'file': 'b.csv'}]}})
    check(clean['status'] == 'passed', '全有引用时 passed')
    empty = eg.audit({})
    check(empty['status'] == 'passed' and empty['checked'] == 0, '空输入不误报')


def test_plan_gate_blocks_no_reference():
    """plan 派生 change 时，无引用 deliverables finding 不得进审批流。"""
    inspect = {'deliverables': {'findings': [
        {'file': 'exports/bom.csv', 'issue': 'extension-mismatch', 'severity': 'high'},
        {'issue': 'extension-mismatch', 'severity': 'high'},
    ]}}
    changes = plan.build_changes(inspect, None)
    refs = [c.get('target', {}).get('ref') for c in changes]
    check('exports/bom.csv' in refs, '有 file 引用的 finding 应派生 change')
    check(sum(1 for c in changes if c.get('op') == 'deliverable.rename') == 1,
          '无引用 finding 不得派生 change（只应有 1 条 rename）')


def test_collect_deliverables_emits_evidence_ref():
    """check_project 产出 finding 应自带 evidence_ref（显式引用字段）。"""
    tmp = tempfile.mkdtemp(prefix='eg-fixture-')
    try:
        # 造一个"内容是 zip 但扩展名 .csv"的文件
        with open(os.path.join(tmp, 'fake.csv'), 'wb') as f:
            f.write(b'PK\x03\x04rest')
        with open(os.path.join(tmp, 'ok.txt'), 'w', encoding='utf-8') as f:
            f.write('plain')
        res = cp.collect_deliverables(tmp)
        check(len(res['findings']) == 1, '应有 1 条扩展名不符 finding')
        f0 = res['findings'][0]
        check(f0.get('evidence_ref', {}).get('kind') == 'file', '应带 evidence_ref.kind=file')
        check(f0.get('evidence_ref', {}).get('value') == 'fake.csv', 'evidence_ref 应指向文件名')
        rep = eg.audit({'deliverables': res})
        check(rep['downgradedCount'] == 0, '带 evidence_ref 的 finding 不应被降级')
    finally:
        for name in os.listdir(tmp):
            os.remove(os.path.join(tmp, name))
        os.rmdir(tmp)


def test_cli_end_to_end():
    """CLI 端到端：报告落盘、sha 可核对、退出码 0。"""
    tmp = tempfile.mkdtemp(prefix='eg-cli-')
    try:
        inspect_path = os.path.join(tmp, 'inspect.json')
        out_path = os.path.join(tmp, 'gate.json')
        json.dump({'deliverables': {'findings': [
            {'file': 'a.csv', 'issue': 'extension-mismatch'},
            {'issue': 'extension-mismatch'},
        ]}}, open(inspect_path, 'w', encoding='utf-8'))
        script = os.path.join(HERE, '..', 'scripts', 'evidence_gate.py')
        r = subprocess.run([PY, script, '--inspect', inspect_path, '--out', out_path],
                           capture_output=True, text=True, encoding='utf-8', errors='replace')
        check(r.returncode == 0, 'CLI 应成功退出')
        data = json.load(open(out_path, encoding='utf-8'))
        check(data['downgradedCount'] == 1, 'CLI 报告应含 1 条降级')
        check('downgraded' in r.stdout, 'CLI stdout 应含状态')
    finally:
        for name in os.listdir(tmp):
            os.remove(os.path.join(tmp, name))
        os.rmdir(tmp)


def main():
    test_reference_detection()
    test_gate_finding_downgrade()
    test_audit_inspect()
    test_plan_gate_blocks_no_reference()
    test_collect_deliverables_emits_evidence_ref()
    test_cli_end_to_end()
    print('EVIDENCE-GATE CHECKS PASSED (%d cases)' % PASS)


if __name__ == '__main__':
    main()
