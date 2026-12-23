#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pcb_dfm.py — 本地只读 DFM 几何测量（DFM-TRK / CLR / EDG / DRL）。

定位（重要，勿删）：
  - 本脚本只做【几何测量 + 阈值比对】，输出 advisory 线索；
  - rules/dfm.json 对这四项的 decision 仍是 client-drc-authoritative，
    最终 pass/fail 只认 pcb_Drc.check(true,false,false)，本脚本**不覆盖**；
  - 缺几何、缺阈值、单位不明一律 indeterminate，不默认通过；
  - 只读 .epcb2，不打开/不修改工程，不调用客户端。

测量项（mil）：
  trackWidth  铜线最小线宽（LINE.width）
  clearance   不同网络铜对象的最小边缘间距（线段/过孔近似，同一网络跳过）
  minDrill    最小孔直径（VIA.holeDiameter、PAD.hole.width/height）
  copperToEdge 铜对象到板框的最小边缘距离（板框取 OUTLINE 层 POLY）

用法：
  python scripts/pcb_dfm.py --project <x.eprj3> [--rules rules/dfm.json] \
      [--override clearance=8] [--json] [--out <result.json>]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pcb_silk import _split_line, find_pcb_files  # noqa: E402  复用 .epcb2 解析约定

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COPPER_LAYERS = {1, 2} | set(range(15, 47))  # 顶/底 + 内层；过孔跨层单独算
OUTLINE_LAYER = 11
DEFAULT_THRESHOLDS = {
    'trackWidth': 6.0,
    'clearance': 8.0,
    'copperToEdge': 12.0,
    'minDrill': 12.0,
}


def _num(v, default=None):
    try:
        if v is None or isinstance(v, bool):
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------
# 规则
# --------------------------------------------------------------------------
def load_thresholds(rules_path=None):
    th = dict(DEFAULT_THRESHOLDS)
    source = 'builtin-default'
    if rules_path and os.path.isfile(rules_path):
        try:
            with open(rules_path, encoding='utf-8') as f:
                doc = json.load(f)
            raw = doc.get('thresholds') or {}
            for key in list(th):
                val = _num(raw.get(key))
                if val is not None:
                    th[key] = val
            # 老规则文件用 edgeClearance 表示铜到板边距离
            old = _num(raw.get('edgeClearance'))
            if old is not None and 'copperToEdge' not in raw:
                th['copperToEdge'] = old
            units = (doc.get('units') or {}).get('length')
            if units and str(units).lower() != 'mil':
                raise ValueError('不支持的长度单位：%s（本脚本按 mil 计算）' % units)
            source = 'rules-file'
        except (OSError, ValueError) as exc:
            source = 'builtin-default (规则读取失败：%s)' % exc
    return th, source


# --------------------------------------------------------------------------
# .epcb2 解析
# --------------------------------------------------------------------------
def parse_pcb(pcb_path):
    with open(pcb_path, encoding='utf-8', errors='replace') as f:
        parsed = [_split_line(ln) for ln in f.read().splitlines()]
    starts = [i for i, ps in enumerate(parsed) if ps and ps[0].get('type') == 'DOCHEAD']
    starts.append(len(parsed))

    tracks, vias, drills, outline = [], [], [], []
    for bi in range(len(starts) - 1):
        for i in range(starts[bi], starts[bi + 1]):
            ps = parsed[i]
            if not ps:
                continue
            typ = ps[0].get('type')
            attr = ps[1] if len(ps) > 1 else {}
            if typ == 'LINE' and _num(attr.get('layerId')) in COPPER_LAYERS:
                x1, y1 = _num(attr.get('startX')), _num(attr.get('startY'))
                x2, y2 = _num(attr.get('endX')), _num(attr.get('endY'))
                w = _num(attr.get('width'))
                if None not in (x1, y1, x2, y2) and w is not None and w > 0:
                    tracks.append({
                        'id': ps[0].get('id'), 'layer': int(attr['layerId']),
                        'net': attr.get('netName') or '', 'width': w,
                        'seg': (x1, y1, x2, y2),
                    })
            elif typ == 'VIA':
                hd = _num(attr.get('holeDiameter'))
                vd = _num(attr.get('viaDiameter'))
                cx, cy = _num(attr.get('centerX')), _num(attr.get('centerY'))
                if hd and hd > 0:
                    drills.append({'id': ps[0].get('id'), 'kind': 'via', 'value': hd})
                if vd and vd > 0 and None not in (cx, cy):
                    vias.append({
                        'id': ps[0].get('id'), 'net': attr.get('netName') or '',
                        'center': (cx, cy), 'radius': vd / 2.0,
                    })
            elif typ == 'PAD':
                hole = attr.get('hole') or {}
                for key in ('width', 'height'):
                    val = _num(hole.get(key))
                    if val and val > 0:
                        drills.append({'id': ps[0].get('id'),
                                       'kind': 'pad-hole-%s' % key, 'value': val})
            elif typ == 'POLY' and _num(attr.get('layerId')) == OUTLINE_LAYER \
                    and attr.get('polyType') == 'BOARD_OUTLINE':
                segs = outline_segments(attr.get('path'))
                if segs:
                    outline = segs
    return {'tracks': tracks, 'vias': vias, 'drills': drills, 'outline': outline}


