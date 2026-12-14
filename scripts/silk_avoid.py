#!/usr/bin/env python3
"""pcb.silkAvoid：本地确定性丝印避让（只改封装内 .epcb2 的 POLY 坐标）。

为什么是本地文件改，而不是画布 API：实测（2026-12-14，bridge 4.1.128）画布级
`pcb_PrimitiveLine.getAll()` 只有铜层导线（层 1/2），`pcb_PrimitivePolyline.getAll()`
只有板框（层 11），`pcb_PrimitiveString.getAll()` 为空 —— 封装内丝印 POLY 不暴露为
画布级图元，画布 beta 写 API 管不到它。因此本 op 直接改本地 .epcb2 文本，并**必须**
用同一份 `pcb_silk.detect()` 复检，违规数不下降就不算成功。

三条硬约束：
  1. 宁可不改也不猜测：含 ARC 段的丝印跳过并记账；找不到可行平移向量就报错。
  2. 最小 diff：只替换目标行 `"path":[...]`，不重排、不重写整个文件。
  3. 不认「写了文件」：落盘判据是 sha256 变化 + 复检违规数下降。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcb_silk  # noqa: E402

PATH_RE = re.compile(r'"path":\[[^\]]*\]')
AXES = [(-1, 0), (1, 0), (0, -1), (0, 1)]


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _file_state(path: str):
    return {'size': os.path.getsize(path), 'sha256': _sha256_file(path)}


def _candidate_shift(segs, rects, half, threshold, margin, max_shift):
    """有限候选搜索：4 个轴向 × 递增步长，取第一个让所有线段都离开所有焊盘的平移。

    纯确定性；找不到就返回 None（调用方报错，绝不假装成功）。
    """
    need = half + threshold + margin
    step = max(1.0, need)
    steps = 1
    while steps * step <= max_shift and steps <= 24:
        dist = steps * step
        for ax, ay in AXES:
            dx, dy = ax * dist, ay * dist
            shifted = [(x1 + dx, y1 + dy, x2 + dx, y2 + dy)
                       for (x1, y1, x2, y2) in segs]
            worst = min(pcb_silk._seg_rect_distance(s, r)
                        for s in shifted for r in rects)
            if worst >= need:
                return dx, dy
        steps += 1
    return None


def _locate_poly(lines, footprints, uuid, silk_id):
    """在指定 FOOTPRINT 块的行范围内找 POLY(id=silk_id)，返回 (line_index, path, attr)。"""
    for fp in footprints:
        if fp['uuid'] != uuid:
            continue
        s, e = fp['lineRange']
        for i in range(s, e + 1):
            if i >= len(lines):
                break
            ps = pcb_silk._split_line(lines[i])
            if not ps or ps[0].get('type') != 'POLY':
                continue
            if str(ps[0].get('id')) != str(silk_id):
                continue
            attr = ps[1] if len(ps) > 1 else {}
            path = attr.get('path')
            if isinstance(path, list):
                return i, path, attr
    return None, None, None


def apply_silk_avoid(project: str, pcb_file: str | None = None,
                     margin: float = 2.0, max_shift: float = 400.0) -> dict:
    """执行避让；返回结构化结果（含落盘证据与复检数字）。"""
    before = pcb_silk.detect(project)
    n_before = before['violationCount']
    out = {
        'op': 'pcb.silkAvoid', 'status': 'no-violations',
        'threshold': before['threshold'], 'margin': margin,
        'beforeViolations': n_before, 'afterViolations': n_before,
        'shifts': [], 'skipped': [], 'diskChanged': None,
    }
    if n_before == 0:
        out['note'] = '检测无违规，未写文件（不制造无意义落盘）'
        return out

    files = {os.path.basename(p): p for p in pcb_silk.find_pcb_files(project)}
    groups: dict = {}
    for v in before['violations']:
        name = v['pcb']
        if pcb_file and name != pcb_file:
            continue
        groups.setdefault((name, v['footprintUuid'], str(v['silkId'])), []).append(v)
    if not groups:
        out['status'] = 'not-applicable'
        out['note'] = '没有匹配指定 pcbFile 的违规'
        return out

    threshold = before['threshold']
    for key in sorted(groups):
        name, uuid, silk_id = key
        path_file = files.get(name)
        if not path_file:
            out['skipped'].append({'silkId': silk_id, 'reason': 'pcb file not found'})
            continue
        with open(path_file, encoding='utf-8', errors='replace', newline='') as f:
            lines = f.read().splitlines(keepends=True)
        footprints = pcb_silk.parse_footprints(path_file)
        idx, path, attr = _locate_poly(lines, footprints, uuid, silk_id)
        if idx is None:
            out['skipped'].append({'silkId': silk_id, 'reason': 'POLY not found in footprint block'})
            continue
        fp = next((x for x in footprints if x['uuid'] == uuid), None)
        segs, arcs = pcb_silk._poly_segments(path)
        if arcs or not segs:
            out['skipped'].append({'silkId': silk_id,
                                  'reason': 'ARC/无直线段，语义未公开，保守跳过'})
            continue
        rects = [pcb_silk._pad_rect(p) for p in (fp or {}).get('pads', [])]
        if not rects:
            out['skipped'].append({'silkId': silk_id, 'reason': 'no pads in footprint'})
            continue
        half = float(pcb_silk._num(attr.get('width'), 0.0)) / 2.0
        shift = _candidate_shift(segs, rects, half, threshold, margin, max_shift)
        if shift is None:
            raise RuntimeError('找不到可行平移向量：silk=%s/%s（max_shift=%s）'
                               % (uuid, silk_id, max_shift))
        dx, dy = shift
        new_path = []
        for item in path:
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                # path 形如 [x1,y1,"L",x2,y2]：数值按 x,y 交替平移
                numeric_count = sum(1 for x in new_path if isinstance(x, (int, float))
                                    and not isinstance(x, bool))
                # 消除浮点累加尾巴（如 -1.6900000000000013），与源文件精度一致
                new_path.append(round(item + (dx if numeric_count % 2 == 0 else dy), 4))
            else:
                new_path.append(item)
        m = PATH_RE.search(lines[idx])
        if not m:
            out['skipped'].append({'silkId': silk_id, 'reason': 'path field not found in raw line'})
            continue
        state_before = _file_state(path_file)
        replacement = '"path":' + json.dumps(new_path, separators=(',', ':'),
                                             ensure_ascii=False)
        lines[idx] = lines[idx][:m.start()] + replacement + lines[idx][m.end():]
        with open(path_file, 'w', encoding='utf-8', newline='') as f:
            f.write(''.join(lines))
        state_after = _file_state(path_file)
        if state_after['sha256'] == state_before['sha256']:
            raise RuntimeError('丝印避让未落盘：%s SHA-256 未变' % name)
        out['shifts'].append({
            'pcb': name, 'footprintUuid': uuid, 'silkId': silk_id,
            'dx': dx, 'dy': dy, 'pathBefore': path, 'pathAfter': new_path,
        })
        # 完整 sha + 相对路径供 apply.py 的 restore 三方比对使用（非破坏性新增字段）
        rec = {
            'path': os.path.relpath(os.path.abspath(path_file),
                                    os.path.abspath(project)).replace('\\', '/'),
            'action': 'content',
            'sha256Before': state_before['sha256'],
            'sha256After': state_after['sha256'],
            'sizeBefore': state_before['size'], 'sizeAfter': state_after['size'],
        }
        out['diskChanged'] = {
            'pcb': name,
            'shaBefore': state_before['sha256'][:12],
            'shaAfter': state_after['sha256'][:12],
            'sizeBefore': state_before['size'], 'sizeAfter': state_after['size'],
            'sizeDelta': state_after['size'] - state_before['size'],
            'fullShaBefore': state_before['sha256'], 'fullShaAfter': state_after['sha256'],
            'path': rec['path'],
        }
        out.setdefault('writes', []).append(rec)

    after = pcb_silk.detect(project)
    out['afterViolations'] = after['violationCount']
    if not out['shifts']:
        out['status'] = 'no-change'
        out['note'] = '所有违规丝印均被保守跳过，未写文件'
        return out
    if out['afterViolations'] >= n_before:
        raise RuntimeError('丝印避让复检未通过：违规数 %d → %d（写了文件但业务未改善）'
                           % (n_before, out['afterViolations']))
    out['status'] = 'applied' if out['afterViolations'] == 0 else 'partial'
    if out['status'] == 'partial':
        out['note'] = '违规数下降但未清零，剩余项需人工复核（不谎称全修）'
    return out
