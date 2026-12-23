#!/usr/bin/env python3
"""规则表与状态转换表的确定性校验 CLI（只读、零网络、零客户端）。

用法（仓库根目录）：
    python scripts/validate_rules.py
    python scripts/validate_rules.py --rules-dir rules --schema .review/decision-log.schema.json --out evidence.json

校验目标（防止规则与脚本实现漂移、防止合成数据误入权威快照）：
  1. 四张权威规则表齐备且为合法 JSON 对象，schemaVersion / description 有效
  2. 规则 id 全局唯一，每条规则有 name
  3. DFM 阈值全为正数，rules[].metric 必须存在于 thresholds
  4. interface 的 evidenceFields / defaults 有效
  5. stackup 的 impedanceTargets 目标与容差为正
  6. supply-chain 权威 snapshot.parts 必须为空；demoSnapshot 的 DEMO 红线
  7. decision-log.schema.json 的 x-stateTransitions.matrix 闭合且终态正确

输出单个 JSON 对象到 stdout；--out 可落盘。ok=false 时退出码 1。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUIRED_RULES = ('dfm.json', 'interface.json', 'stackup.json', 'supply-chain.json')
SEMVER = re.compile(r'^\d+\.\d+\.\d+$')
DEMO_CNUMBER = re.compile(r'^DEMO-C\d{4}$')


def _positive_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def validate(rules_dir: str, schema_path: str) -> dict:
    errors: list[str] = []
    checks = 0
    files: list[str] = []

    def fail(msg: str) -> None:
        errors.append(msg)

    def assert_ok(cond: bool, msg: str) -> None:
        nonlocal checks
        checks += 1
        if not cond:
            fail(msg)

    # 1) 必需规则文件齐备
    for name in REQUIRED_RULES:
        p = os.path.join(rules_dir, name)
        assert_ok(os.path.isfile(p), '缺少规则文件：%s' % name)
    if errors:
        return {'ok': False, 'checks': checks, 'files': files, 'errors': errors}

    docs: dict[str, dict] = {}
    for name in REQUIRED_RULES:
        p = os.path.join(rules_dir, name)
        files.append('rules/' + name)
        try:
            with open(p, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError) as exc:
            fail('%s 不是合法 JSON：%s' % (name, exc))
            continue
        assert_ok(isinstance(data, dict), '%s 顶层必须是 JSON 对象' % name)
        if isinstance(data, dict):
            docs[name] = data
            assert_ok(bool(SEMVER.match(str(data.get('schemaVersion', '')))),
                      '%s 缺少合法 schemaVersion（x.y.z）' % name)
            assert_ok(isinstance(data.get('description'), str) and bool(data['description'].strip()),
                      '%s 缺少 description' % name)
            rules = data.get('rules')
            if rules is not None:
                assert_ok(isinstance(rules, list) and len(rules) > 0,
                          '%s 的 rules 必须是非空数组' % name)

    # 2) 全局规则 id 唯一、每条有 name
    seen_ids: set[str] = set()
    for name, data in docs.items():
        for r in data.get('rules', []) or []:
            if not isinstance(r, dict):
                fail('%s 存在非对象规则项' % name)
                continue
            rid = r.get('id')
            assert_ok(isinstance(rid, str) and bool(rid.strip()),
                      '%s 存在缺 id 的规则项' % name)
            assert_ok(isinstance(r.get('name'), str) and bool(r['name'].strip()),
                      '%s 规则 %s 缺少 name' % (name, rid))
            if isinstance(rid, str):
                if rid in seen_ids:
                    fail('规则 id 重复：%s' % rid)
                checks += 1
                seen_ids.add(rid)

    # 3) DFM 阈值与 metric 引用
    dfm = docs.get('dfm.json', {})
    thr = dfm.get('thresholds')
    assert_ok(isinstance(thr, dict) and len(thr) > 0, 'dfm.json 缺少 thresholds')
    if isinstance(thr, dict):
        for k, v in thr.items():
            assert_ok(_positive_number(v), 'dfm.json thresholds.%s 必须为正数' % k)
        for r in dfm.get('rules', []) or []:
            if isinstance(r, dict) and 'metric' in r:
                assert_ok(r['metric'] in thr,
                          'dfm.json 规则 %s 的 metric=%s 未在 thresholds 中定义'
                          % (r.get('id'), r['metric']))

    # 4) interface 证据契约与默认值
    iface = docs.get('interface.json', {})
    fields = iface.get('evidenceFields')
    assert_ok(isinstance(fields, list) and fields and all(isinstance(x, str) and x for x in fields),
              'interface.json 的 evidenceFields 必须是非空字符串数组')
    defaults = iface.get('defaults')
    assert_ok(isinstance(defaults, dict) and defaults, 'interface.json 缺少 defaults')
    if isinstance(defaults, dict):
        for k, v in defaults.items():
            assert_ok(_positive_number(v), 'interface.json defaults.%s 必须为正数' % k)

    # 5) stackup 阻抗目标
    stack = docs.get('stackup.json', {})
    targets = stack.get('impedanceTargets')
    assert_ok(isinstance(targets, list) and len(targets) > 0,
              'stackup.json 的 impedanceTargets 必须是非空数组')
    for t in targets or []:
        if not isinstance(t, dict):
            fail('stackup.json 存在非对象 impedanceTarget')
            continue
        assert_ok(_positive_number(t.get('target')),
                  'stackup.json 阻抗目标 %s 的 target 必须为正数' % t.get('id'))
        assert_ok(_positive_number(t.get('tolerancePct')),
                  'stackup.json 阻抗目标 %s 的 tolerancePct 必须为正数' % t.get('id'))

    # 6) 供应链权威快照为空 + DEMO 红线
    supply = docs.get('supply-chain.json', {})
    snap = supply.get('snapshot')
    assert_ok(isinstance(snap, dict), 'supply-chain.json 缺少 snapshot')
    if isinstance(snap, dict):
        assert_ok(snap.get('status') == 'not-collected',
                  'supply-chain.json snapshot.status 必须为 not-collected')
        assert_ok(isinstance(snap.get('parts'), list) and len(snap['parts']) == 0,
                  'supply-chain.json 权威 snapshot.parts 必须为空（不得内置真实或合成 C 号）')
    demo = supply.get('demoSnapshot')
    assert_ok(isinstance(demo, dict), 'supply-chain.json 缺少 demoSnapshot')
    if isinstance(demo, dict):
        assert_ok(demo.get('authoritative') is False, 'demoSnapshot.authoritative 必须为 false')
        assert_ok(demo.get('forDecision') is False, 'demoSnapshot.forDecision 必须为 false')
        assert_ok(demo.get('nonRealtime') is True, 'demoSnapshot.nonRealtime 必须为 true')
        parts = demo.get('parts')
        assert_ok(isinstance(parts, list) and len(parts) > 0,
                  'demoSnapshot.parts 必须是非空数组')
        for p in parts or []:
            if not isinstance(p, dict):
                fail('demoSnapshot.parts 存在非对象项')
                continue
            cn = p.get('cNumber')
            assert_ok(isinstance(cn, str) and bool(DEMO_CNUMBER.match(cn)),
                      'demoSnapshot 料号 %r 必须是 DEMO-C#### 占位符' % cn)
            assert_ok(p.get('synthetic') is True,
                      'demoSnapshot 料号 %s 必须标记 synthetic=true' % cn)

    # 7) 状态转换矩阵闭合
    try:
        with open(schema_path, encoding='utf-8') as f:
            schema = json.load(f)
    except (OSError, ValueError) as exc:
        fail('无法读取 schema %s：%s' % (schema_path, exc))
    else:
        assert_ok(isinstance(schema, dict), 'schema 顶层必须是 JSON 对象')
        states = (schema.get('definitions', {}).get('entry', {})
                  .get('properties', {}).get('state', {}).get('enum') or [])
        matrix = schema.get('x-stateTransitions', {}).get('matrix')
        assert_ok(isinstance(matrix, dict) and len(matrix) > 0, 'schema 缺少 x-stateTransitions.matrix')
        if isinstance(matrix, dict):
            assert_ok(matrix.get('null') == ['inspect'], 'schema 起点 null 只能转到 inspect')
            assert_ok(matrix.get('aborted') == [], 'schema 终态 aborted 不得有出边')
            for src, dsts in matrix.items():
                assert_ok(src == 'null' or src in states, '转换表源状态 %s 不在 state enum 中' % src)
                assert_ok(isinstance(dsts, list), '转换表 %s 的目标必须是数组' % src)
                for d in dsts or []:
                    assert_ok(d in states, '转换表 %s -> %s 的目标不在 state enum 中' % (src, d))

    return {'ok': len(errors) == 0, 'checks': checks,
            'files': files, 'errors': errors}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='规则表与状态转换表确定性校验（只读）',
                                 allow_abbrev=False)
    ap.add_argument('--rules-dir', default=os.path.join(ROOT, 'rules'))
    ap.add_argument('--schema', default=os.path.join(ROOT, '.review', 'decision-log.schema.json'))
    ap.add_argument('--out', default=None, help='可选：把校验结果 JSON 落盘')
    ap.add_argument('--json', action='store_true', help='只输出 JSON（无额外文字）')
    args = ap.parse_args(argv)
    result = validate(args.rules_dir, args.schema)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
            f.write('\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 1


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
