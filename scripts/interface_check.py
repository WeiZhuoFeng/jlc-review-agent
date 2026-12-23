#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interface_check.py — 接口级确定性规则引擎（网表拓扑/参数检查）。

定位（重要，勿删）：
  - 纯标准库、纯只读；不解析几何、不调用客户端、不调用 LLM、不改工程。
  - 规则来源 rules/interface.json（10 条，R001–R060 官方规则集的高价值子集）。
  - **每条命中必须带齐 evidenceFields 才可生成证据卡片**；证据不全或信息不足
    一律降级为 indeterminate 进待确认，绝不进审批流（官方"无证据结论降级"原则）。
  - 与客户端 DRC 互不替代：本引擎管网表拓扑/参数，DRC 管几何/电气规则。

网表契约（全部可选，向后兼容 decap.py 的最小结构）见 rules/interface.json
的 netlistContract 段。关键：parts[].pinRoles、parts[].value/type/params。

用法：
  python scripts/interface_check.py --netlist <netlist.json> \
      [--rules rules/interface.json] [--json] [--out <result.json>]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decap import is_ground  # noqa: E402  复用电源/地网名判定，避免两份启发式漂移

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVIDENCE_FIELDS = ('ruleId', 'net', 'designators', 'pins', 'expected', 'actual')
POWER_NET = re.compile(r'^(vcc|vdd|vbat|vbus|vin|vsys|vref|avdd|dvdd|\+?\d+(\.\d+)?v)', re.IGNORECASE)
SI = {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'm': 1e-3, '': 1.0,
      'k': 1e3, 'K': 1e3, 'M': 1e6, 'G': 1e9,
      'U': 1e-6, 'P': 1e-12, 'N': 1e-9}
VALUE_RE = re.compile(r'^\s*([0-9]*\.?[0-9]+)\s*([pnumkKMUGPN]?)\s*([FfRr]|ohm|OHM|Ω)?\s*$')


def normalize(s) -> str:
    """信号名归一：去非字母数字、大写，用于精确匹配。"""
    return re.sub(r'[^A-Za-z0-9]', '', str(s or '')).upper()


