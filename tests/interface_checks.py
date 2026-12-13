#!/usr/bin/env python3
"""接口级确定性规则 + 证据卡片 + 批准失效标记回归（纯标准库，无客户端）。

固化以下边界：
  1. 规则表 10 条、check 类型全登记、decision 合法
  2. parse_value 对 10k / 4.7K / 22pF / 100nF / 1uF / 120 的解析
  3. 无网表 / 无效网表 → indeterminate，绝不默认通过
  4. 每条证据卡片必须带齐六要素；证据不全降级 indeterminate、不进审批流
  5. 信息不足（缺阻值/容值/引脚语义）→ indeterminate，不误报 fail
  6. advisory 规则不产出证据卡片
  7. plan.build_evidence_cards 防伪造（ruleId 白名单 + 六要素复校）
  8. state.context_status 的 stale 只标注、不改变链合法性
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import interface_check as ic  # noqa: E402
import plan  # noqa: E402
import report  # noqa: E402
import state  # noqa: E402

RULES = os.path.join(ROOT, 'rules', 'interface.json')
CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def ic2c(parts):
    return {'parts': parts}


def ic_part(des, typ, pins, **extra):
    d = {'designator': des, 'type': typ, 'pins': pins}
    d.update(extra)
    return d


def test_rules_file():
    doc = ic.load_rules(RULES)
    rules = doc['rules']
    check(len(rules) == 10, '规则表应有 10 条，实际 %d' % len(rules))
    ids = [r['id'] for r in rules]
    check(len(set(ids)) == 10, '规则 id 不得重复')
    check(all(i.startswith('IFACE-') for i in ids), '规则 id 前缀应为 IFACE-')
    check(all(r['check'] in ic.CHECKS for r in rules), '存在未登记的 check 类型')
    check(all(r['decision'] in ('deterministic-script', 'advisory') for r in rules),
          'decision 取值不合法')
    check(set(doc['evidenceFields']) == set(ic.EVIDENCE_FIELDS),
          '规则表 evidenceFields 与引擎契约不一致')
    check('noEvidence' in doc['decisionPolicy'], '规则表须定义无证据降级口径')


def test_parse_value():
    cases = {'10k': 10000.0, '4.7K': 4700.0, '120': 120.0,
             '22pF': 22e-12, '100nF': 100e-9, '1uF': 1e-6}
    for text, want in cases.items():
        got = ic.parse_value(text)
        check(got is not None and abs(got - want) < want * 1e-9 + 1e-18,
              'parse_value(%s)=%s，期望 %s' % (text, got, want))
    check(ic.parse_value('not-a-value') is None, '非法字符串应返回 None')
    check(ic.parse_value(None) is None, 'None 应返回 None')


def test_no_netlist():
    r = ic.detect(None, RULES)
    check(r['status'] == 'indeterminate', '无网表必须 indeterminate')
    check(r['reason'] == 'no-netlist', '无网表原因应明确')
    check(r['evidenceCards'] == [], '无网表不得产出证据卡片')
    r2 = ic.detect({'parts': 'bad'}, RULES)
    check(r2['status'] == 'indeterminate', 'parts 非法必须 indeterminate')


def test_i2c_pullup():
    base = [ic_part('U1', 'ic', {'1': 'SDA', '2': 'SCL'},
                    pinRoles={'1': 'SDA', '2': 'SCL'})]
    r = ic.detect(ic2c(base), RULES)
    check(r['status'] == 'fail', 'I2C 无上拉应 fail')
    cards = [c for c in r['evidenceCards'] if c['ruleId'] == 'IFACE-I2C-PULLUP']
    check(len(cards) == 2, 'SDA/SCL 各一张卡片，实际 %d' % len(cards))
    for c in cards:
        check(all(c.get(f) for f in ic.EVIDENCE_FIELDS),
              '证据卡片六要素必须齐全：%s' % c)
    ok = ic2c(base + [
        ic_part('R1', 'resistor', {'1': 'SDA', '2': 'VCC'}, value='10k'),
        ic_part('R2', 'resistor', {'1': 'SCL', '2': 'VCC'}, value='4.7K'),
    ])
    r2 = ic.detect(ok, RULES)
    check(not any(c['ruleId'] == 'IFACE-I2C-PULLUP' for c in r2['evidenceCards']),
          '正确上拉后不得再报 I2C 卡片')
    bad = ic2c(base + [
        ic_part('R1', 'resistor', {'1': 'SDA', '2': 'VCC'}, value='100k'),
        ic_part('R2', 'resistor', {'1': 'SCL', '2': 'VCC'}, value='10k'),
    ])
    r3 = ic.detect(bad, RULES)
    check(any(c['ruleId'] == 'IFACE-I2C-PULLUP' and c['actual'] == '100000.0 Ω'
              for c in r3['evidenceCards']), '阻值越界应给出实测值')
    # 缺阻值：降级 indeterminate，不得误报 fail 卡片
    unknown = ic2c(base + [
        ic_part('R1', 'resistor', {'1': 'SDA', '2': 'VCC'}),
        ic_part('R2', 'resistor', {'1': 'SCL', '2': 'VCC'}),
    ])
    r4 = ic.detect(unknown, RULES)
    check(not any(c['ruleId'] == 'IFACE-I2C-PULLUP' for c in r4['evidenceCards']),
          '缺阻值不得产出 fail 卡片')
    check(any(x['ruleId'] == 'IFACE-I2C-PULLUP' for x in r4['indeterminate']),
          '缺阻值应降级为待确认')


def test_reset_and_boot():
    tied = ic2c([ic_part('U1', 'ic', {'1': 'NRST'}, pinRoles={'1': 'NRST'}),
                 ic_part('U2', 'ic', {'1': 'NRST'})])
    # 复位网络直接为 GND
    r = ic.detect(ic2c([ic_part('U1', 'ic', {'1': 'GND'},
                                pinRoles={'1': 'NRST'})]), RULES)
    check(any(c['ruleId'] == 'IFACE-RESET-TIED' for c in r['evidenceCards']),
          '复位直连电源/地应 fail')
    boot = ic2c([ic_part('U1', 'ic', {'1': 'VCC'},
                         pinRoles={'1': 'VCC', '7': 'BOOT0'})])
    r2 = ic.detect(boot, RULES)
    check(any(c['ruleId'] == 'IFACE-BOOT-FLOAT' for c in r2['evidenceCards']),
          'pinRoles 标了 BOOT 但无网络必须检出悬空')
    boot_ok = ic2c([ic_part('U1', 'ic', {'1': 'VCC', '7': 'BOOT0'},
                            pinRoles={'1': 'VCC', '7': 'BOOT0'})])
    r3 = ic.detect(boot_ok, RULES)
    check(not any(c['ruleId'] == 'IFACE-BOOT-FLOAT' for c in r3['evidenceCards']),
          'BOOT 有网络时不得报错')


def test_xtal_uart_cc_swd():
    xtal = ic2c([
        ic_part('Y1', 'crystal', {'1': 'XI', '2': 'XO'}),
        ic_part('C1', 'capacitor', {'1': 'XI', '2': 'GND'}, value='22pF'),
        ic_part('C2', 'capacitor', {'1': 'XO', '2': 'GND'}, value='22pF'),
    ])
    r = ic.detect(xtal, RULES)
    check(not any(c['ruleId'] == 'IFACE-XTAL-LOAD' for c in r['evidenceCards']),
          '合规负载电容不得报错')
    xtal_bad = ic2c([ic_part('Y1', 'crystal', {'1': 'XI', '2': 'XO'}),
                     ic_part('C1', 'capacitor', {'1': 'XI', '2': 'GND'}, value='100nF')])
    r2 = ic.detect(xtal_bad, RULES)
    check(any(c['ruleId'] == 'IFACE-XTAL-LOAD' for c in r2['evidenceCards']),
          '晶振缺负载电容/容值越界应报')
    uart = ic2c([
        ic_part('U1', 'ic', {'1': 'UART_A'}, pinRoles={'1': 'TX'}),
        ic_part('U2', 'ic', {'1': 'UART_A'}, pinRoles={'1': 'TX'}),
    ])
    r3 = ic.detect(uart, RULES)
    check(any(c['ruleId'] == 'IFACE-UART-CROSS' for c in r3['evidenceCards']),
          'TX-TX 同向连接应报')
    cc = ic2c([ic_part('J1', 'connector', {'1': 'CC1'}, pinRoles={'1': 'CC1'})])
    r4 = ic.detect(cc, RULES)
    check(any(c['ruleId'] == 'IFACE-USBC-CC' for c in r4['evidenceCards']),
          'CC 缺配置电阻应报')
    swd = ic2c([ic_part('U1', 'ic', {'1': 'SWDIO'}, pinRoles={'1': 'SWDIO'})])
    r5 = ic.detect(swd, RULES)
    check(any(c['ruleId'] == 'IFACE-SWD-PAIR' for c in r5['evidenceCards']),
          'SWD 不成对应报')


def test_advisory_and_evidence_gate():
    r = ic.detect(ic2c([
        ic_part('U1', 'ic', {'1': 'CANH', '2': 'CANL'},
                pinRoles={'1': 'CANH', '2': 'CANL'}),
    ]), RULES)
    check(not any(c['ruleId'].startswith('IFACE-CAN') for c in r['evidenceCards']),
          'advisory 规则不得产出证据卡片')
    check(ic.evidence_complete({'ruleId': 'X', 'net': 'N', 'designators': ['U1'],
                                'pins': ['1'], 'expected': 'a', 'actual': 'b'}),
          '六要素齐全应通过')
    check(not ic.evidence_complete({'ruleId': 'X', 'net': 'N'}),
          '缺字段应判证据不全')


def test_plan_evidence_cards_anti_forgery():
    good = {'ruleId': 'IFACE-I2C-PULLUP', 'net': 'SDA', 'designators': ['U1'],
            'pins': ['1'], 'expected': '10k', 'actual': '无'}
    inspect = {'interfaceChecks': {
        'rules': [{'ruleId': 'IFACE-I2C-PULLUP', 'status': 'fail',
                   'decision': 'deterministic-script'}],
        'evidenceCards': [good,
                          dict(good, ruleId='IFACE-FORGED'),
                          {k: v for k, v in good.items() if k != 'actual'}],
    }}
    cards = plan.build_evidence_cards(inspect)
    check(len(cards) == 1, '只保留白名单内且六要素齐全的卡片，实际 %d' % len(cards))
    check(cards[0]['ruleId'] == 'IFACE-I2C-PULLUP', '伪造 ruleId 必须丢弃')
    check(plan.build_evidence_cards({'interfaceChecks': {
        'rules': [{'ruleId': 'IFACE-I2C-PULLUP', 'status': 'pass',
                   'decision': 'deterministic-script'}],
        'evidenceCards': [good]}}) == [], '规则非 fail 不得生成卡片')
    html = report.render_evidence_cards({'evidenceCards': cards})
    check('IFACE-I2C-PULLUP' in html and 'SDA' in html, '报告应渲染证据卡片')
    check('只读' in html, '报告须标明卡片只读、不参与写入')


def test_pending_and_context_stale():
    pend = report.collect_pending({'interfaceChecks': {
        'status': 'indeterminate',
        'indeterminate': [{'ruleId': 'IFACE-XTAL-LOAD', 'reason': '缺容值'}],
    }}, None, None, None)
    check(any('IFACE-XTAL-LOAD' in p['item'] for p in pend),
          '无证据降级项应进待确认')
    # stale 只标注，不改变链合法性
    entry = {'state': 'apply', 'seq': 2, 'entryHash': 'a' * 64,
             'contextHash': 'sha256:' + '1' * 64}
    st = state.context_status({'project': {'path': '__definitely_missing__'},
                               'entries': [entry]})
    check(st['currentContextHash'] is None, '工程目录不存在时不得编造上下文哈希')
    check(st['approvals'][0]['verifiable'] is False, '不可比对不得标 stale')
    check(st['approvals'][0]['stale'] is False, '不可比对不得误报失效')
    st2 = state.context_status({'project': {'path': 'examples/li-ion-555-breathing.eprj3'},
                                'entries': [entry]})
    check(st2['currentContextHash'] is not None, '真实工程应算出上下文哈希')
    check(st2['staleCount'] == 1 and st2['approvals'][0]['stale'] is True,
          '上下文不一致应标 stale')
    check('不强制撤销' in st2['note'], 'stale 不得强制撤销批准')


def main():
    test_rules_file()
    test_parse_value()
    test_no_netlist()
    test_i2c_pullup()
    test_reset_and_boot()
    test_xtal_uart_cc_swd()
    test_advisory_and_evidence_gate()
    test_plan_evidence_cards_anti_forgery()
    test_pending_and_context_stale()
    print('INTERFACE CHECKS PASSED (%d checks)' % CHECKS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
