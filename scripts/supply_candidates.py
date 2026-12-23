#!/usr/bin/env python3
"""供应链「最小演示数据集」候选提案（只读、确定性、零网络依赖）。

定位（红线优先）：
  - 权威判定仍只认 rules/supply-chain.json 的 snapshot（当前为空 → 供应链维度
    输出 indeterminate）。本模块**绝不改变任何 pass/fail/indeterminate 判定**。
  - demoSnapshot 是显式标记的合成数据集（C 号为 DEMO- 占位符），仅用于展示
    「若采集了真实快照，replacePart 的结构化候选提案会长什么样」。
  - 候选**不可执行**：不含 libraryUuid，plan 不会把它们转成 change，
    不会进 diffHash、不会进审批流；真实写入仍须工程师人工提供 libraryUuid+name。
  - 不是「AI 自选料号」：候选来自静态规则表，来源/理由逐条可追溯；selectedByHuman=null。

用法（一般经 plan.py 间接调用，也可单独查看）：
  python scripts/supply_candidates.py --rules-dir rules --inspect <inspect.json>
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RULES_FILE = 'supply-chain.json'


def load_rules(rules_dir: str) -> dict:
    path = os.path.join(rules_dir or 'rules', RULES_FILE)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


def load_demo_snapshot(rules_dir: str) -> dict:
    """读取演示快照；任何字段缺失/畸形时返回空结构，不抛异常。"""
    rules = load_rules(rules_dir)
    demo = rules.get('demoSnapshot')
    if not isinstance(demo, dict):
        return {'status': 'unavailable', 'parts': []}
    parts = demo.get('parts')
    if not isinstance(parts, list):
        parts = []
    return {
        'status': demo.get('status', 'demo-only'),
        'authoritative': bool(demo.get('authoritative', False)),
        'forDecision': bool(demo.get('forDecision', False)),
        'nonRealtime': bool(demo.get('nonRealtime', True)),
        'disclaimer': str(demo.get('disclaimer') or ''),
        'sourceNote': str(demo.get('sourceNote') or ''),
        'parts': [p for p in parts if isinstance(p, dict)],
    }


def _inspect_parts(inspect: dict) -> list:
    """从 inspect 里尽力提取 (value, package) 供演示匹配；拿不到就返回空。

    示例工程 design.json 的 parts 只有 value/footprint，没有设计位号；
    这里只读、只匹配 value+package，不产生任何写操作。
    """
    out = []
    seen = set()

    def add(value, package):
        if not isinstance(value, str) or not value.strip():
            return
        key = (value.strip(), str(package or '').strip())
        if key not in seen:
            seen.add(key)
            out.append({'value': key[0], 'package': key[1]})

    root = inspect if isinstance(inspect, dict) else {}
    # 兼容两种形态：inspect.parts[] 与 inspect.project.parts[]
    containers = [root.get('parts'), (root.get('project') or {}).get('parts')
                  if isinstance(root.get('project'), dict) else None]
    for parts in containers:
        if not isinstance(parts, list):
            continue
        for p in parts:
            if not isinstance(p, dict):
                continue
            val = p.get('value')
            pkg = p.get('package')
            if pkg is None:
                fp = p.get('footprint')
                pkg = fp.get('name') if isinstance(fp, dict) else fp
            add(val, pkg)
    return out


def _match_score(design_part: dict, demo_part: dict) -> int:
    """演示匹配打分：封装一致 +2、value/型号一致 +2；低于 2 不入选。"""
    m = demo_part.get('mapsTo') if isinstance(demo_part.get('mapsTo'), dict) else {}
    score = 0
    dv, dp = design_part.get('value', ''), design_part.get('package', '')
    mv, mp = str(m.get('value') or ''), str(m.get('package') or '')
    if dp and mp and dp == mp:
        score += 2
    if dv and mv and (dv == mv or mv.lower() in dv.lower() or dv.lower() in mv.lower()):
        score += 2
    return score


def build_demo_proposals(inspect: dict, rules_dir: str) -> dict:
    """生成结构化演示候选提案（只读展示用，不进 diffHash / 审批流 / 工程）。

    返回结构（无匹配时 proposals=[]，仍带 disclaimer 便于报告展示"演示维度存在"）：
      {
        "kind": "demo-only",
        "executable": false,
        "authoritative": false,
        "disclaimer": "...",
        "sourceNote": "...",
        "basis": "rules/supply-chain.json#demoSnapshot",
        "proposals": [
          {
            "kind": "demo-only", "executable": false,
            "target": {"value": "TLC555", "package": "DIP8"},
            "candidates": [
              {"cNumber": "DEMO-C0001", "mpn": "...", "package": "...",
               "stock": 5000, "price": "...", "synthetic": true,
               "source": "demo-snapshot", "reason": "..."}
            ],
            "selectedByHuman": null,
            "howToExecute": "人工提供真实 libraryUuid+name 写 --proposal 后重跑 plan；演示候选不可直接执行"
          }
        ]
      }
    """
    demo = load_demo_snapshot(rules_dir)
    base = {
        'kind': 'demo-only',
        'executable': False,
        'authoritative': bool(demo.get('authoritative')),
        'forDecision': bool(demo.get('forDecision')),
        'nonRealtime': bool(demo.get('nonRealtime')),
        'disclaimer': demo.get('disclaimer'),
        'sourceNote': demo.get('sourceNote'),
        'basis': 'rules/supply-chain.json#demoSnapshot',
        'proposals': [],
    }
    if demo['status'] != 'demo-only' or not demo['parts']:
        base['status'] = demo.get('status', 'unavailable')
        return base

    def candidate_of(part):
        return {
            'cNumber': part.get('cNumber'),
            'mpn': part.get('mpn'),
            'package': part.get('package'),
            'stock': part.get('stock'),
            'price': part.get('price'),
            'synthetic': bool(part.get('synthetic', True)),
            'collectedAt': part.get('collectedAt'),
            'channel': part.get('channel'),
            'source': 'demo-snapshot',
            'reason': str(part.get('reason') or ''),
        }

    def proposal_of(target, cands):
        return {
            'kind': 'demo-only',
            'executable': False,
            'target': {'value': str(target.get('value') or ''),
                       'package': str(target.get('package') or '')},
            'candidates': cands,
            'selectedByHuman': None,
            'howToExecute': '候选为合成演示数据、不含 libraryUuid，不可直接执行；'
                            '真实写入须工程师人工提供 libraryUuid+name 写 --proposal 后重跑 plan',
        }

    designs = _inspect_parts(inspect)
    proposals = []
    if designs:
        # 增强：inspect 提供了工程器件时，按 value+package 匹配演示候选。
        for dp in designs:
            cands = [candidate_of(p) for p in demo['parts']
                     if _match_score(dp, p) >= 2]
            if cands:
                proposals.append(proposal_of(dp, cands))
    if not proposals:
        # 兜底：inspect 无 parts（如 case3）时，以 demoSnapshot.mapsTo 自包含展示，
        # 保证"供应链维度可演示"——仍是合成数据、不可执行、不参与判定。
        for p in demo['parts']:
            m = p.get('mapsTo') if isinstance(p.get('mapsTo'), dict) else {}
            proposals.append(proposal_of(
                {'value': m.get('value'), 'package': m.get('package')},
                [candidate_of(p)]))
    base['status'] = 'demo-only'
    base['proposals'] = proposals
    return base


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description='供应链最小演示数据集候选提案（只读展示）', allow_abbrev=False)
    p.add_argument('--rules-dir', default='rules')
    p.add_argument('--inspect', default=None, help='inspect.json 路径（用于匹配工程器件）')
    args = p.parse_args(argv)
    inspect = {}
    if args.inspect and os.path.isfile(args.inspect):
        with open(args.inspect, encoding='utf-8') as f:
            inspect = json.load(f) or {}
    print(json.dumps(build_demo_proposals(inspect, args.rules_dir),
                     ensure_ascii=False, indent=2))
    return 0


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
