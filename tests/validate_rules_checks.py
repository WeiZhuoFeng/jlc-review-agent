"""回归断言：规则表与状态转换表确定性校验（第 13 套）。

用法（仓库根目录）：
    python tests/validate_rules_checks.py

纯本地、零网络、零客户端：正向全过 + 注入缺陷必须被拒（防规则漂移、
防合成/真实 C 号误入权威快照、防状态转换矩阵被改写）。
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    'validate_rules', os.path.join(ROOT, 'scripts', 'validate_rules.py'))
vr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vr)

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def fresh_copy(tmp):
    rules_dir = os.path.join(tmp, 'rules')
    schema = os.path.join(tmp, 'decision-log.schema.json')
    shutil.copytree(os.path.join(ROOT, 'rules'), rules_dir)
    shutil.copyfile(os.path.join(ROOT, '.review', 'decision-log.schema.json'), schema)
    return rules_dir, schema


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def dump_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def test_repo_rules_valid():
    r = vr.validate(os.path.join(ROOT, 'rules'),
                    os.path.join(ROOT, '.review', 'decision-log.schema.json'))
    check(r['ok'] is True, '仓库现有规则表与状态转换矩阵应全部通过：%s' % r['errors'][:3])
    check(len(r['files']) == 4, '校验覆盖 4 张权威规则表')
    check(r['checks'] > 100, '校验项数充分（实际 %d）' % r['checks'])


def test_cli_exit_codes():
    script = os.path.join(ROOT, 'scripts', 'validate_rules.py')
    ok = subprocess.run([sys.executable, script], capture_output=True, text=True,
                        encoding='utf-8', errors='replace')
    check(ok.returncode == 0, 'CLI 正向退出 0')
    data = json.loads(ok.stdout)
    check(data['ok'] is True, 'CLI 输出单个 JSON 且 ok=true')
    bad = subprocess.run([sys.executable, script, '--rules-dir', os.path.join(ROOT, 'nope')],
                         capture_output=True, text=True, encoding='utf-8', errors='replace')
    check(bad.returncode == 1, 'CLI 失败退出 1')
    check(json.loads(bad.stdout)['ok'] is False, 'CLI 失败仍输出可解析 JSON')

    tmp = tempfile.mkdtemp(prefix='validate-rules-out-')
    try:
        out = os.path.join(tmp, 'nested', 'result.json')
        r = subprocess.run([sys.executable, script, '--out', out],
                           capture_output=True, text=True, encoding='utf-8', errors='replace')
        check(r.returncode == 0 and os.path.isfile(out), '--out 落盘结果文件')
        check(json.load(open(out, encoding='utf-8'))['ok'] is True, '--out 内容与 stdout 一致')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_negative_cases():
    tmp = tempfile.mkdtemp(prefix='validate-rules-neg-')
    try:
        # 1) 缺规则文件
        rd, sc = fresh_copy(os.path.join(tmp, 'missing'))
        os.remove(os.path.join(rd, 'stackup.json'))
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('stackup.json' in e for e in r['errors']),
              '缺规则文件被拒')

        # 2) 规则 id 重复
        rd, sc = fresh_copy(os.path.join(tmp, 'dup'))
        p = os.path.join(rd, 'interface.json')
        d = load_json(p)
        d['rules'].append(dict(d['rules'][0]))
        dump_json(p, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('规则 id 重复' in e for e in r['errors']),
              '重复规则 id 被拒')

        # 3) DFM 阈值非正
        rd, sc = fresh_copy(os.path.join(tmp, 'thr'))
        p = os.path.join(rd, 'dfm.json')
        d = load_json(p)
        d['thresholds']['clearance'] = 0
        dump_json(p, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('thresholds.clearance' in e for e in r['errors']),
              'DFM 阈值 0 被拒')

        # 4) DFM metric 悬空引用
        rd, sc = fresh_copy(os.path.join(tmp, 'metric'))
        p = os.path.join(rd, 'dfm.json')
        d = load_json(p)
        d['rules'][0]['metric'] = 'notDefined'
        dump_json(p, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('notDefined' in e for e in r['errors']),
              'DFM 规则悬空 metric 被拒')

        # 5) interface evidenceFields 为空
        rd, sc = fresh_copy(os.path.join(tmp, 'fields'))
        p = os.path.join(rd, 'interface.json')
        d = load_json(p)
        d['evidenceFields'] = []
        dump_json(p, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('evidenceFields' in e for e in r['errors']),
              'interface evidenceFields 为空被拒')

        # 6) stackup 阻抗目标为负
        rd, sc = fresh_copy(os.path.join(tmp, 'imp'))
        p = os.path.join(rd, 'stackup.json')
        d = load_json(p)
        d['impedanceTargets'][0]['target'] = -50
        dump_json(p, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('target 必须为正数' in e for e in r['errors']),
              'stackup 负阻抗目标被拒')

        # 7) 权威快照塞入真实 C 号（核心红线）
        rd, sc = fresh_copy(os.path.join(tmp, 'authoritative'))
        p = os.path.join(rd, 'supply-chain.json')
        d = load_json(p)
        d['snapshot']['parts'].append({'cNumber': 'C12345', 'synthetic': False})
        dump_json(p, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('权威 snapshot.parts 必须为空' in e for e in r['errors']),
              '权威快照出现 C 号被拒（不猜测真实供应链）')

        # 8) demoSnapshot 被误标为权威
        rd, sc = fresh_copy(os.path.join(tmp, 'demo-auth'))
        p = os.path.join(rd, 'supply-chain.json')
        d = load_json(p)
        d['demoSnapshot']['authoritative'] = True
        dump_json(p, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('demoSnapshot.authoritative' in e for e in r['errors']),
              'demoSnapshot 标为权威被拒')

        # 9) demoSnapshot 料号不是 DEMO 占位符
        rd, sc = fresh_copy(os.path.join(tmp, 'demo-cn'))
        p = os.path.join(rd, 'supply-chain.json')
        d = load_json(p)
        d['demoSnapshot']['parts'][0]['cNumber'] = 'C98765'
        dump_json(p, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('DEMO-C####' in e for e in r['errors']),
              'demoSnapshot 非占位料号被拒')

        # 10) 状态转换矩阵终态被开洞
        rd, sc = fresh_copy(os.path.join(tmp, 'matrix'))
        d = load_json(sc)
        d['x-stateTransitions']['matrix']['aborted'] = ['inspect']
        dump_json(sc, d)
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('终态 aborted' in e for e in r['errors']),
              '状态机终态被开洞被拒')

        # 11) JSON 损坏
        rd, sc = fresh_copy(os.path.join(tmp, 'broken'))
        with open(os.path.join(rd, 'dfm.json'), 'w', encoding='utf-8') as f:
            f.write('{not json')
        r = vr.validate(rd, sc)
        check(not r['ok'] and any('不是合法 JSON' in e for e in r['errors']),
              '损坏的规则 JSON 被拒')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_stdlib_only():
    import ast
    src = open(os.path.join(ROOT, 'scripts', 'validate_rules.py'), encoding='utf-8').read()
    imported = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            imported.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split('.')[0])
    check(imported <= {'__future__', 'argparse', 'json', 'os', 're', 'sys'},
          'validate_rules.py 只依赖标准库：%s' % sorted(imported))


def main():
    test_repo_rules_valid()
    test_cli_exit_codes()
    test_negative_cases()
    test_stdlib_only()
    print('VALIDATE RULES CHECKS PASSED (%d checks)' % CHECKS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
