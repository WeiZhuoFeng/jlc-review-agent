#!/usr/bin/env python3
"""三个 PCB 解锁 op 的回归（纯标准库，无客户端依赖）。

固化边界：
  1. pcb.silkAvoid 在真实 fixture 上把违规数打到 0，且必须复检 + 落盘 sha 变化
  2. 最小 diff（只改目标行 path）、幂等、ARC/无解时保守跳过或报错
  3. 三个 op 的 handler 都不是 _not_implemented，参数校验严格
  4. 客户端 op 不认 API 返回值：fake 会话返回 saved=true 但磁盘未变时必须报错
  5. 生成的 JS 必须显式 save、读回校验与一致性等待
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import apply  # noqa: E402
import pcb_silk  # noqa: E402
import silk_avoid  # noqa: E402
import plan  # noqa: E402
import report  # noqa: E402

PASS = 0
FAIL = 0
FIXTURE = os.path.join(ROOT, 'examples', 'li-ion-555-breathing.eprj3')


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  ok  %s' % name)
    else:
        FAIL += 1
        print('FAIL  %s %s' % (name, detail))


def tmp_project():
    d = tempfile.mkdtemp(prefix='pcbops_')
    dst = os.path.join(d, 'proj.eprj3')
    shutil.copytree(FIXTURE, dst)
    return d, dst


def pcb_path(proj):
    return os.path.join(proj, 'pcb', 'PCB1.epcb2')


def sha(p):
    return silk_avoid._sha256_file(p)


def test_silk_avoid_real_fixture():
    d, proj = tmp_project()
    try:
        p = pcb_path(proj)
        before = pcb_silk.detect(proj)
        check('fixture 起始有 1 处丝印违规',
              before['status'] == 'fail' and before['violationCount'] == 1)
        raw_before = open(p, encoding='utf-8', errors='replace', newline='').read().splitlines()
        sha_before = sha(p)

        res = silk_avoid.apply_silk_avoid(proj)
        check('silkAvoid 状态 applied', res['status'] == 'applied', res['status'])
        check('复检违规数 1→0',
              res['beforeViolations'] == 1 and res['afterViolations'] == 0)
        check('落盘证据存在', bool(res.get('diskChanged')))
        check('落盘 sha 真的变了', res['diskChanged']['shaBefore'] != res['diskChanged']['shaAfter'])
        check('磁盘 sha 与证据一致', sha(p).startswith(res['diskChanged']['shaAfter']))
        after = pcb_silk.detect(proj)
        check('复检 status=pass', after['status'] == 'pass', after['status'])

        raw_after = open(p, encoding='utf-8', errors='replace', newline='').read().splitlines()
        diff = [(i, a, b) for i, (a, b) in enumerate(zip(raw_before, raw_after)) if a != b]
        check('最小 diff：仅目标行变化', len(diff) == 1, str(len(diff)))
        check('变化行是 POLY e1 且只改 path',
              bool(diff) and '"id":"e1"' in diff[0][1] and '"path":' in diff[0][2]
              and diff[0][1].replace('"path":[-19.69,-19.69,"L",-19.69,19.69]', '') ==
              diff[0][2].replace('"path":[-1.69,-19.69,"L",-1.69,19.69]', ''))
        shift = res['shifts'][0]
        check('平移向量确定性 dx=18 dy=0', shift['dx'] == 18.0 and shift['dy'] == 0.0)
        check('path y 坐标未变',
              shift['pathBefore'][1] == shift['pathAfter'][1]
              and shift['pathBefore'][4] == shift['pathAfter'][4])
        check('path x 坐标按 dx 平移',
              round(shift['pathBefore'][0] + shift['dx'], 4) == shift['pathAfter'][0])
        check('浮点尾巴已消除', all(not (isinstance(x, float) and len(str(x)) > 10)
                                   for x in shift['pathAfter'] if isinstance(x, float)))

        sha_after = sha(p)
        again = silk_avoid.apply_silk_avoid(proj)
        check('幂等：二次调用 no-violations', again['status'] == 'no-violations')
        check('幂等：二次调用不写文件', sha(p) == sha_after
              and again.get('diskChanged') is None)
        d2, proj2 = tmp_project()
        try:
            check('pcbFile 过滤不匹配的返回 not-applicable',
                  silk_avoid.apply_silk_avoid(proj2, pcb_file='NOPE.epcb2')['status']
                  == 'not-applicable')
            check('margin 更大时平移量更大',
                  abs(silk_avoid.apply_silk_avoid(proj2, margin=20.0)['shifts'][0]['dx'])
                  > abs(shift['dx']))
        finally:
            shutil.rmtree(d2, ignore_errors=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_silk_avoid_conservative():
    d, proj = tmp_project()
    try:
        try:
            silk_avoid.apply_silk_avoid(proj, max_shift=1.0)
            check('max_shift 过小应报错', False, '未抛异常')
        except RuntimeError as exc:
            check('max_shift 过小报错不假装成功', '找不到可行平移向量' in str(exc))
        check('无解时文件未被改写', sha(pcb_path(proj)).startswith('d096c5e7'))
        footprints = pcb_silk.parse_footprints(pcb_path(proj))
        lines = open(pcb_path(proj), encoding='utf-8', errors='replace',
                     newline='').read().splitlines(keepends=True)
        idx, path, attr = silk_avoid._locate_poly(lines, footprints,
                                                  'b157e921d148c061', 'e1')
        check('_locate_poly 命中目标 POLY', idx is not None and isinstance(path, list))
        check('目标 POLY 在丝印层 3',
              idx is not None and attr.get('layerId') == 3)
        idx2, _, _ = silk_avoid._locate_poly(lines, footprints,
                                             'b157e921d148c061', 'NOT_EXIST')
        check('_locate_poly 找不到 ID 返回 None', idx2 is None)
        check('PATH_RE 能匹配真实行',
              bool(silk_avoid.PATH_RE.search(lines[idx])))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_handlers_registered_and_validating():
    for op in ('pcb.silkAvoid', 'pcb.edgeFit', 'pcb.keepout'):
        check('%s 在白名单且非占位' % op,
              op in apply.ALLOWED_OPS
              and '_not_implemented' not in apply.ALLOWED_OPS[op].__qualname__)
        check('%s 在 plan.execution 标 auto' % op,
              plan.EXECUTION[op][0] == 'auto' and plan.EXECUTION[op][1] is True)
        check('%s 在 report 权威表标 auto' % op,
              report._AUTHORITATIVE_MODE[op] == 'auto')
    ctx = apply.Ctx('', 'agent:test', None)  # 参数校验阶段不访问工程目录
    for name, kwargs, expected in [
        ('_op_edge_fit', {'primitiveId': 'x'}, 'primitiveId'),
        ('_op_edge_fit', {'polygon': ['R', 0, 0, 1, 1, 0, 0]}, 'primitiveId'),
        ('_op_keepout', {'mode': 'bogus'}, 'mode'),
        ('_op_keepout', {'mode': 'modify'}, 'primitiveId'),
        ('_op_keepout', {'mode': 'create', 'layer': 1}, 'polygon'),
    ]:
        try:
            getattr(apply, name)(ctx, {'op': 'x', 'params': kwargs,
                                       'target': {'kind': 'project', 'ref': 'x'}})
            check('%s 缺参应报错 %s' % (name, expected), False, '未抛异常')
        except ValueError as exc:
            check('%s 缺参报错 %s' % (name, expected), expected in str(exc))

    before = {'size': 10, 'sha256': 'a' * 64}
    try:
        apply._pcb_disk_evidence(before, {'size': 10, 'sha256': 'a' * 64}, {})
        check('落盘判据拒绝 sha 未变', False, '未抛异常')
    except RuntimeError as exc:
        check('落盘判据拒绝 sha 未变', 'SHA-256 未变' in str(exc))
    ev = apply._pcb_disk_evidence(before, {'size': 12, 'sha256': 'b' * 64},
                                  {'primitiveId': 'x'})
    check('落盘证据字段齐全',
          ev['diskChanged']['sizeDelta'] == 2 and ev['diskChanged']['afterSha'] == 'b' * 12
          and ev['diskChanged']['beforeSha'] == 'a' * 12
          and ev['diskChanged']['primitiveId'] == 'x')


def test_client_ops_do_not_trust_api():
    """fake 会话返回成功但磁盘没变 → handler 必须报错（不认 API 返回值）。"""
    d, proj = tmp_project()
    original = apply._run_in_eda_session
    captured = {}
    try:
        def fake_no_disk(ctx, js, watch=None):
            captured['js'] = js
            captured['watch'] = watch
            return {'saved': True, 'consistent': {'ok': True},
                    'afterSource': ['R', 0, 1500, 2500, 1500, 0, 0],
                    'primitiveId': 'fakeregion', 'mode': 'create',
                    'layer': 1, 'ruleType': [2, 5]}
        apply._run_in_eda_session = fake_no_disk
        ctx = apply.Ctx(proj, 'agent:test', 'fake-client')

        edge = {'op': 'pcb.edgeFit',
                'params': {'primitiveId': '06bf6d5071462681',
                           'polygon': ['R', 0, 1500, 2500, 1500, 0, 0]},
                'target': {'kind': 'project', 'ref': 'x'}}
        try:
            apply._op_edge_fit(ctx, edge)
            check('edgeFit 不认未落盘的成功返回', False, '未抛异常')
        except RuntimeError as exc:
            check('edgeFit 不认未落盘的成功返回', '未落盘' in str(exc))
        check('edgeFit watch 传入 PCB 文件', bool(captured.get('watch')))
        js = captured['js']
        for token in ('pcb_PrimitivePolyline.modify', 'pcb_MathPolygon.createPolygon',
                      'pcb_Document.save', 'waitForAllDocsConsistent',
                      'getState_Polygon().getSource', 'openDocument',
                      'waitForDocumentReady'):
            check('edgeFit JS 含 %s' % token, token in js)

        keep = {'op': 'pcb.keepout',
                'params': {'mode': 'create', 'layer': 1,
                           'polygon': ['R', 3000, 3000, 500, 300, 0, 0],
                           'ruleType': [2, 5]},
                'target': {'kind': 'project', 'ref': 'x'}}
        try:
            apply._op_keepout(ctx, keep)
            check('keepout 不认未落盘的成功返回', False, '未抛异常')
        except RuntimeError as exc:
            check('keepout 不认未落盘的成功返回', '未落盘' in str(exc))
        js2 = captured['js']
        for token in ('pcb_PrimitiveRegion.create', 'pcb_PrimitiveRegion.modify',
                      'pcb_PrimitiveRegion.get', 'pcb_Document.save',
                      'waitForAllDocsConsistent'):
            check('keepout JS 含 %s' % token, token in js2)

        # 让磁盘真的变化，handler 才应成功
        def fake_with_disk(ctx, js, watch=None):
            captured['js'] = js
            with open(pcb_path(ctx.project_dir), 'a', encoding='utf-8') as f:
                f.write('\n')
            return {'saved': True, 'consistent': {'ok': True},
                    'afterSource': ['R', 0, 1500, 2500, 1500, 0, 0],
                    'primitiveId': 'fakeregion', 'mode': 'create',
                    'layer': 1, 'ruleType': [2, 5]}
        apply._run_in_eda_session = fake_with_disk
        r1 = apply._op_edge_fit(ctx, edge)
        check('edgeFit 磁盘变化后返回落盘证据', 'diskChanged' in r1)
        r2 = apply._op_keepout(ctx, keep)
        check('keepout 磁盘变化后返回落盘证据', 'diskChanged' in r2)
        check('keepout 返回 primitiveId',
              r2['diskChanged']['primitiveId'] == 'fakeregion')
    finally:
        apply._run_in_eda_session = original
        shutil.rmtree(d, ignore_errors=True)


def test_silk_avoid_handler_no_violations():
    d, proj = tmp_project()
    try:
        silk_avoid.apply_silk_avoid(proj)  # 先修干净
        ctx = apply.Ctx(proj, 'agent:test', None)
        r = apply._op_silk_avoid(ctx, {'op': 'pcb.silkAvoid', 'params': {},
                                       'target': {'kind': 'project', 'ref': 'x'}})
        check('无违规时 handler 返回 no-violations', r['status'] == 'no-violations')
        check('无违规时不写落盘证据', r.get('diskChanged') is None)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main():
    test_silk_avoid_real_fixture()
    test_silk_avoid_conservative()
    test_handlers_registered_and_validating()
    test_client_ops_do_not_trust_api()
    test_silk_avoid_handler_no_violations()
    print('\n%d passed, %d failed' % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
