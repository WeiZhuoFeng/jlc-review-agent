#!/usr/bin/env python3
"""inspect 阶段唯一入口：只读检查并落盘证据。

严格只读：除 --out 指定目录外不写任何文件；不打开编辑文档；不改工程。

判定口径（见 skills/review/SKILL.md）：
  - DRC 唯一判定 = 客户端 pcb_Drc.check 的布尔返回
  - 本地 drc.js 的数字只标 advisory
  - 取不到客户端结果时输出 indeterminate，不得默认通过

用法：
  python scripts/check_project.py --project <x.eprj3> --out <evidence_dir> \
      [--bridge <eda.js>] [--client <lceda-pro>] [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eda_cli  # noqa: E402  CLI 通道采集（与 verify 同一套，避免循环导入）

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def rel(path: str) -> str:
    """优先返回仓库内相对路径；工程在仓库外则返回绝对路径（避免出现 ..）。"""
    try:
        r = os.path.relpath(path, REPO_ROOT).replace('\\', '/')
    except ValueError:
        return path.replace('\\', '/')
    if r.startswith('..'):
        return path.replace('\\', '/')
    return r


# --------------------------------------------------------------------------
# 前置自检（对应 SKILL.md 第 1 节四项）
# --------------------------------------------------------------------------
def precheck(project: str, client: str | None) -> dict:
    checks = {}

    # 索引文件名不要求等于目录名：复制/改名后的工程也能识别
    index_candidates = []
    if os.path.isdir(project):
        index_candidates = sorted(
            os.path.join(project, n) for n in os.listdir(project)
            if n.endswith('.eprj3') and os.path.isfile(os.path.join(project, n))
        )
    checks['eprj3_index'] = {
        'ok': bool(index_candidates),
        'detail': rel(index_candidates[0]) if index_candidates else None,
        'candidates': [rel(p) for p in index_candidates],
    }

    sch_docs = _docs(os.path.join(project, 'sch'), '.esch2')
    pcb_docs = _docs(os.path.join(project, 'pcb'), '.epcb2')
    checks['documents'] = {
        'ok': bool(sch_docs) and bool(pcb_docs),
        'schematic': [rel(p) for p in sch_docs],
        'pcb': [rel(p) for p in pcb_docs],
    }

    if client and shutil.which(client):
        try:
            r = subprocess.run([client, 'doctor'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
            payload = json.loads((r.stdout or '').strip() or '{}')
            val = payload.get('value') or {}
            checks['doctor'] = {
                'ok': bool(payload.get('ok')) and bool(val.get('connected')),
                'endpoint': val.get('endpoint'),
                'bridgeVersion': val.get('bridgeVersion'),
                'versionMatch': val.get('versionMatch'),
            }
        except Exception as exc:  # noqa: BLE001
            checks['doctor'] = {'ok': False, 'error': str(exc)}
    else:
        checks['doctor'] = {'ok': False, 'error': 'client-not-provided-or-not-found'}

    return checks


def _docs(root: str, ext: str) -> list:
    out = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            if name.endswith(ext):
                out.append(os.path.join(dirpath, name))
    return sorted(out)


# --------------------------------------------------------------------------
# 检查项
# --------------------------------------------------------------------------
def resolve_node(explicit: str | None) -> str | None:
    """eda.js 是 Node 脚本，必须用 node 执行（不能用 python）。"""
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    env = os.environ.get('DSH_NODE')
    if env and os.path.isfile(env):
        return env
    return shutil.which('node')


def collect_client_drc(project: str, bridge: str | None, out_dir: str,
                       node: str | None = None) -> dict:
    """客户端 DRC —— 唯一判定依据。

    通过官方 easyeda-eprj3 的 eda.js run 执行；未提供 bridge / node 或执行失败时
    返回 indeterminate，绝不默认通过。
    """
    if not bridge or not os.path.isfile(bridge):
        return {'status': 'indeterminate', 'reason': 'bridge-not-provided',
                'note': '未提供 eda.js，无法取得客户端 DRC，判定为不可判定'}
    if not node:
        return {'status': 'indeterminate', 'reason': 'node-not-found',
                'note': '未找到 node 可执行文件（用 --node 指定），无法运行 eda.js'}

    script = os.path.join(REPO_ROOT, 'scripts', '_drc_probe.js')
    if not os.path.isfile(script):
        return {'status': 'indeterminate', 'reason': 'probe-script-missing',
                'note': '缺少 scripts/_drc_probe.js，判定为不可判定'}

    try:
        r = subprocess.run([node, bridge, 'run', '--dir', project,
                            '--file', script, '--pcb'],
                           capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
    except Exception as exc:  # noqa: BLE001
        return {'status': 'indeterminate', 'reason': 'bridge-error', 'error': str(exc)}

    raw = r.stdout or ''
    path = os.path.join(out_dir, 'client-drc.raw.json')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(raw)
        if r.stderr:
            f.write('\n--- stderr ---\n' + r.stderr)
    try:
        payload = json.loads(raw)
    except Exception:  # noqa: BLE001
        return {'status': 'indeterminate', 'reason': 'unparsable-output',
                'raw': rel(path), 'exit': r.returncode,
                'stderrHead': (r.stderr or '')[:400]}

    value = payload.get('value') or {}
    if 'passed' not in value:
        return {'status': 'indeterminate', 'reason': 'no-passed-field', 'raw': rel(path)}
    return {'status': 'determinate', 'passed': bool(value['passed']),
            'categoryCount': value.get('categoryCount'),
            'categories': value.get('categories'),
            'raw': rel(path), 'evidenceSha256': sha256_file(path)}


def collect_local_drc(project: str, bridge: str | None, out_dir: str,
                      node: str | None = None, design: str | None = None) -> dict:
    """本地 DRC —— 只作 advisory，永不参与判定。"""
    if not bridge or not os.path.isfile(bridge):
        return {'status': 'skipped', 'reason': 'bridge-not-provided',
                'decision': 'advisory'}
    if not node:
        return {'status': 'skipped', 'reason': 'node-not-found', 'decision': 'advisory'}
    drc = os.path.join(os.path.dirname(bridge), 'drc.js')
    if not os.path.isfile(drc):
        return {'status': 'skipped', 'reason': 'drc.js-not-found', 'decision': 'advisory'}
    try:
        cmd = [node, drc, '--dir', project]
        if design and os.path.isfile(design):
            cmd += ['--design', design]
        r = subprocess.run(cmd,
                           capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
        path = os.path.join(out_dir, 'local-drc.txt')
        with open(path, 'w', encoding='utf-8') as f:
            f.write((r.stdout or '') + '\n' + (r.stderr or ''))
        return {'status': 'collected', 'raw': rel(path), 'decision': 'advisory',
                'note': '本地为 AABB 近似，数字随规则变化，不得作为判定依据'}
    except Exception as exc:  # noqa: BLE001
        return {'status': 'skipped', 'reason': 'error', 'error': str(exc),
                'decision': 'advisory'}


def collect_deliverables(project: str) -> dict:
    """交付物格式检查：扩展名与实际容器是否一致。"""
    findings = []
    for name in sorted(os.listdir(project)):
        path = os.path.join(project, name)
        if not os.path.isfile(path):
            continue
        with open(path, 'rb') as f:
            magic = f.read(2)
        ext = os.path.splitext(name)[1].lower()
        is_zip = magic == b'PK'
        if ext == '.csv' and is_zip:
            findings.append({
                'file': name, 'issue': 'extension-mismatch',
                'detail': '内容为 ZIP/xlsx 容器却使用 .csv 扩展名',
                'severity': 'high',
                # 机器可验证引用： evidences_gate 用它在审批前确认每条 finding
                # 指向真实存在的交付物文件；无引用的条目不进审批流。
                'evidence_ref': {'kind': 'file', 'value': name},
            })
    return {'checked': True, 'findings': findings}


# --------------------------------------------------------------------------
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description='inspect 阶段：只读检查并落盘证据', allow_abbrev=False)
    p.add_argument('--project', required=True, help='本地 .eprj3 文件夹路径')
    p.add_argument('--out', required=True, help='证据输出目录')
    p.add_argument('--bridge', default=None, help='easyeda-eprj3 的 eda.js 路径')
    p.add_argument('--client', default=None, help='lceda-pro 可执行文件路径')
    p.add_argument('--node', default=None, help='node 可执行文件路径（运行 eda.js）')
    p.add_argument('--design', default=None, help='design.json 路径；本地 DRC 用它取工程自身规则')
    p.add_argument('--rules', default=os.path.join(REPO_ROOT, 'rules', 'dfm.json'),
                   help='DFM 规则文件（DFM-SLK 阈值来源）')
    p.add_argument('--no-silk', action='store_true',
                   help='跳过本地丝印压焊盘检测（DFM-SLK）；默认开启，纯只读')
    p.add_argument('--no-dfm', action='store_true',
                   help='跳过本地 DFM 几何测量（线宽/间距/孔径/板边距）；默认开启，纯只读线索')
    p.add_argument('--interface-rules',
                   default=os.path.join(REPO_ROOT, 'rules', 'interface.json'),
                   help='接口级确定性规则表（10 条，只读网表）')
    p.add_argument('--no-interface', action='store_true',
                   help='跳过接口级规则检查；默认开启，需 --netlist 提供网表')
    p.add_argument('--json', action='store_true', help='只输出 JSON')
    p.add_argument('--netlist', default=None,
                   help='可选：网表 JSON（{"parts":[{"designator","device","pins":{...}}]}）；'
                        '提供时额外输出去耦建议（仅建议，不参与判定）')
    args = p.parse_args(argv)

    project = os.path.abspath(args.project)
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)

    t_all = time.monotonic()
    timings: dict[str, float] = {}

    def mark(key: str, t0: float) -> None:
        timings[key] = round((time.monotonic() - t0) * 1000, 1)

    t0 = time.monotonic()
    checks = precheck(project, args.client)
    mark('precheck', t0)
    failed = [k for k, v in checks.items() if not v.get('ok')]

    result = {
        'stage': 'inspect',
        'ts': now_iso(),
        'project': project.replace('\\', '/'),
        'precheck': checks,
        'precheckFailed': failed,
    }

    if failed:
        # 前置自检不过就停，不进入检查项，也不假装成功
        result['status'] = 'blocked'
        result['reason'] = 'precheck-failed'
        mark('total', t_all)
        result['timings'] = timings
        _emit(result, out_dir, args.json)
        return 2

    # 客户端 DRC：有 --client 走 lceda-pro CLI（与 verify/apply 同一条稳定通道），
    # 否则降级 eda.js（实测 eda.js 在 4.1.128 下会 300s 超时并残留会话）
    t0 = time.monotonic()
    if args.client:
        result['clientDrc'] = eda_cli.collect_client_drc_cli(
            project, args.client, out_dir, with_categories=True)
    else:
        result['clientDrc'] = collect_client_drc(project, args.bridge, out_dir,
                                                 resolve_node(args.node))
    mark('clientDrc', t0)
    t0 = time.monotonic()
    result['localDrc'] = collect_local_drc(project, args.bridge, out_dir,
                                           resolve_node(args.node), args.design)
    mark('localDrc', t0)

    # 本地丝印压焊盘（DFM-SLK，deterministic-script）：只读解析 .epcb2，
    # 按封装局部坐标判定，不调用客户端、不改工程。独立字段，不覆盖客户端 DRC 的顶层判定口径。
    t0 = time.monotonic()
    if args.no_silk:
        result['dfmSilk'] = {'status': 'skipped', 'reason': 'disabled-by-flag',
                             'decision': 'deterministic-script'}
    else:
        import pcb_silk  # 局部导入：独立脚本，无第三方依赖
        try:
            silk_res = pcb_silk.detect(project, args.rules)
            # 落盘证据
            silk_path = os.path.join(out_dir, 'dfm-silk.json')
            with open(silk_path, 'w', encoding='utf-8') as f:
                json.dump(silk_res, f, ensure_ascii=False, indent=2)
                f.write('\n')
            silk_res['raw'] = rel(silk_path)
            silk_res['evidenceSha256'] = sha256_file(silk_path)
            result['dfmSilk'] = silk_res
        except Exception as exc:  # noqa: BLE001 — 检测失败不阻断主流程，记 indeterminate
            result['dfmSilk'] = {'status': 'indeterminate', 'decision': 'deterministic-script',
                                 'error': str(exc), 'note': '本地丝印检测异常，不默认通过'}

    mark('dfmSilk', t0)

    # 本地 DFM 几何测量（DFM-TRK/CLR/EDG/DRL）：只报线索，不改工程、不覆盖 DRC 判定。
    t0 = time.monotonic()
    if args.no_dfm:
        result['dfmGeometry'] = {'status': 'skipped', 'reason': 'disabled-by-flag',
                                 'decision': 'local-readonly-advisory'}
    else:
        import pcb_dfm  # 局部导入：独立脚本，无第三方依赖
        try:
            dfm_res = pcb_dfm.detect(project, args.rules)
            dfm_path = os.path.join(out_dir, 'dfm-geometry.json')
            with open(dfm_path, 'w', encoding='utf-8') as f:
                json.dump(dfm_res, f, ensure_ascii=False, indent=2)
                f.write('\n')
            dfm_res['raw'] = rel(dfm_path)
            dfm_res['evidenceSha256'] = sha256_file(dfm_path)
            result['dfmGeometry'] = dfm_res
        except Exception as exc:  # noqa: BLE001 — 测量失败不阻断主流程
            result['dfmGeometry'] = {'status': 'indeterminate',
                                     'decision': 'local-readonly-advisory',
                                     'error': str(exc), 'note': '本地 DFM 测量异常，不默认通过'}

    mark('dfmGeometry', t0)
    t0 = time.monotonic()
    result['deliverables'] = collect_deliverables(project)
    mark('deliverables', t0)

    # 可选网表：去耦建议（suggest-only）与接口级确定性规则共用同一份输入
    t0 = time.monotonic()
    netlist = None
    if args.netlist:
        with open(args.netlist, encoding='utf-8') as f:
            netlist = json.load(f)
        import decap  # 局部导入：没有 --netlist 时不引入额外依赖
        result['decoupling'] = decap.analyze(netlist)
    else:
        result['decoupling'] = {'status': 'not-provided',
                                'note': '未提供 --netlist，未做去耦建议'}
    mark('decoupling', t0)

    # 接口级确定性规则（10 条，纯网表拓扑/参数）：只出证据卡片，不改工程。
    # 无网表时显式记 indeterminate，不默认通过；不参与顶层 status（仍由客户端 DRC 判定）。
    t0 = time.monotonic()
    if args.no_interface:
        result['interfaceChecks'] = {'status': 'skipped', 'reason': 'disabled-by-flag',
                                    'decision': 'deterministic-script'}
    else:
        import interface_check  # 局部导入：独立脚本，无第三方依赖
        try:
            ic_res = interface_check.detect(netlist, args.interface_rules)
            ic_path = os.path.join(out_dir, 'interface-checks.json')
            with open(ic_path, 'w', encoding='utf-8') as f:
                json.dump(ic_res, f, ensure_ascii=False, indent=2)
                f.write('\n')
            ic_res['raw'] = rel(ic_path)
            ic_res['evidenceSha256'] = sha256_file(ic_path)
            result['interfaceChecks'] = ic_res
        except Exception as exc:  # noqa: BLE001 — 检查失败不阻断主流程
            result['interfaceChecks'] = {'status': 'indeterminate',
                                         'decision': 'deterministic-script',
                                         'error': str(exc),
                                         'note': '接口级规则检查异常，不默认通过'}
    mark('interfaceChecks', t0)

    # 汇总判定：只认客户端 DRC
    cd = result['clientDrc']
    if cd['status'] != 'determinate':
        result['status'] = 'indeterminate'
    else:
        result['status'] = 'pass' if cd['passed'] else 'fail'

    mark('total', t_all)
    result['timings'] = timings
    _emit(result, out_dir, args.json)
    return 0


def _emit(result: dict, out_dir: str, only_json: bool) -> None:
    path = os.path.join(out_dir, 'inspect.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    if only_json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print('inspect: status=%s precheckFailed=%s' % (result['status'],
                                                        result.get('precheckFailed')))
        print('evidence: %s' % path.replace('\\', '/'))


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
