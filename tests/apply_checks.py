"""回归断言：sch.replacePart 的受限 MVP 与 decap 建议。

用法（仓库根目录）：
    python tests/apply_checks.py

这些用例**不需要客户端**，只锁结构与参数校验：
  - replacePart 不再指向 _not_implemented
  - libraryUuid / name 缺失时必须拒绝（agent/LLM 不得自选料号的硬约束）
  - target.ref 必须是器件位号（不能带引脚号）
  - 失败时异常向上抛（由 main 回滚 + aborted），不返回伪造成功
  - decap.analyze 只产出建议，status 恒为 suggest-only

真实落盘验证（需要 lceda-pro）不在本文件内，见 tests/case4.md。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import apply as a  # noqa: E402
import decap  # noqa: E402

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def raises(fn, needle, msg):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        check(needle in str(exc), '%s（实际异常：%s）' % (msg, exc))
        return
    raise AssertionError('%s —— 但函数没有抛异常' % msg)


def test_handler_wired():
    check(a.ALLOWED_OPS.get('sch.replacePart') is a._op_replace_part,
          'sch.replacePart 必须指向真实 handler')
    check(a.ALLOWED_OPS['sch.replacePart'].__name__ == '_op_replace_part',
          'sch.replacePart handler 名必须是 _op_replace_part（原 is not 恒真断言无效）')


def test_require_library_uuid():
    raises(lambda: a._op_replace_part(None, {'target': {'ref': 'R1'}, 'params': {'name': 'X'}}),
           'libraryUuid', '缺 libraryUuid 必须拒绝')
    raises(lambda: a._op_replace_part(None, {'target': {'ref': 'R1'},
                                             'params': {'libraryUuid': '   ', 'name': 'X'}}),
           'libraryUuid', '空白 libraryUuid 必须拒绝')


def test_require_name():
    raises(lambda: a._op_replace_part(None, {'target': {'ref': 'R1'},
                                             'params': {'libraryUuid': 'u-1'}}),
           'name', '缺 name 必须拒绝')
    raises(lambda: a._op_replace_part(None, {'target': {'ref': 'R1'},
                                             'params': {'libraryUuid': 'u-1', 'name': ''}}),
           'name', '空 name 必须拒绝')


def test_ref_must_be_designator():
    raises(lambda: a._op_replace_part(None, {'target': {'ref': 'R1.2'},
                                             'params': {'libraryUuid': 'u-1', 'name': 'X'}}),
           '位号', 'target.ref 带引脚号必须拒绝')
    raises(lambda: a._op_replace_part(None, {'target': {'ref': ''},
                                             'params': {'libraryUuid': 'u-1', 'name': 'X'}}),
           '位号', '空 target.ref 必须拒绝')


def test_no_force_flags():
    """诚信红线：不得新增跳过审批的参数。"""
    forbidden = {'--force', '--yes', '--skip-approve', '--no-verify'}
    src = open(os.path.join(os.path.dirname(os.path.abspath(a.__file__)), 'apply.py'),
               encoding='utf-8').read()
    for flag in forbidden:
        check("add_argument('%s'" % flag not in src, '不得接受 %s 参数' % flag)
        check('add_argument("%s"' % flag not in src, '不得接受 %s 参数' % flag)


def test_decap_is_suggest_only():
    netlist = {'parts': [
        {'designator': 'U1', 'device': 'TLC555', 'pins': {'8': 'VCC', '1': 'GND'}},
        {'designator': 'C1', 'device': '100nF', 'pins': {'1': 'VCC', '2': 'GND'}},
        {'designator': 'U2', 'device': 'LM358', 'pins': {'8': 'VDD_5V', '4': 'GND'}},
    ]}
    out = decap.analyze(netlist)
    check(out['status'] == 'suggest-only', 'status 必须是 suggest-only')
    check(out['findings'], 'U2 的 VDD_5V 缺去耦应被报出')
    hit = [f for f in out['findings'] if f['designator'] == 'U2']
    check(len(hit) == 1 and hit[0]['pinNumber'] == '8', '定位必须是 U2 第 8 脚')
    check(all(f['decision'] == 'suggest-only' for f in out['findings']),
          '每条建议都要标 suggest-only')
    check(not [f for f in out['findings'] if f['designator'] == 'U1'],
          '已去耦的 U1 不得被报出')


def test_decap_ignores_ground():
    netlist = {'parts': [{'designator': 'U1', 'pins': {'1': 'GND', '2': 'AGND'}}]}
    out = decap.analyze(netlist)
    check(out['findings'] == [], '地网不得被当作电源网')


def test_decap_empty():
    out = decap.analyze({'parts': []})
    check(out['status'] == 'suggest-only' and out['findings'] == [], '空网表应返回空建议')


def main():
    for fn in [test_handler_wired, test_require_library_uuid, test_require_name,
               test_ref_must_be_designator, test_no_force_flags,
               test_decap_is_suggest_only, test_decap_ignores_ground, test_decap_empty]:
        fn()
        print('ok  %s' % fn.__name__)
    print('\nAPPLY CHECKS PASSED (%d checks)' % CHECKS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
