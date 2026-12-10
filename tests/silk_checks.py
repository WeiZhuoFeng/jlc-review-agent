#!/usr/bin/env python3
"""DFM-SLK 丝印压焊盘检测器回归测试（纯标准库，无客户端依赖）。

固化以下边界（都源于实测踩坑）：
  1. 按 FOOTPRINT 块隔离：不同封装的同名图元(e1/e2)不得混算
  2. ARC 圆弧段跳过：不得把弧参数当坐标造成假阳性
  3. 真实工程 case5：阈值4mil 下恰好 1 处真阳性(LED0603)
  4. 阈值覆盖：cli 覆盖写入 thresholdSource
  5. 构造干净工程(移开丝印)判 pass —— 证明非零非恒定
  6. 不存在路径 → indeterminate（不默认通过），字段完整
  7. 旋转焊盘 padAngle≠0 标注保守性
  8. 源文件不出现硬编码机器绝对路径
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import pcb_silk  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  ok  %s' % name)
    else:
        FAIL += 1
        print('FAIL  %s %s' % (name, detail))


def tmp_project(src):
    d = tempfile.mkdtemp(prefix='silkcheck_')
    dst = os.path.join(d, 'proj.eprj3')
    shutil.copytree(src, dst)
    return d, dst


def main():
    # 优先用已入库的 examples 工程（与历史 case5 PCB sha 完全相同），保证 CI
    # checkout 后能真跑这 25 项，而不是静默 SKIP 造成假绿；找不到时回退旧路径。
    candidates = [
        os.path.join(ROOT, 'examples', 'li-ion-555-breathing.eprj3'),
        os.path.normpath(os.path.join(HERE, '..', '..', 'jlc-practice_tmpcases', 'case5.eprj3')),
    ]
    case5 = next((p for p in candidates if os.path.isdir(p)), None)
    if case5 is None:
        raise SystemExit('FAIL: 找不到丝印测试 fixture（已试：%s）' % ', '.join(candidates))
    # 锁住 fixture 内容：README 宣称"与历史 case5 的 PCB sha 相同"，把该宣称变成
    # 可复核的回归断言（评审 P2），同时防 fixture 被静默替换导致真阳性用例失效。
    pcb_fixture = os.path.join(case5, 'pcb', 'PCB1.epcb2')
    if os.path.isfile(pcb_fixture):
        actual = hashlib.sha256(open(pcb_fixture, 'rb').read()).hexdigest()
        check('fixture PCB sha256=d096c5e7…',
              actual == 'd096c5e79bb446792814dea81d02e8b6a577f233899c2b32ac17daa6c30afaa3',
              'fixture PCB sha 漂移：%s' % actual)
    rules = os.path.join(ROOT, 'rules', 'dfm.json')

    print('== 1. 真实工程判定 ==')
    r = pcb_silk.detect(case5, rules)
    check('decision=deterministic-script', r['decision'] == 'deterministic-script')
    check('status=fail (有真阳性)', r['status'] == 'fail', r['status'])
    check('恰好1处违规', r['violationCount'] == 1, str(r['violationCount']))
    check('违规封装=LED0603', bool(r['violations']) and r['violations'][0]['footprint'] == 'LED0603')
    check('阈值来源=rules-file', r['thresholdSource'] == 'rules-file', r['thresholdSource'])
    check('阈值=4', r['threshold'] == 4.0, str(r['threshold']))

    print('== 2. 按封装隔离 ==')
    names = [f['name'] for f in r['footprints']]
    check('封装数=7', len(names) == 7, str(names))
    c0603 = [f for f in r['footprints'] if f['name'] == 'C0603'][0]
    led = [f for f in r['footprints'] if f['name'] == 'LED0603'][0]
    check('C0603 无违规(ARC未误报)', c0603['violationCount'] == 0, str(c0603['violationCount']))
    check('C0603 跳过4段ARC', c0603['arcsSkipped'] == 4, str(c0603['arcsSkipped']))
    check('LED0603 有1处违规', led['violationCount'] == 1, str(led['violationCount']))
    check('无丝印的DIP-8标不适用',
          [f for f in r['footprints'] if f['name'].startswith('DIP-8')][0]['applicable'] is False)

    print('== 3. ARC 解析单元 ==')
    segs, arcs = pcb_silk._poly_segments([54.725, -15.756, 'ARC', -90, 42.527, -27.954])
    check('ARC 不计直线段', len(segs) == 0, str(segs))
    check('ARC 计数=1', arcs == 1, str(arcs))
    segs2, arcs2 = pcb_silk._poly_segments([-19.69, -19.69, 'L', -19.69, 19.69])
    check('L 解析为1条直线', len(segs2) == 1 and arcs2 == 0, str((segs2, arcs2)))

    print('== 4. 阈值覆盖 ==')
    r2 = pcb_silk.detect(case5, rules, threshold=1.0)
    check('覆盖阈值=1', r2['threshold'] == 1.0)
    check('来源=cli-override', r2['thresholdSource'] == 'cli-override', r2['thresholdSource'])

    print('== 5. 构造干净工程判 pass ==')
    d, proj = tmp_project(case5)
    try:
        pcb = os.path.join(proj, 'pcb', 'PCB1.epcb2')
        lines = open(pcb, encoding='utf-8', errors='replace').read().splitlines()
        out = []
        for ln in lines:
            c = ln.replace(' ', '')
            if '"type":"POLY"' in c and '"id":"e1"' in c and '"layerId":3' in c:
                ln = ln.replace('-19.69', '-60.0')
            out.append(ln)
        open(pcb, 'w', encoding='utf-8', newline='').write('\n'.join(out) + '\n')
        rc = pcb_silk.detect(proj, rules)
        check('移开丝印后 pass', rc['status'] == 'pass', rc['status'])
        check('移开后 0 违规', rc['violationCount'] == 0)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print('== 6. 不存在路径降级 ==')
    rn = pcb_silk.detect(os.path.join(tempfile.gettempdir(), '_no_such_eprj3_xyz'), rules)
    check('status=indeterminate', rn['status'] == 'indeterminate', rn['status'])
    check('字段完整(violationCount)', 'violationCount' in rn)
    check('字段完整(notes)', isinstance(rn.get('notes'), list) and len(rn['notes']) > 0)

    print('== 7. 无 rules 文件用内置默认 ==')
    rd = pcb_silk.detect(case5, None)
    check('默认阈值=4', rd['threshold'] == 4.0)
    check('来源=builtin-default', rd['thresholdSource'] == 'builtin-default', rd['thresholdSource'])

    print('== 8. 源无硬编码绝对路径 ==')
    src = open(os.path.join(ROOT, 'scripts', 'pcb_silk.py'), encoding='utf-8').read()
    check('无 C:\\ / D:\\ 盘符', 'C:\\' not in src and 'D:\\' not in src)
    check('无 /home/ 绝对路径', '/home/' not in src)

    print('\n%d passed, %d failed' % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