def parse_value(value) -> float | None:
    """把 10k / 4.7K / 22pF / 100nF / 120 解析为裸数值。

    不带 F 后缀按电阻（ohm）语义解析；带 F 后缀按电容（farad）语义解析。
    返回裸数值，单位由调用方按器件类型解释；无法可靠解析返回 None。
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = VALUE_RE.match(str(value))
    if not m:
        return None
    num, prefix, unit = m.group(1), m.group(2), m.group(3)
    mult = SI.get(prefix if prefix != 'U' else 'u')
    if mult is None:
        return None
    return float(num) * mult


def part_type(part: dict) -> str:
    t = str(part.get('type') or '').strip().lower()
    if t:
        return t
    des = str(part.get('designator') or '')
    dev = str(part.get('device') or part.get('value') or '')
    if re.match(r'^R\d', des, re.IGNORECASE) or 'res' in dev.lower():
        return 'resistor'
    if re.match(r'^C\d', des, re.IGNORECASE) or 'cap' in dev.lower():
        return 'capacitor'
    if re.match(r'^(Y|X|Q)\d', des, re.IGNORECASE) or 'crystal' in dev.lower() \
            or 'xtal' in dev.lower():
        return 'crystal'
    if re.match(r'^(J|P|CN)\d', des, re.IGNORECASE) or 'conn' in dev.lower():
        return 'connector'
    if re.search(r'\b(esd|tvs)\b', dev, re.IGNORECASE):
        return 'esd'
    return 'other'


def part_param(part: dict, key: str) -> float | None:
    """优先取已解析的 params 数值，其次解析 value 字符串。"""
    params = part.get('params') or {}
    if isinstance(params, dict):
        v = parse_value(params.get(key))
        if v is not None:
            return v
    kind = 'capacitance' if key == 'capacitance' else 'resistance'
    val = part.get('value')
    if val is None:
        return None
    text = str(val).strip()
    if kind == 'capacitance':
        # 只有明确带 F 的字符串才可信；无单位数字不猜 pF/µF
        if not re.search(r'[Ff]', text):
            return None
        return parse_value(text)
    if re.search(r'[Ff]', text):
        return None
    return parse_value(text)


def is_power_net(net) -> bool:
    n = str(net or '').strip()
    return bool(n) and not is_ground(n) and bool(POWER_NET.match(n))


class Index:
    """net -> 引脚成员；并提供器件类别/角色索引。"""

    def __init__(self, netlist: dict):
        self.parts = []
        self.by_net = {}
        self.roles = {}  # ROLE -> [{'designator','pin','net','part','source'}]
        raw = (netlist or {}).get('parts') or []
        if not isinstance(raw, list):
            raise ValueError('netlist.parts 必须是数组')
        for part in raw:
            if not isinstance(part, dict):
                continue
            pins = part.get('pins') or {}
            if not isinstance(pins, dict):
                pins = {}
            roles = part.get('pinRoles') or {}
            if not isinstance(roles, dict):
                roles = {}
            entry = {
                'designator': str(part.get('designator') or '?'),
                'part': part,
                'type': part_type(part),
                'pins': pins,
                'roles': roles,
            }
            self.parts.append(entry)
            # 遍历 pins 与 pinRoles 的并集：pinRoles 标了但无网络的引脚
            # 也必须进 roles 索引，否则「BOOT 悬空」这类规则永远检不到。
            for pin in sorted(set(list(pins.keys()) + list(roles.keys())), key=str):
                net = str(pins.get(pin) or '').strip()
                role = str(roles.get(pin) or '')
                if net:
                    member = {'designator': entry['designator'], 'pin': str(pin),
                              'net': net, 'part': part,
                              'type': entry['type'], 'role': role}
                    self.by_net.setdefault(net, []).append(member)
                    if role:
                        self.roles.setdefault(normalize(role), []).append(
                            dict(member, source='pin-role'))
                elif role:
                    # 悬空引脚：只进 roles，不进 by_net（不污染按网络的规则）
                    self.roles.setdefault(normalize(role), []).append({
                        'designator': entry['designator'], 'pin': str(pin),
                        'net': '', 'part': part, 'type': entry['type'],
                        'role': role, 'source': 'pin-role'})
        # 网络名启发式只作为角色的补充来源，并显式标注来源供证据核对
        for net, members in self.by_net.items():
            key = normalize(net)
            if not key:
                continue
            for m in members:
                if m['role']:
                    continue
                self.roles.setdefault(key, []).append(dict(m, source='net-name'))

    def signals(self, names) -> dict:
        """返回 {归一信号名: [成员...]}；只收录精确匹配，避免子串误报。"""
        wanted = {normalize(n) for n in names}
        out = {}
        for key in wanted:
            if key in self.roles:
                out[key] = self.roles[key]
            else:
                # 允许 I2C_SDA / UART_TX 这类带前缀的网络名（后缀精确匹配）
                for rk, members in self.roles.items():
                    if rk.endswith(key) and len(rk) > len(key):
                        out.setdefault(key, []).extend(members)
        return out

    def members(self, net):
        return self.by_net.get(net, [])


def ev(rule_id, net, designators, pins, expected, actual, **extra) -> dict:
    card = {'ruleId': rule_id, 'net': net, 'designators': designators,
            'pins': pins, 'expected': expected, 'actual': actual}
    card.update(extra)
    return card


def evidence_complete(card: dict) -> bool:
    for f in EVIDENCE_FIELDS:
        v = card.get(f)
        if v is None or (isinstance(v, (list, str)) and not v):
            return False
    return True


def _resistor_to_rail(index: Index, net: str, direction: str):
    """找该网络上经电阻接到 rail 的成员；direction=power|ground|any。"""
    hits = []
    for m in index.members(net):
        if m['type'] != 'resistor':
            continue
        pins = m['part'].get('pins') or {}
        for pin, other in pins.items():
            other = str(other or '').strip()
            if not other or other == net:
                continue
            ok = (is_power_net(other) if direction == 'power'
                  else is_ground(other) if direction == 'ground'
                  else (is_power_net(other) or is_ground(other)))
            if ok:
                r = part_param(m['part'], 'resistance')
                hits.append({'designator': m['designator'], 'pin': str(pin),
                             'rail': other, 'resistance': r})
    return hits


# --------------------------------------------------------------------------
# 规则实现：返回 (status, evidence列表, notes)
#   status: pass / fail / indeterminate / not-applicable
# --------------------------------------------------------------------------
def r_pullup(rule, index: Index, th: dict):
    sig = index.signals(rule.get('signals') or [])
    if not sig:
        return 'not-applicable', [], ['未发现 %s 信号（无 pinRoles 或网络名证据）'
                                    % '/'.join(rule.get('signals') or [])]
    cards, notes, status = [], [], 'pass'
    for signal, members in sorted(sig.items()):
        nets = sorted({m['net'] for m in members if m['net']})
        if any(not m['net'] for m in members):
            notes.append('%s 有悬空引脚，上拉判定信息不足' % signal)
            status = 'indeterminate' if status == 'pass' else status
        for net in nets:
            rails = _resistor_to_rail(index, net, 'power')
            if not rails:
                status = 'fail'
                cards.append(ev(rule['id'], net,
                                [m['designator'] for m in index.members(net)],
                                [m['pin'] for m in index.members(net)],
                                '经 %s–%s Ω 电阻上拉到电源网'
                                % (th['pullupMinOhm'], th['pullupMaxOhm']),
                                '未发现上拉电阻', signal=signal,
                                signalSource=','.join(sorted({m['source'] for m in members}))))
                continue
            unknown = [r for r in rails if r['resistance'] is None]
            if unknown:
                status = 'indeterminate' if status == 'pass' else status
                notes.append('%s 网络 %s 有上拉电阻但缺阻值信息，无法核对区间'
                             % (signal, net))
                continue
            bad = [r for r in rails
                   if not (th['pullupMinOhm'] <= r['resistance'] <= th['pullupMaxOhm'])]
            for r in bad:
                status = 'fail'
                cards.append(ev(rule['id'], net, [r['designator']], [r['pin']],
                                '%s–%s Ω' % (th['pullupMinOhm'], th['pullupMaxOhm']),
                                '%s Ω' % r['resistance'], signal=signal,
                                signalSource=','.join(sorted({m['source'] for m in members}))))
    return status, cards, notes


def r_tied_rail(rule, index: Index, th: dict):
    sig = index.signals(rule.get('signals') or [])
    if not sig:
        return 'not-applicable', [], ['未发现复位信号']
    cards, status = [], 'pass'
    for signal, members in sorted(sig.items()):
        for net in sorted({m['net'] for m in members if m['net']}):
            # 复位网络本身是电源/地 → 直接接死
            if is_ground(net) or is_power_net(net):
                status = 'fail'
                cards.append(ev(rule['id'], net,
                                [m['designator'] for m in index.members(net)],
                                [m['pin'] for m in index.members(net)],
                                '复位网络经电阻/按键/复位 IC 再接电平',
                                '复位网络直接为 %s' % net, signal=signal))
                continue
            # 复位网络上存在"无中介"直通电源/地的器件引脚
            for m in index.members(net):
                if m['type'] in ('resistor', 'capacitor'):
                    continue
                pins = m['part'].get('pins') or {}
                direct = [(p, str(n)) for p, n in pins.items()
                          if str(n or '').strip() != net
                          and (is_ground(n) or is_power_net(n))]
                if direct:
                    status = 'fail'
                    cards.append(ev(rule['id'], net, [m['designator']],
                                    [p for p, _ in direct],
                                    '复位与电平之间需有电阻/按键/复位 IC',
                                    '%s 直连 %s（无中介）'
                                    % (m['designator'], ','.join(n for _, n in direct)),
                                    signal=signal))
    return status, cards, []


def r_float(rule, index: Index, th: dict):
    sig = index.signals(rule.get('signals') or [])
    # 只有 pinRoles 能证明"该引脚存在但没接网络"，网络名启发式不适用
    role_members = []
    for members in sig.values():
        role_members += [m for m in members if m.get('source') == 'pin-role']
    if not role_members:
        return 'indeterminate', [], ['无 pinRoles 标注，无法判定引脚是否悬空']
    cards, status = [], 'pass'
    for m in role_members:
        if not m['net']:
            status = 'fail'
            cards.append(ev(rule['id'], '(悬空)', [m['designator']], [m['pin']],
                            'BOOT 引脚应有确定网络连接', '无网络连接',
                            signal=normalize(m['role'])))
    return status, cards, []


def r_xtal_load(rule, index: Index, th: dict):
    crystals = [p for p in index.parts if p['type'] == 'crystal']
    if not crystals:
        return 'not-applicable', [], ['未发现晶体器件（需 type=crystal 或 Y/X 位号）']
    cards, notes, status = [], [], 'pass'
    for xtal in crystals:
        pins = xtal['pins']
        for pin, net in sorted(pins.items(), key=lambda kv: str(kv[0])):
            if not net or not str(net).strip():
                notes.append('%s 的 %s 脚无网络，负载电容判定信息不足' % (xtal['designator'], pin))
                status = 'indeterminate' if status == 'pass' else status
                continue
            net = str(net).strip()
            caps = []
            for m in index.members(net):
                if m['type'] != 'capacitor':
                    continue
                other = [str(n or '').strip() for n in (m['part'].get('pins') or {}).values()]
                if not any(is_ground(n) for n in other):
                    continue
                caps.append({'designator': m['designator'],
                             'capacitance': part_param(m['part'], 'capacitance')})
            if not caps:
                status = 'fail'
                cards.append(ev(rule['id'], net, [xtal['designator']], [str(pin)],
                                '负载电容 %s–%s pF'
                                % (th['loadCapMinF'] * 1e12, th['loadCapMaxF'] * 1e12),
                                '未发现接地负载电容'))
                continue
            unknown = [c for c in caps if c['capacitance'] is None]
            if unknown:
                status = 'indeterminate' if status == 'pass' else status
                notes.append('%s 网络 %s 有电容但缺容值信息' % (xtal['designator'], net))
                continue
            bad = [c for c in caps
                   if not (th['loadCapMinF'] <= c['capacitance'] <= th['loadCapMaxF'])]
            for c in bad:
                status = 'fail'
                cards.append(ev(rule['id'], net, [xtal['designator'], c['designator']],
                                [str(pin)],
                                '%s–%s pF' % (th['loadCapMinF'] * 1e12,
                                              th['loadCapMaxF'] * 1e12),
                                '%s pF' % (c['capacitance'] * 1e12)))
    return status, cards, notes


def r_uart_cross(rule, index: Index, th: dict):
    tx = index.roles.get('TX', [])
    rx = index.roles.get('RX', [])
    if not tx and not rx:
        return 'not-applicable', [], ['无 TX/RX 引脚语义（需 pinRoles）']
    # 只认 pinRoles：网络名启发式无法证明引脚方向
    tx = [m for m in tx if m.get('source') == 'pin-role']
    rx = [m for m in rx if m.get('source') == 'pin-role']
    if not tx and not rx:
        return 'indeterminate', [], ['TX/RX 方向仅来自网络名，无法确认引脚语义']
    cards, status = [], 'pass'
    by_net = {}
    for m in tx + rx:
        if m['net']:
            by_net.setdefault(m['net'], []).append(m)
    for net, members in sorted(by_net.items()):
        roles = {normalize(m['role']) for m in members}
        if len(roles) == 1 and len(members) > 1:
            status = 'fail'
            cards.append(ev(rule['id'], net,
                            [m['designator'] for m in members],
                            [m['pin'] for m in members],
                            'TX→RX、RX→TX 交叉连接',
                            '同向连接：%s' % '/'.join(sorted(roles))))
    return status, cards, []


def r_usbcc_cc(rule, index: Index, th: dict):
    sig = index.signals(rule.get('signals') or [])
    if not sig:
        return 'not-applicable', [], ['未发现 CC1/CC2 信号']
    cards, notes, status = [], [], 'pass'
    for signal, members in sorted(sig.items()):
        for net in sorted({m['net'] for m in members if m['net']}):
            rps = _resistor_to_rail(index, net, 'power')
            rds = _resistor_to_rail(index, net, 'ground')
            if not rps and not rds:
                status = 'fail'
                cards.append(ev(rule['id'], net,
                                [m['designator'] for m in index.members(net)],
                                [m['pin'] for m in index.members(net)],
                                'Rp（上拉）或 Rd（下拉）电阻', '未发现配置电阻',
                                signal=signal))
            elif any(r['resistance'] is None for r in rps + rds):
                status = 'indeterminate' if status == 'pass' else status
                notes.append('%s 网络 %s 配置电阻缺阻值信息' % (signal, net))
    return status, cards, notes


def r_swd_pair(rule, index: Index, th: dict):
    sig = index.signals(rule.get('signals') or [])
    present = {k for k, v in sig.items() if any(m['net'] for m in v)}
    wanted = {normalize(n) for n in rule.get('signals') or []}
    if not present:
        return 'not-applicable', [], ['未发现 SWD 信号']
    missing = wanted - present
    if missing:
        nets = sorted({m['net'] for v in sig.values() for m in v if m['net']})
        return 'fail', [ev(rule['id'], ','.join(nets),
                           sorted({m['designator'] for v in sig.values() for m in v}),
                           sorted({m['pin'] for v in sig.values() for m in v}),
                           'SWDIO 与 SWCLK 成对',
                           '缺少 %s' % '/'.join(sorted(missing)))], []
    return 'pass', [], []


def r_termination(rule, index: Index, th: dict):
    sig = index.signals(rule.get('signals') or [])
    if not sig:
        return 'not-applicable', [], ['未发现差分总线信号']
    target = th['terminationOhm']
    tol = th['terminationTolerance']
    cards, notes, status = [], [], 'pass'
    nets = sorted({m['net'] for v in sig.values() for m in v})
    found = False
    for net in nets:
        for m in index.members(net):
            if m['type'] != 'resistor':
                continue
            r = part_param(m['part'], 'resistance')
            if r is None:
                notes.append('%s 网络电阻缺阻值信息' % net)
                status = 'indeterminate' if status == 'pass' else status
                continue
            found = True
            if abs(r - target) / target <= tol:
                return 'pass', [], []
    if not found and status == 'pass':
        status = 'indeterminate'
        notes.append('未发现带阻值信息的终端电阻')
    if status == 'indeterminate':
        return status, [], notes
    # advisory：不生成 fail 证据卡片，只给线索
    return 'pass', [], notes + ['未发现 %s Ω(±%s%%) 终端电阻，仅作线索'
                               % (target, tol * 100)]


def r_esd(rule, index: Index, th: dict):
    connectors = [p for p in index.parts if p['type'] == 'connector']
    esds = [p for p in index.parts if p['type'] == 'esd']
    if not connectors:
        return 'not-applicable', [], ['未发现显式标注 type=connector 的器件']
    if not esds:
        return 'indeterminate', [], ['有连接器但未标注 type=esd 器件，无法判断保护是否存在']
    conn_nets = {str(n or '').strip() for p in connectors
                 for n in (p['pins'] or {}).values() if str(n or '').strip()}
    esd_nets = {str(n or '').strip() for p in esds
                for n in (p['pins'] or {}).values() if str(n or '').strip()}
    uncovered = sorted(conn_nets - esd_nets)
    # advisory：只给线索，不生成 fail 证据卡片
    notes = (['外露数据线未见 ESD 器件：%s' % ','.join(uncovered)] if uncovered else [])
    return 'pass', [], notes


CHECKS = {
    'pullup': r_pullup,
    'tied-rail': r_tied_rail,
    'float': r_float,
    'xtal-load': r_xtal_load,
    'uart-cross': r_uart_cross,
    'usbcc-cc': r_usbcc_cc,
    'swd-pair': r_swd_pair,
    'termination': r_termination,
    'esd': r_esd,
}


def load_rules(path):
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    if not isinstance(doc.get('rules'), list):
        raise ValueError('interface.json 缺 rules 数组')
    return doc


def detect(netlist: dict | None, rules_path: str, overrides: dict | None = None) -> dict:
    doc = load_rules(rules_path)
    th = dict(doc.get('defaults') or {})
    source = 'rules-file'
    for k, v in (overrides or {}).items():
        if k in th and parse_value(v) is not None:
            th[k] = parse_value(v)
            source = 'cli-override'
    result = {
        'stage': 'interface',
        'schemaVersion': '1.0.0',
        'decision': 'deterministic-script',
        'authority': 'local-script',
        'netlistProvided': netlist is not None,
        'rulesFile': os.path.basename(rules_path),
        'thresholds': th,
        'thresholdSource': source,
        'evidenceFields': list(EVIDENCE_FIELDS),
        'rules': [],
        'evidenceCards': [],
        'indeterminate': [],
        'notes': [
            '证据卡片只由证据齐全的 deterministic-script 命中生成，不进 diff.changes、不参与写入。',
            'advisory 规则只给线索；信息不足全部降级 indeterminate，不默认通过。',
            '与客户端 DRC 互不替代：本引擎管网表拓扑/参数，DRC 管几何/电气规则。',
        ],
    }
    if netlist is None:
        result['status'] = 'indeterminate'
        result['reason'] = 'no-netlist'
        result['indeterminate'].append({'ruleId': '*', 'reason': '未提供 --netlist'})
        return result
    try:
        index = Index(netlist)
    except (ValueError, TypeError) as exc:
        result['status'] = 'indeterminate'
        result['reason'] = 'netlist-invalid: %s' % exc
        return result

    for rule in doc['rules']:
        rid = rule['id']
        fn = CHECKS.get(rule.get('check'))
        if fn is None:
            result['indeterminate'].append({'ruleId': rid, 'reason': '未登记的检查类型'})
            continue
        status, cards, notes = fn(rule, index, th)
        # 硬约束：证据不全的卡片一律丢弃并降级
        good = [c for c in cards if evidence_complete(c)]
        dropped = len(cards) - len(good)
        if dropped:
            notes.append('%d 条命中因证据字段不全被丢弃（不进审批流）' % dropped)
            if status == 'fail':
                status = 'indeterminate'
        if status == 'indeterminate' or dropped:
            result['indeterminate'].append({
                'ruleId': rid, 'reason': '；'.join(notes) or '信息不足'})
        # advisory 不产出证据卡片
        if rule.get('decision') != 'deterministic-script':
            good = []
        result['evidenceCards'].extend(good)
        result['rules'].append({
            'ruleId': rid,
            'name': rule.get('name'),
            'decision': rule.get('decision'),
            'status': status,
            'evidence': good,
            'notes': notes,
        })

    fails = [r for r in result['rules']
             if r['status'] == 'fail' and r['decision'] == 'deterministic-script']
    if fails:
        result['status'] = 'fail'
    elif result['indeterminate']:
        result['status'] = 'indeterminate'
    else:
        result['status'] = 'pass'
    result['violationCount'] = len(result['evidenceCards'])
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description='接口级确定性规则检查（只读网表）', allow_abbrev=False)
    ap.add_argument('--netlist', help='网表 JSON；不提供则输出 indeterminate')
    ap.add_argument('--rules', default=os.path.join(REPO_ROOT, 'rules', 'interface.json'))
    ap.add_argument('--override', action='append', default=[], metavar='KEY=VALUE')
    ap.add_argument('--out', help='结果 JSON 输出路径')
    ap.add_argument('--json', action='store_true', help='stdout 打印完整 JSON')
    args = ap.parse_args(argv)
    overrides = {}
    for item in args.override:
        if '=' in item:
            k, v = item.split('=', 1)
            overrides[k.strip()] = v.strip()
    netlist = None
    if args.netlist:
        with open(args.netlist, encoding='utf-8') as f:
            netlist = json.load(f)
    res = detect(netlist, args.rules, overrides)
    payload = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(payload + '\n')
    if args.json:
        print(payload)
    else:
        print('status=%s  evidenceCards=%d  indeterminate=%d'
              % (res['status'], res['violationCount'], len(res['indeterminate'])))
    return 0


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
