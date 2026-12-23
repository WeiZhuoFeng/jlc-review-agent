#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""证据引用门禁（P0 重定位版）：无机器可验证引用的 finding 不进审批流。

设计定位（与评审原文的差异，务必看清）：
  - 评审建议"把 LLM 输出约束从建议变强制"。本项目是**零 LLM 依赖**的确定性
    审查工具，没有 LLM 输出可约束。本脚本把评审的内核——
    "Every finding must cite a verifiable reference; unsupported claims are
     rejected or downgraded to open questions"——落到**确定性 finding 的输出契约**上：
    inspect.json 里每条 finding 必须携带至少一个可机器验证的引用字段，
    否则降级为 info/open_question，且 plan.build_changes 不为它派生改版 op。

引用字段白名单（对齐官方 easyeda-schematic-review-skill 的
uid / pin / net / property / drc / bom，加本项目实际字段）：
  uid, file, pin, pins, net, nets, designator, designators, footprint,
  pad, property, drc, bom, bomRow, ruleId, component, path

判定强度：
  - 有引用且值非空 → supported（原样保留，可进审批流）
  - 无引用或引用值为空 → downgraded（severity 降为 info，标 disposition=open_question）
  - finding 非 dict / 字段畸形 → downgraded，不崩溃

用法：
  python scripts/evidence_gate.py --inspect inspect.json --out evidence-gate.json
纯标准库、纯只读、不调客户端、不写工程。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

# 可机器验证引用字段：key 命中且值 truthy 才算有引用。
REFERENCE_FIELDS = (
    'uid', 'evidence_ref', 'file', 'path',
    'pin', 'pins', 'net', 'nets',
    'designator', 'designators', 'component', 'footprint', 'pad',
    'property', 'drc', 'bom', 'bomRow', 'ruleId',
)

# 需要过门禁的 finding 集合：(顶层键, 列表键)。只管"会被消费成结论/审批项"的条目。
FINDING_PATHS = (
    ('deliverables', 'findings'),
)


def has_reference(finding: dict) -> bool:
    """是否携带至少一个非空可机器验证引用字段。"""
    if not isinstance(finding, dict):
        return False
    for key in REFERENCE_FIELDS:
        val = finding.get(key)
        if val is None or val == '' or val == [] or val == {}:
            continue
        return True
    return False


def _summary(finding: dict) -> str:
    if not isinstance(finding, dict):
        return str(finding)
    for key in ('issue', 'ruleId', 'id', 'detail', 'note'):
        if finding.get(key):
            return str(finding[key])
    return '未命名条目'


def gate_finding(finding, source: str) -> dict:
    """单条 finding 过门禁：返回带 disposition/severity 的判定记录。"""
    if has_reference(finding):
        return {'source': source, 'summary': _summary(finding),
                'disposition': 'supported', 'severity':
                    finding.get('severity') if isinstance(finding, dict) else None}
    item = dict(finding) if isinstance(finding, dict) else {'value': finding}
    item['disposition'] = 'open_question'
    item['severity'] = 'info'
    return {'source': source, 'summary': _summary(finding),
            'disposition': 'downgraded', 'severity': 'info',
            'reason': '无可机器验证引用字段（%s）' % ', '.join(REFERENCE_FIELDS)}


def audit(inspect: dict) -> dict:
    """扫描 inspect.json，输出门禁报告 + 每条 finding 的判定。

    返回结构：
      {'status': 'passed'|'downgraded', 'checked': int, 'downgraded': int,
       'results': [{source, summary, disposition, severity, reason?}...]}
    """
    inspect = inspect if isinstance(inspect, dict) else {}
    results = []
    for top, list_key in FINDING_PATHS:
        section = inspect.get(top)
        if not isinstance(section, dict):
            continue
        items = section.get(list_key)
        if not isinstance(items, list):
            continue
        for item in items:
            results.append(gate_finding(item, '%s.%s' % (top, list_key)))
    downgraded = [r for r in results if r['disposition'] == 'downgraded']
    return {
        'stage': 'evidence-gate',
        'status': 'downgraded' if downgraded else 'passed',
        'checked': len(results),
        'downgradedCount': len(downgraded),
        'results': results,
        'note': ('纯确定性引用检查，不是 LLM 输出约束；downgraded 条目为 open_question，'
                 '不进审批流，plan.py 不会为其派生改版 op。'),
    }


def supported_finding_keys(inspect: dict) -> set:
    """给 plan.py 用：返回通过门禁、可进审批流的 finding 对象集合。

    用 id(finding) 做身份，避免 finding 内容重复时误过滤。
    """
    inspect = inspect if isinstance(inspect, dict) else {}
    out = set()
    for top, list_key in FINDING_PATHS:
        section = inspect.get(top)
        if not isinstance(section, dict):
            continue
        items = section.get(list_key)
        if not isinstance(items, list):
            continue
        for item in items:
            if has_reference(item):
                out.add(id(item))
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description='证据引用门禁：无引用 finding 降级、不进审批流', allow_abbrev=False)
    p.add_argument('--inspect', required=True, help='inspect.json 路径')
    p.add_argument('--out', required=True, help='门禁报告落盘路径')
    args = p.parse_args(argv)
    with open(args.inspect, encoding='utf-8') as f:
        inspect = json.load(f)
    report = audit(inspect)
    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir, exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(json.dumps({'status': report['status'], 'checked': report['checked'],
                      'downgraded': report['downgradedCount'],
                      'report': os.path.abspath(args.out).replace('\\', '/')},
                     ensure_ascii=False))
    return 0


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    raise SystemExit(main())