def outline_segments(path):
    """把板框 POLY.path 转成线段列表；只支持矩形 R 与显式点列 M/L/Z。"""
    if not isinstance(path, list) or not path:
        return []
    if path[0] == 'R':
        nums = [_num(v) for v in path[1:] if not isinstance(v, str)]
        nums = [v for v in nums if v is not None]
        if len(nums) < 4:
            return []
        xs, ys = nums[0::2], nums[1::2]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        if x0 == x1 or y0 == y1:
            return []
        return [(x0, y0, x1, y0), (x1, y0, x1, y1),
                (x1, y1, x0, y1), (x0, y1, x0, y0)]
    pts = []
    for token in path:
        if isinstance(token, (int, float)):
            pts.append(float(token))
    if len(pts) < 4 or len(pts) % 2:
        return []
    pairs = [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
    if len(pairs) < 2:
        return []
    if 'Z' in path or pairs[0] != pairs[-1]:
        pairs.append(pairs[0])
    return [(pairs[i][0], pairs[i][1], pairs[i + 1][0], pairs[i + 1][1])
            for i in range(len(pairs) - 1)]


# --------------------------------------------------------------------------
# 几何
# --------------------------------------------------------------------------
def point_seg_distance(px, py, seg):
    x1, y1, x2, y2 = seg
    dx, dy = x2 - x1, y2 - y1
    den = dx * dx + dy * dy
    if den == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / den))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _cross(ax, ay, bx, by):
    return ax * by - ay * bx


def seg_seg_distance(a, b):
    x1, y1, x2, y2 = a
    x3, y3, x4, y4 = b
    r = (x2 - x1, y2 - y1)
    s = (x4 - x3, y4 - y3)
    den = _cross(r[0], r[1], s[0], s[1])
    qmp = (x3 - x1, y3 - y1)
    if den != 0:
        t = _cross(qmp[0], qmp[1], s[0], s[1]) / den
        u = _cross(qmp[0], qmp[1], r[0], r[1]) / den
        if 0 <= t <= 1 and 0 <= u <= 1:
            return 0.0
    candidates = [
        point_seg_distance(x1, y1, b), point_seg_distance(x2, y2, b),
        point_seg_distance(x3, y3, a), point_seg_distance(x4, y4, a),
    ]
    return min(candidates)


def _measure(geo, th):
    """返回 (metrics, violations)；不写死结论，判定权留客户端 DRC。"""
    metrics, violations = {}, []

    def add(rule, metric, value, threshold, target):
        violations.append({'rule': rule, 'metric': metric, 'value': round(value, 4),
                           'threshold': threshold, 'target': target, 'kind': 'advisory'})

    tracks = geo['tracks']
    if tracks:
        narrow = [t for t in tracks if t['width'] < th['trackWidth']]
        metrics['trackWidth'] = {
            'measuredMin': round(min(t['width'] for t in tracks), 4),
            'threshold': th['trackWidth'], 'count': len(tracks),
            'breachCount': len(narrow), 'status': 'advisory' if narrow else 'measured',
        }
        for t in narrow[:20]:
            add('DFM-TRK', 'trackWidth', t['width'], th['trackWidth'], t['id'])
    else:
        metrics['trackWidth'] = {'status': 'indeterminate', 'reason': '无铜线几何'}

    # 最小孔：VIA 与 PAD 孔一起取最小值
    if geo['drills']:
        small = [d for d in geo['drills'] if d['value'] < th['minDrill']]
        metrics['minDrill'] = {
            'measuredMin': round(min(d['value'] for d in geo['drills']), 4),
            'threshold': th['minDrill'], 'count': len(geo['drills']),
            'breachCount': len(small), 'status': 'advisory' if small else 'measured',
        }
        for d in small[:20]:
            add('DFM-DRL', 'minDrill', d['value'], th['minDrill'],
                '%s(%s)' % (d['id'], d['kind']))
    else:
        metrics['minDrill'] = {'status': 'indeterminate', 'reason': '无孔几何'}

    outline = geo['outline']
    edge_copper = []
    for t in tracks:
        if outline:
            d = min(seg_seg_distance(t['seg'], o) for o in outline) - t['width'] / 2.0
            edge_copper.append((max(0.0, d), t['id']))
    for v in geo['vias']:
        if outline:
            cx, cy = v['center']
            d = min(point_seg_distance(cx, cy, o) for o in outline) - v['radius']
            edge_copper.append((max(0.0, d), v['id']))
    if edge_copper:
        near = [(d, tid) for d, tid in edge_copper if d < th['copperToEdge']]
        metrics['copperToEdge'] = {
            'measuredMin': round(min(d for d, _ in edge_copper), 4),
            'threshold': th['copperToEdge'], 'count': len(edge_copper),
            'breachCount': len(near), 'status': 'advisory' if near else 'measured',
        }
        for d, tid in near[:20]:
            add('DFM-EDG', 'copperToEdge', d, th['copperToEdge'], tid)
    else:
        metrics['copperToEdge'] = {
            'status': 'indeterminate',
            'reason': '缺少板框 OUTLINE 几何或缺少铜对象' if not outline else '无铜对象',
        }

    # 不同网络的铜对象边缘间距（近似：线段/圆）
    objects = []
    for t in tracks:
        objects.append((t['net'], t['layer'], t['seg'], t['width'] / 2.0, t['id']))
    for v in geo['vias']:
        objects.append((v['net'], None, v['center'], v['radius'], v['id']))
    gap = None
    gap_pair = None
    close = []
    for i in range(len(objects)):
        ni, li, gi, ri, idi = objects[i]
        for j in range(i + 1, len(objects)):
            nj, lj, gj, rj, idj = objects[j]
            if ni and ni == nj:  # 同网跳过；空网络名无法确认，按异网保守处理
                continue
            if li is not None and lj is not None and li != lj:
                continue
            if isinstance(gi[0], tuple):  # 避免误判，本实现 seg 恒为 4 元组
                continue
            raw = seg_seg_distance(gi, gj) if len(gi) == 4 and len(gj) == 4 \
                else seg_seg_distance((gi[0], gi[1], gi[0], gi[1]),
                                      (gj[0], gj[1], gj[0], gj[1]))
            d = max(0.0, raw - ri - rj)
            if gap is None or d < gap:
                gap, gap_pair = d, (idi, idj)
            if d < th['clearance']:
                close.append((d, idi, idj))
    if gap is not None:
        metrics['clearance'] = {
            'measuredMin': round(gap, 4), 'threshold': th['clearance'],
            'count': len(objects), 'breachCount': len(close),
            'status': 'advisory' if close else 'measured',
            'method': 'AABB-free segment/circle approximation (not authoritative)',
        }
        for d, a, b in close[:20]:
            add('DFM-CLR', 'clearance', d, th['clearance'], '%s ↔ %s' % (a, b))
    else:
        metrics['clearance'] = {'status': 'indeterminate', 'reason': '铜对象不足，无法配对'}
    return metrics, violations


