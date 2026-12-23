#!/usr/bin/env python3
"""本地丝印压焊盘检测（DFM-SLK，deterministic-script）。

只读解析嘉立创 EDA 的 .epcb2 工程文件，检测丝印几何是否压到焊盘。
不打开/不修改工程，不调用客户端，不改任何工程文件。

判定口径（见 rules/dfm.json 的 DFM-SLK）：
  - decision = deterministic-script，authority = local-script
  - 结果可作为通过/失败依据（不同于本地 drc.js 的 advisory）
  - 阈值 = silkscreenToPad（mil），默认 4，可用 --threshold 覆盖并写入证据

坐标可靠性（关键，勿删）：
  .epcb2 由若干 DOCHEAD 块组成。FOOTPRINT 块内含【封装局部坐标】的
  PAD(centerX/centerY/width/height) 与丝印 POLY(layerId 3 顶/4 底, path=[x,y,"L",x,y,...], width)。
  丝印压焊盘是【封装内部】的相对关系，刚体变换(平移/旋转)不改变它，
  因此直接在封装局部坐标系判定即可，无需 COMPONENT 的绝对坐标。
  ——这点很重要：早期原型把不同 FOOTPRINT 块里同名图元(e1/e2…在不同封装中重复)
     混在一起比较，才产生 41 处假阳性。本实现严格按 FOOTPRINT 块隔离。

用法：
  python scripts/pcb_silk.py --project <x.eprj3> [--rules rules/dfm.json] \
      [--threshold 4] [--json] [--out <result.json>]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SILK_LAYERS = (3, 4)  # 3=顶层丝印, 4=底层丝印


# --------------------------------------------------------------------------
# .epcb2 解析
# --------------------------------------------------------------------------
def _split_line(line: str) -> list[dict]:
    """一行形如 {...}||{...}，拆成对象列表；解析失败的段忽略。"""
    out = []
    for seg in line.strip().strip('|').split('||'):
        seg = seg.strip()
        if not seg.startswith('{'):
            continue
        try:
            out.append(json.loads(seg))
        except (ValueError, TypeError):
            continue
    return out


def _load_rules(rules_path: str | None, override: float | None) -> tuple[float, str]:
    """返回 (阈值, 来源说明)。缺省 4 mil。"""
    default = 4.0
    source = 'builtin-default'
    if rules_path and os.path.isfile(rules_path):
        try:
            with open(rules_path, encoding='utf-8') as f:
                doc = json.load(f)
            th = (doc.get('thresholds') or {}).get('silkscreenToPad')
            if isinstance(th, (int, float)):
                default = float(th)
                source = 'rules-file'
        except (ValueError, OSError):
            pass
    if override is not None:
        return float(override), 'cli-override'
    return default, source


def find_pcb_files(project: str) -> list[str]:
    pcb_dir = os.path.join(project, 'pcb')
    if not os.path.isdir(pcb_dir):
        return []
    return sorted(
        os.path.join(pcb_dir, n) for n in os.listdir(pcb_dir)
        if n.endswith('.epcb2') and os.path.isfile(os.path.join(pcb_dir, n))
    )


def parse_footprints(pcb_path: str) -> list[dict]:
    """解析 .epcb2，按 DOCHEAD 切成块，返回 FOOTPRINT 块列表。"""
    with open(pcb_path, encoding='utf-8', errors='replace') as f:
        lines = f.read().splitlines()
    parsed = [_split_line(ln) for ln in lines]
    starts = [i for i, ps in enumerate(parsed) if ps and ps[0].get('type') == 'DOCHEAD']
    starts.append(len(parsed))

    footprints = []
    for bi in range(len(starts) - 1):
        s, e = starts[bi], starts[bi + 1]
        head = parsed[s][1] if len(parsed[s]) > 1 else {}
        if head.get('docType') != 'FOOTPRINT':
            continue
        uuid = head.get('uuid')
        name, pads, silk = '', [], []
        for i in range(s, e):
            ps = parsed[i]
            if not ps:
                continue
            typ = ps[0].get('type')
            attr = ps[1] if len(ps) > 1 else {}
            if typ == 'ATTR' and attr.get('key') == 'Footprint':
                name = attr.get('value') or name
            elif typ == 'PAD':
                pad = _parse_pad(ps[0].get('id'), attr)
                if pad:
                    pad['padAngle'] = _num(attr.get('padAngle'), 0.0)
                    pads.append(pad)
            elif typ == 'POLY' and attr.get('layerId') in SILK_LAYERS:
                segs, arcs = _poly_segments(attr.get('path'))
                if segs or arcs:
                    silk.append({
                        'id': ps[0].get('id'),
                        'layerId': attr.get('layerId'),
                        'width': _num(attr.get('width'), 0.0),
                        'segments': segs,
                        'arcsSkipped': arcs,
                    })
        footprints.append({
            'index': bi, 'uuid': uuid, 'name': name,
            'pads': [p for p in pads if p], 'silk': silk,
            'lineRange': [s, e - 1],
        })
    return footprints


def _num(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _parse_pad(pid: str, attr: dict) -> dict | None:
    cx = attr.get('centerX')
    cy = attr.get('centerY')
    if cx is None or cy is None:
        return None
    dp = attr.get('defaultPad') or {}
    return {
        'id': pid,
        'num': attr.get('num'),
        'cx': _num(cx, 0.0), 'cy': _num(cy, 0.0),
        'w': _num(dp.get('width'), 0.0), 'h': _num(dp.get('height'), 0.0),
        'shape': dp.get('padType'),
        'layerId': attr.get('layerId'),
    }


def _poly_segments(path) -> tuple[list[tuple[float, float, float, float]], int]:
    """解析 POLY.path → (直线段列表, 被跳过的圆弧段数)。

    path 是命令式序列：
      - 直线段: [x1, y1, "L", x2, y2, ...]
      - 圆弧段: [x1, y1, "ARC", <弧参数>, x2, y2, ...]  ("ARC" 后到终点前是半径/角度等参数)

    "ARC" 的弧参数语义在公开文档中未定义，按诚信红线不做几何猜测：
    跳过圆弧段并计数（写进证据），只用可确定的直线段判定。这样可能漏报弧线压焊盘，
    但绝不误报——宁可 indeterminate 也不造假阳性。
    """
    if not isinstance(path, list):
        return [], 0
    segs: list[tuple[float, float, float, float]] = []
    arcs = 0
    i = 0
    cur: tuple[float, float] | None = None
    while i < len(path):
        x = path[i]
        if isinstance(x, str):
            cmd = x.upper()
            i += 1
            if cmd == 'L':
                if i + 1 < len(path):
                    nx, ny = path[i], path[i + 1]
                    if isinstance(nx, (int, float)) and isinstance(ny, (int, float)):
                        nxt = (float(nx), float(ny))
                        if cur is not None and cur != nxt:
                            segs.append((cur[0], cur[1], nxt[0], nxt[1]))
                        cur = nxt
                        i += 2
            elif cmd == 'ARC':
                arcs += 1
                # "ARC" 后跟若干参数 + 终点。取最后两个数值作为终点以维持 cur 连续，
                # 但该弧线本身不产生判定线段（不误报）。
                nums = [(j, path[j]) for j in range(i, len(path))
                        if isinstance(path[j], (int, float))]
                if len(nums) >= 2:
                    nx, ny = nums[-2][1], nums[-1][1]
                    cur = (float(nx), float(ny))
                    i = nums[-1][0] + 1
                else:
                    break
            else:
                # 未知命令：保守停止，不猜
                break
        else:
            # 独立的坐标对（无显式命令）：视为上一命令的延续点
            if i + 1 < len(path) and isinstance(path[i + 1], (int, float)):
                nxt = (float(x), float(path[i + 1]))
                if cur is not None and cur != nxt:
                    segs.append((cur[0], cur[1], nxt[0], nxt[1]))
                cur = nxt
                i += 2
            else:
                i += 1
    return segs, arcs


# --------------------------------------------------------------------------
# 几何判定
# --------------------------------------------------------------------------
def _point_rect_distance(px: float, py: float, rect: tuple[float, float, float, float]) -> float:
    """点到轴对齐矩形的距离（矩形内为 0）。rect=(xmin,ymin,xmax,ymax)。"""
    xmin, ymin, xmax, ymax = rect
    dx = max(xmin - px, 0.0, px - xmax)
    dy = max(ymin - py, 0.0, py - ymax)
    return math.hypot(dx, dy)


def _seg_rect_distance(s: tuple[float, float, float, float],
                       rect: tuple[float, float, float, float],
                       samples: int = 24) -> float:
    """线段到矩形的最小距离。用密集采样近似——对 mil 级几何足够且与线宽叠加后保守。"""
    x1, y1, x2, y2 = s
    best = float('inf')
    for k in range(samples + 1):
        t = k / samples
        px = x1 + (x2 - x1) * t
        py = y1 + (y2 - y1) * t
        d = _point_rect_distance(px, py, rect)
        if d < best:
            best = d
    return best


def _pad_rect(pad: dict) -> tuple[float, float, float, float]:
    """焊盘轴对齐外接矩形。默认 padAngle=0（R/0603 等），旋转焊盘会在 pad 上带 padAngle。"""
    hw, hh = pad['w'] / 2.0, pad['h'] / 2.0
    return (pad['cx'] - hw, pad['cy'] - hh, pad['cx'] + hw, pad['cy'] + hh)


def detect(project: str, rules_path: str | None = None,
           threshold: float | None = None) -> dict:
    """主入口：返回结构化检测结果。纯只读。"""
    threshold, threshold_source = _load_rules(rules_path, threshold)
    result: dict = {
        'rule': 'DFM-SLK',
        'name': '丝印压焊盘',
        'decision': 'deterministic-script',
        'authority': 'local-script',
        'units': 'mil',
        'threshold': threshold,
        'thresholdSource': threshold_source,
        'coordBasis': 'footprint-local (rigid-transform invariant)',
        'status': 'not-applicable',
        'pcbFiles': [], 'footprints': [], 'violations': [],
        'violationCount': 0, 'notes': [],
    }
    files = find_pcb_files(project)
    if not files:
        result['status'] = 'indeterminate'
        result['notes'].append('未找到 .epcb2 文件，无法判定（不默认通过）')
        return result

    for pcb in files:
        result['pcbFiles'].append(os.path.basename(pcb))
        for fp in parse_footprints(pcb):
            pads = fp['pads']
            silk = fp['silk']
            fp_entry = {
                'uuid': fp['uuid'], 'name': fp['name'],
                'padCount': len(pads), 'silkPolyCount': len(silk),
                'violationCount': 0,
            }
            # 没有丝印几何或没有焊盘的封装：不适用（not-applicable），不判通过
            if not pads or not silk:
                fp_entry['applicable'] = False
                result['footprints'].append(fp_entry)
                continue
            fp_entry['applicable'] = True
            fp_entry['arcsSkipped'] = sum(s.get('arcsSkipped', 0) for s in silk)
            fp_entry['segmentsChecked'] = sum(len(s['segments']) for s in silk)
            rotated_pads = [p for p in pads if abs(p.get('padAngle', 0.0)) > 0.01]
            fp_entry['rotatedPads'] = len(rotated_pads)
            if rotated_pads:
                result['notes'].append(
                    '%s/%s: 含 %d 个旋转焊盘(padAngle≠0)，AABB 外接矩形偏保守，可能误报，请人工复核'
                    % (fp['name'], fp['uuid'], len(rotated_pads)))
            # 适用封装若只有圆弧丝印、没有任何可判定直线段 → 整体 indeterminate，不判 pass
            if fp_entry['segmentsChecked'] == 0 and fp_entry['arcsSkipped'] > 0:
                result['notes'].append(
                    '%s/%s: 丝印全部为圆弧(%d段)，无可判定直线段，本封装不判 pass'
                    % (fp['name'], fp['uuid'], fp_entry['arcsSkipped']))
            for seg in silk:
                half = seg['width'] / 2.0
                if seg.get('arcsSkipped'):
                    result['notes'].append(
                        '%s/%s: 丝印 %s 含 %d 段圆弧，语义未公开未参与判定（可能漏报，不误报）'
                        % (fp['name'], fp['uuid'], seg['id'], seg['arcsSkipped']))
                if not seg['segments']:
                    continue
                for pad in pads:
                    # 对每一段丝印线段逐一判定
                    for (x1, y1, x2, y2) in seg['segments']:
                        d = _seg_rect_distance((x1, y1, x2, y2), _pad_rect(pad))
                        # 丝印半宽 + 要求间距 < 到焊盘边缘距离 → 压焊盘
                        if d < half + threshold:
                            result['violations'].append({
                                'pcb': os.path.basename(pcb),
                                'footprint': fp['name'],
                                'footprintUuid': fp['uuid'],
                                'silkId': seg['id'],
                                'silkLayer': seg['layerId'],
                                'silkWidth': seg['width'],
                                'padId': pad['id'],
                                'padNum': pad['num'],
                                'padCenter': [pad['cx'], pad['cy']],
                                'padSize': [pad['w'], pad['h']],
                                'distance': round(d, 3),
                                'required': round(half + threshold, 3),
                            })
            fp_entry['violationCount'] = sum(
                1 for v in result['violations']
                if v['footprintUuid'] == fp['uuid']
            )
            result['footprints'].append(fp_entry)

    result['violationCount'] = len(result['violations'])
    applicable = [f for f in result['footprints'] if f.get('applicable')]
    if not applicable:
        result['status'] = 'indeterminate'
        result['notes'].append('没有封装同时具备丝印几何与焊盘，无法判定')
    elif result['violations']:
        result['status'] = 'fail'
    elif any(f.get('segmentsChecked') == 0 and f.get('arcsSkipped', 0) > 0 for f in applicable):
        # 存在只含圆弧的适用封装，无法对其判定 → 整体不可判 pass
        result['status'] = 'indeterminate'
    else:
        result['status'] = 'pass'
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='本地丝印压焊盘检测（DFM-SLK）', allow_abbrev=False)
    ap.add_argument('--project', required=True, help='.eprj3 工程目录')
    ap.add_argument('--rules', default=os.path.join(REPO_ROOT, 'rules', 'dfm.json'))
    ap.add_argument('--threshold', type=float, default=None, help='覆盖 silkscreenToPad 阈值(mil)')
    ap.add_argument('--out', help='结果 JSON 输出路径')
    ap.add_argument('--json', action='store_true', help='stdout 打印完整 JSON')
    args = ap.parse_args(argv)

    res = detect(args.project, args.rules, args.threshold)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
            f.write('\n')
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print('DFM-SLK: status=%s violations=%d threshold=%s(%s)'
              % (res['status'], res['violationCount'], res['threshold'], res['thresholdSource']))
        print('footprints applicable=%d/%d'
              % (sum(1 for f in res['footprints'] if f.get('applicable')), len(res['footprints'])))
    return 0


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
