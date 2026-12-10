#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""decap.py — 去耦电容缺失的「建议 + 定位」（只报不改）。

为什么只做到这一步：
  `sch_SourcePrimitiveComponent.add` 会改 Unique ID、破坏与 PCB 的关联，且 properties
  里的保留键处理不当时整次调用被拒。所以 `sch.addDecap` 目前**不实装 add**，
  只输出"哪个电源引脚缺去耦、建议怎么放"，由人决定是否动手。

输入（netlist JSON，最小结构，任何渠道产出都可以）::

    {
      "parts": [
        {"designator": "U1", "device": "TLC555", "pins": {"8": "VCC", "1": "GND"}},
        {"designator": "C1", "device": "100nF",   "pins": {"1": "VCC", "2": "GND"}}
      ]
    }

判定：某个器件的引脚所在网络被识别为电源网，且**没有任何电容**在该电源网与地网之间
跨接 → 报"缺去耦"。仅做建议，不下"通过/失败"结论，也不参与 DRC 判定。
"""
from __future__ import annotations

import re

# 电源网名启发式（不区分大小写）；GND 类不计入电源网
POWER_PATTERNS = (
    r'^vcc', r'^vdd', r'^vbat', r'^vbus', r'^vin\b', r'^vsys', r'^vref',
    r'^\+?\d+(\.\d+)?v', r'^avdd', r'^dvdd', r'^v\+', r'^v_?in',
)

GROUND_PATTERNS = (
    r'^gnd', r'^vss', r'^agnd', r'^dgnd', r'^0v$', r'^0$', r'^earth',
)

# 位号前缀判定电容（原理图惯例）；同时兼容 device 里出现 cap/电容/uF/nF/pF
CAP_DESIGNATOR = re.compile(r'^C\d', re.IGNORECASE)
CAP_DEVICE = re.compile(r'(cap|capacitor|电容|\d+\s*(u|n|p)f\b)', re.IGNORECASE)


def _is_power(net: str) -> bool:
    net = (net or '').strip()
    if not net or is_ground(net):
        return False
    return any(re.search(p, net, re.IGNORECASE) for p in POWER_PATTERNS)


def is_ground(net: str) -> bool:
    net = (net or '').strip()
    return any(re.search(p, net, re.IGNORECASE) for p in GROUND_PATTERNS)


def _is_cap(part: dict) -> bool:
    des = str(part.get('designator') or '')
    dev = str(part.get('device') or part.get('value') or '')
    return bool(CAP_DESIGNATOR.match(des) or CAP_DEVICE.search(dev))


def _pins(part: dict) -> dict:
    pins = part.get('pins') or {}
    return pins if isinstance(pins, dict) else {}


def analyze(netlist: dict) -> dict:
    """返回 {'status': 'suggest-only', 'summary': ..., 'findings': [...]}。

    不做判定、不给 pass/fail；`findings` 为空只表示"没发现明显的缺去耦"，
    不表示"去耦合格"。
    """
    parts = (netlist or {}).get('parts') or []
    if not isinstance(parts, list):
        raise ValueError('netlist.parts 必须是数组')

    # 电源网 → 跨接该网与地的电容位号集合
    decoupled = {}
    for part in parts:
        if not _is_cap(part):
            continue
        nets = set(v for v in _pins(part).values() if v)
        if not any(is_ground(n) for n in nets):
            continue
        for net in nets:
            if _is_power(net):
                decoupled.setdefault(net, []).append(str(part.get('designator') or '?'))

    findings = []
    for part in parts:
        if _is_cap(part):
            continue
        for pin_number, net in sorted(_pins(part).items(), key=lambda kv: str(kv[0])):
            if not _is_power(net):
                continue
            if decoupled.get(net):
                continue
            findings.append({
                'kind': 'decap-missing',
                'designator': str(part.get('designator') or '?'),
                'pinNumber': str(pin_number),
                'net': str(net),
                'message': '%s 的 %s 脚（网络 %s）附近没有去耦电容'
                           % (part.get('designator') or '?', pin_number, net),
                'suggestion': '在 %s 与最近的地之间加 100nF（0603），'
                              '电容尽量贴近 %s 的 %s 脚放置；'
                              '大容量（1~10uF）可并联在电源入口处。'
                              % (net, part.get('designator') or '?', pin_number),
                # 安全手动清单：只输出步骤，绝不调用 add 写工程。
                'manualSteps': [
                    '在 EDA 中手动放置 100nF / 0603 电容，一端接 %s，另一端接最近的 GND；'
                    '摆放位置贴近 %s 的 %s 脚。' % (net, part.get('designator') or '?', pin_number),
                    '放置后执行 Import Changes，确认新电容与 PCB 的 Unique ID 关联已建立。',
                    '若出现 Original ID 冲突，先在 PCB 侧移除旧占位再重新导入；'
                    '不要手工改 Unique ID 掩盖冲突。',
                    '重跑 check / verify，确认未引入新的网表或间距错误。',
                ],
                'whyNotAuto': 'sch_SourcePrimitiveComponent.add 会改 Unique ID、破坏与 PCB 的关联；'
                              '本 Skill 不自动写工程，也不伪造落盘成功。',
                'decision': 'suggest-only',
            })

    return {
        'status': 'suggest-only',
        'note': '仅建议与定位，不调用 add、不改工程、不参与 DRC 判定；每条 finding 附安全手动清单',
        'powerNets': sorted(decoupled.keys()),
        'decoupled': {k: sorted(v) for k, v in sorted(decoupled.items())},
        'findings': findings,
    }