def detect(project, rules_path=None, overrides=None):
    th, source = load_thresholds(rules_path)
    for key, val in (overrides or {}).items():
        if key in th and _num(val) is not None:
            th[key] = float(val)
            source = 'cli-override'
    pcbs = find_pcb_files(project)
    result = {
        'stage': 'dfm-geometry',
        'schemaVersion': '1.0.0',
        'decision': 'local-readonly-advisory',
        'authority': 'local-script',
        'authoritativeDecision': 'client-drc-authoritative',
        'project': os.path.abspath(project).replace('\\', '/'),
        'pcbFile': pcbs[0].replace('\\', '/') if pcbs else None,
        'units': 'mil',
        'thresholds': th,
        'thresholdSource': source,
        'metrics': {},
        'violations': [],
        'notes': [
            '本地测量只作线索；DFM-CLR/TRK/EDG/DRL 的最终通过/失败只认客户端 pcb_Drc.check。',
            '圆弧段与异形焊盘未展开，间距为线段/圆近似；宁可漏报，不冒充权威判定。',
        ],
    }
    if not pcbs:
        result['status'] = 'indeterminate'
        result['reason'] = 'no-pcb-file'
        return result
    try:
        geo = parse_pcb(pcbs[0])
        metrics, violations = _measure(geo, th)
    except Exception as exc:  # noqa: BLE001 — 测量异常不阻断 inspect，记不可判定
        result.update({'status': 'indeterminate', 'error': str(exc),
                       'reason': 'geometry-parse-failed'})
        return result
    result['metrics'] = metrics
    result['violations'] = violations
    unknown = [k for k, v in metrics.items() if v.get('status') == 'indeterminate']
    if unknown:
        result['status'] = 'indeterminate'
        result['reason'] = 'missing-geometry: ' + ', '.join(unknown)
    else:
        result['status'] = 'advisory'
        result['reason'] = 'local-measurements-only'
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description='本地只读 DFM 几何测量（不判定通过/失败）', allow_abbrev=False)
    ap.add_argument('--project', required=True, help='.eprj3 工程目录')
    ap.add_argument('--rules', default=os.path.join(REPO_ROOT, 'rules', 'dfm.json'))
    ap.add_argument('--override', action='append', default=[], metavar='METRIC=VALUE',
                    help='覆盖阈值，可重复，如 --override clearance=8')
    ap.add_argument('--out', help='结果 JSON 输出路径')
    ap.add_argument('--json', action='store_true', help='stdout 打印完整 JSON')
    args = ap.parse_args(argv)
    overrides = {}
    for item in args.override:
        if '=' in item:
            k, v = item.split('=', 1)
            overrides[k.strip()] = v.strip()
    res = detect(args.project, args.rules, overrides)
    payload = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(payload + '\n')
    if args.json:
        print(payload)
    else:
        print('status=%s  thresholds=%s  violations=%d' % (
            res['status'], res['thresholds'], len(res['violations'])))
    return 0 if res['status'] != 'indeterminate' else 1


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
