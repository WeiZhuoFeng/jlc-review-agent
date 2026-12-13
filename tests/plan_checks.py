"""回归断言：plan 执行能力标注 + 报告分区展示。

用法（仓库根目录）：
    python tests/plan_checks.py

纯本地用例，不启动客户端，锁：
  - build_changes 给每条变更打 execution/autoExecutable/executionNote
  - 9 个白名单 op 全部登记，auto 7 个（含 12-14 解锁的三个 PCB op），其余降级为 advisory/manual-only
  - 未知 op 保守降级为不可自动（不会谎称可改）
  - 报告 render_changes 分区展示「可自动修复」与「需手动」，并对旧 diff 向后兼容
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, 'scripts')
sys.path.insert(0, SCRIPTS)
import plan  # noqa: E402


def load_report():
    spec = importlib.util.spec_from_file_location('report_mod', os.path.join(SCRIPTS, 'report.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


report = load_report()
CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def test_annotate():
    proposal = {'changes': [
        {'op': 'sch.setNoConnect', 'target': {'kind': 'pin', 'ref': 'U1.6'}, 'params': {}, 'rationale': 'r'},
        {'op': 'pcb.silkAvoid', 'target': {'kind': 'pad', 'ref': 'R1.1'}, 'params': {}, 'rationale': 'r'},
        {'op': 'sch.addDecap', 'target': {'kind': 'part', 'ref': 'U2'}, 'params': {}, 'rationale': 'r'},
    ]}
    changes = plan.build_changes({}, proposal)
    by_op = {c['op']: c for c in changes}
    check(by_op['sch.setNoConnect']['execution'] == 'auto', 'setNoConnect 标 auto')
    check(by_op['sch.setNoConnect']['autoExecutable'] is True, 'setNoConnect autoExecutable=true')
    check(by_op['pcb.silkAvoid']['execution'] == 'auto', 'silkAvoid 解锁后标 auto')
    check(by_op['pcb.silkAvoid']['autoExecutable'] is True, 'silkAvoid autoExecutable=true')
    check('复检' in by_op['pcb.silkAvoid']['executionNote'],
          'silkAvoid 说明写明以 pcb_silk 复检为准')
    check(by_op['sch.addDecap']['execution'] == 'advisory', 'addDecap 标 advisory')
    decap = by_op['sch.addDecap']
    check(isinstance(decap.get('manualSteps'), list) and len(decap['manualSteps']) == 4,
          'addDecap 默认附 4 步安全手动清单')
    check('Unique ID' in decap.get('whyNotAuto', ''), 'addDecap 写明不自动执行原因')
    custom = plan.build_changes({}, {'changes': [{
        'op': 'sch.addDecap', 'target': {'kind': 'part', 'ref': 'U3'},
        'params': {}, 'manualSteps': ['自定义步骤一', '自定义步骤二'],
        'whyNotAuto': '自定义原因',
    }]})[0]
    check(custom['manualSteps'] == ['自定义步骤一', '自定义步骤二'],
          '提案自带手动清单时应被保留')
    h = report.render_changes([decap])
    check('手动清单' in h and '不自动执行原因' in h, '报告展示手动清单与原因')
    check('Unique ID' in h, '报告展示 Unique ID 关联风险')
    for c in changes:
        check(c.get('executionNote'), '%s 有向用户说明' % c['op'])


def test_all_ops_registered():
    expected = set(plan.OPS) | {'deliverable.rename'}
    check(expected <= set(plan.EXECUTION), '所有 plan OPS + deliverable.rename 都在 EXECUTION 登记')
    auto_ops = {op for op, v in plan.EXECUTION.items() if v[1] is True}
    check(auto_ops == {'sch.setNoConnect', 'sch.replacePart', 'pcb.importChanges',
                       'deliverable.rename', 'pcb.silkAvoid', 'pcb.edgeFit', 'pcb.keepout'},
          '7 个 op 可自动（含 12-14 解锁的三个 PCB op）：%s' % sorted(auto_ops))
    # auto 声明必须与 apply 白名单真实实装一致：防止只改标注不改执行链路的假解锁
    import apply
    for op in sorted(auto_ops):
        check(op in apply.ALLOWED_OPS, '%s 标 auto 且已在 apply 白名单' % op)
        check('_not_implemented' not in apply.ALLOWED_OPS[op].__qualname__,
              '%s 的 handler 不是占位实现' % op)


def test_unknown_conservative():
    proposal = {'changes': [
        {'op': 'mystery.futureOp', 'target': {'kind': 'project', 'ref': 'x'}, 'params': {}},
    ]}
    # plan.build_changes 会先校验 OPS 白名单，未知 op 会 SystemExit；
    # 这里直接测 annotate_execution 的保守降级。
    out = plan.annotate_execution([{'op': 'mystery.futureOp'}])
    check(out[0]['execution'] == 'manual-only', '未登记 op 降级为 manual-only')
    check(out[0]['autoExecutable'] is False, '未登记 op 不可自动')


def test_report_partition():
    changes = [
        {'op': 'sch.setNoConnect', 'execution': 'auto', 'target': {'kind': 'pin', 'ref': 'U1.6'}},
        {'op': 'sch.fixNetLabel', 'execution': 'manual-only', 'autoExecutable': False,
         'rationale': '需手动改网络标签', 'target': {'kind': 'net', 'ref': 'VCC'}},
    ]
    html = report.render_changes(changes)
    check('可自动修复' in html, '报告含"可自动修复"分区')
    check('需手动操作' in html, '报告含"需手动操作"分区')
    check('badge ok' in html and 'badge warn' in html, '两种徽章都渲染')
    check('需手动改网络标签' in html, '报告显示改版理由（rationale）')
    check('当前不可自动执行' in html, 'manual-only 行显示权威执行能力说明（不读 diff 的 executionNote）')


def test_report_backcompat():
    # 旧 diff 无 execution 字段：按 op 名推断，不崩、不谎称可自动
    changes = [
        {'op': 'sch.setNoConnect', 'target': {'kind': 'pin', 'ref': 'U1.6'}},
        {'op': 'pcb.edgeFit', 'target': {'kind': 'pad', 'ref': 'R1.1'}},
    ]
    html = report.render_changes(changes)
    check(report._execution_of(changes[0]) == 'auto', '旧 diff setNoConnect 推断 auto')
    check(report._execution_of(changes[1]) == 'auto', '旧 diff edgeFit 解锁后推断 auto')
    check('可自动修复' in html, '旧 diff 也分区展示')


def test_report_anti_forgery():
    """diff 里的 execution/executionNote 被篡改时，报告按 op 权威复算，不盲信（评审 P2）。"""
    # 主体改用仍为 manual-only 的 fixNetLabel（silkAvoid 已解锁为 auto，
    # 继续用它测「伪造成 auto」会变成恒真断言，失去判别力）。
    forged = [{'op': 'sch.fixNetLabel', 'execution': 'auto', 'autoExecutable': True,
               'executionNote': '已实测可自动落盘（伪造文本）',
               'target': {'kind': 'net', 'ref': 'VCC'}}]
    check(report._execution_of(forged[0]) == 'manual-only',
          '伪造 execution=auto 的 fixNetLabel 仍判 manual-only')
    html = report.render_changes(forged)
    # 说明段本身含"可自动修复"字样，故按数据行断言：该行必须是 warn 徽章
    row = [ln for ln in html.splitlines() if 'sch.fixNetLabel' in ln]
    check(bool(row), '伪造 op 仍在报告中渲染')
    check('badge warn' in row[0] and 'badge ok' not in row[0],
          '伪造字段不会把 manual-only op 渲染成可自动（该行用 warn 徽章）')
    # 只取最后一个 <td>（说明列）断言。不能对整行断言「当前不可自动执行」——
    # 那句话同时出现在徽章 label 里，会变成恒真断言抓不到 reason 被篡改（变异测试发现）。
    reason_cell = row[0].split('<td>')[-1]
    check('已实测可自动落盘' not in reason_cell,
          '伪造的 executionNote 不会出现在说明列（第三轮 P2-4）')
    check('当前不可自动执行' in reason_cell,
          '说明列（非徽章）用权威文案，与 warn 徽章一致')

    # 反向判别：解锁后真是 auto 的 op 被降级伪造，也必须按权威表复算为 auto
    downgraded = [{'op': 'pcb.silkAvoid', 'execution': 'manual-only',
                   'autoExecutable': False,
                   'executionNote': '当前不可自动执行（伪造文本）',
                   'target': {'kind': 'pad', 'ref': 'R1.1'}}]
    check(report._execution_of(downgraded[0]) == 'auto',
          '把已解锁的 silkAvoid 伪造降级为 manual-only 时仍判 auto')
    html2 = report.render_changes(downgraded)
    row2 = [ln for ln in html2.splitlines() if 'pcb.silkAvoid' in ln]
    check(bool(row2), '降级伪造行仍渲染')
    check('badge ok' in row2[0] and 'badge warn' not in row2[0],
          '降级伪造不会把已解锁 op 渲染成需手动')
    reason2 = row2[0].split('<td>')[-1]
    check('经批准后由白名单写入并复验' in reason2,
          '说明列用 auto 权威文案，不读伪造 executionNote')
    check('当前不可自动执行（伪造文本）' not in reason2,
          '降级伪造的 executionNote 不出现在说明列')


def test_report_authoritative_table_matches_plan():
    """report._AUTHORITATIVE_MODE 是第三份能力表，必须与 plan.EXECUTION 对齐（评审 P2-5）。"""
    check(set(report._AUTHORITATIVE_MODE) == set(plan.EXECUTION),
          'report 权威表与 plan.EXECUTION 的 op 集合一致')
    for op, (mode, _auto, _note) in plan.EXECUTION.items():
        check(report._AUTHORITATIVE_MODE.get(op) == mode,
              '%s 的 report 权威 mode 与 plan 一致（%s）' % (op, mode))


def test_execution_matches_apply_allowlist():
    """plan.EXECUTION 与 apply.ALLOWED_OPS 对齐，防两表靠人肉同步漂移（评审 P2）。"""
    import apply as apply_mod
    check(set(plan.EXECUTION) == set(apply_mod.ALLOWED_OPS),
          'EXECUTION 与 ALLOWED_OPS 操作集合一致')


def main():
    test_annotate()
    test_all_ops_registered()
    test_unknown_conservative()
    test_report_partition()
    test_report_backcompat()
    test_report_anti_forgery()
    test_report_authoritative_table_matches_plan()
    test_execution_matches_apply_allowlist()
    print('PLAN CHECKS PASSED (%d checks)' % CHECKS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
