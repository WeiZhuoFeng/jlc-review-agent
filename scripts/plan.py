#!/usr/bin/env python3
"""plan 阶段：把 inspect 发现转成可审阅的改版方案，并进入 await_confirm。

不写工程文件。产出：
  - <out>/diff.json   规范化变更清单 + diffHash
  - decision-log 追加一条 await_confirm

diffHash 只算规范化变更清单（丢弃 ts/id 等易变字段），保证 apply 时能复算一致。

用法：
  python scripts/plan.py --inspect <inspect.json> --out <dir> --log <log.json> \
      --actor agent:review [--proposal <proposals.json>]
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state  # noqa: E402
import supply_candidates  # noqa: E402

# 可被 plan 提议的操作（与 apply.py 的 ALLOWED_OPS 必须同名）
OPS = {
    'sch.setNoConnect': '对指定引脚打 No-Connect 标记',
    'sch.replacePart': '等价换料',
    'sch.addDecap': '补去耦电容',
    'sch.fixNetLabel': '修正网络标签',
    'pcb.silkAvoid': '丝印避让焊盘',
    'pcb.edgeFit': '板框贴合',
    'pcb.keepout': '调整 keepout',
    'pcb.importChanges': '把原理图变更同步到 PCB（消除 Import Changes 网表不一致）',
}

# 执行能力标注：在 plan/审批阶段就告诉用户每条变更能否自动落盘，
# 而不是走到 apply 才 aborted（第二轮评审 P1）。三态：
#   auto        —— 可自动落盘（已实测）
#   advisory    —— 只出建议，不改工程
#   manual-only —— 占位，当前不可自动执行，需用户在 EDA 里手动操作
# 值：(mode, autoExecutable, 面向用户的说明)。此表与 apply.py 的 ALLOWED_OPS 对应，
# 新增 op 时两处都要登记；未登记的 op 一律按「不可自动」处理，保守降级。
EXECUTION = {
    'sch.setNoConnect': ('auto', True, '可自动落盘（实测通过）'),
    'sch.replacePart': ('auto', True, '可自动落盘（受限：提案须提供 libraryUuid+name）'),
    'pcb.importChanges': ('auto', True, '可自动落盘（须显式 save，以磁盘 sha/size 为准）'),
    'deliverable.rename': ('auto', True, '可自动执行（非工程文件改动）'),
    'sch.addDecap': ('advisory', False,
                     '只出放置建议与安全手动清单，不改工程；需手动加电容并修复与 PCB 的 Unique ID 关联'),
    'sch.fixNetLabel': ('manual-only', False,
                       '当前不可自动执行，需在 EDA 中手动改网络标签并核对跨页引用'),
    'pcb.silkAvoid': ('auto', True,
                      '可自动落盘（本地确定性避让封装内丝印 POLY；以 pcb_silk 复检违规数下降为准）'),
    'pcb.edgeFit': ('auto', True,
                    '可自动落盘（参数驱动改板框折线 polygon，须显式 save，以磁盘 sha/size 为准）'),
    'pcb.keepout': ('auto', True,
                    '可自动落盘（参数驱动创建/修改禁止区域，须显式 save，以磁盘 sha/size 为准）'),
}


def annotate_execution(changes: list) -> list:
    """给每条变更写入执行能力字段（在计算 diffHash 之前调用）。

    字段随 diff.json 一起落盘，apply 重算 diffHash 时读同一份文件，故哈希一致。
    """
    for ch in changes:
        mode, auto, note = EXECUTION.get(
            ch.get('op'), ('manual-only', False, '未登记执行能力，按不可自动执行处理'))
        ch['execution'] = mode
        ch['autoExecutable'] = auto
        ch['executionNote'] = note
    return changes


# 可由 inspect 结果自动推导的变更
DERIVED = {
    'extension-mismatch': {
        'op': 'deliverable.rename',
        'note': '交付物扩展名与容器格式不符，建议改名（不涉及工程文件）',
    },
}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


DEFAULT_DECAP_STEPS = [
    '手动放置 100nF / 0603 电容，一端接目标电源网，另一端接最近的 GND，并贴近目标电源脚。',
    '执行 Import Changes，确认新电容与 PCB 的 Unique ID 关联已建立。',
    '若出现 Original ID 冲突，先在 PCB 侧移除旧占位再重新导入，不要手工改 Unique ID。',
    '重跑 check / verify，确认未引入新的网表或间距错误。',
]
DEFAULT_DECAP_WHY = ('sch_SourcePrimitiveComponent.add 会改 Unique ID、破坏与 PCB 的关联；'
                     '本 Skill 不自动写工程，也不伪造落盘成功。')


def _manual_checklist(item: dict) -> list:
    """advisory 项的安全手动清单；非字符串/空值统一归一，避免报告渲染崩溃。"""
    steps = item.get('manualSteps')
    if not isinstance(steps, list) or not steps:
        return list(DEFAULT_DECAP_STEPS)
    return [str(s) for s in steps if s is not None]


CARD_FIELDS = ('ruleId', 'net', 'designators', 'pins', 'expected', 'actual',
               'signal', 'signalSource')


def build_evidence_cards(inspect: dict) -> list:
    """把接口级规则的命中转成**只读证据卡片**（不进 changes、不影响 diffHash）。

    防伪造：inspect.json 是明文，必须重新校验
      1) 证据六要素齐全（缺任一即丢弃）；
      2) ruleId 属于 interfaceChecks.rules 中 status=fail 且 decision=deterministic-script
         的条目（与引擎输出对齐，不能凭空造卡片）。
    未通过的条目不进入审批流；advisory 规则永远不产出卡片。
    """
    ic = (inspect or {}).get('interfaceChecks') or {}
    allowed = {r['ruleId'] for r in (ic.get('rules') or [])
               if isinstance(r, dict)
               and r.get('status') == 'fail'
               and r.get('decision') == 'deterministic-script'}
    if not allowed:
        return []
    cards = []
    for c in ic.get('evidenceCards') or []:
        if not isinstance(c, dict) or c.get('ruleId') not in allowed:
            continue
        if not all(c.get(f) for f in ('ruleId', 'net', 'designators',
                                      'pins', 'expected', 'actual')):
            continue
        cards.append({k: c[k] for k in CARD_FIELDS if k in c})
    return cards


def build_changes(inspect: dict, proposal: dict | None) -> list:
    changes = []

    if proposal:
        for item in proposal.get('changes', []):
            op = item.get('op')
            if op not in OPS and op != 'deliverable.rename':
                raise SystemExit('未知操作 %r：不在 plan 的 OPS 白名单内' % op)
            change = {
                'op': op,
                'target': {'kind': item['target']['kind'], 'ref': item['target']['ref']},
                'params': item.get('params', {}),
                'rationale': item.get('rationale', ''),
            }
            if op == 'sch.addDecap':
                # advisory 增强：只带手动清单，不新增任何自动执行能力。
                change['manualSteps'] = _manual_checklist(item)
                change['whyNotAuto'] = str(item.get('whyNotAuto') or DEFAULT_DECAP_WHY)
            changes.append(change)

    # 证据引用门禁（P0 重定位版）：从 inspect 派生的 finding 必须携带
    # 机器可验证引用（file/uid/net/...），无引用者降级为 open_question，
    # 不为其派生改版 op——即"无引用不进审批流"。这是确定性检查，
    # 不是"LLM 输出约束"（本项目零 LLM 依赖）。
    import evidence_gate
    allowed_findings = evidence_gate.supported_finding_keys(inspect)
    for finding in (inspect.get('deliverables') or {}).get('findings', []):
        if id(finding) not in allowed_findings:
            continue
        rule = DERIVED.get(finding.get('issue'))
        if not rule:
            continue
        changes.append({
            'op': rule['op'],
            'target': {'kind': 'deliverable', 'ref': finding['file']},
            'params': {'from': finding['file'],
                       'to': os.path.splitext(finding['file'])[0] + '.xlsx'},
            'rationale': rule['note'],
        })

    return annotate_execution(changes)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description='plan 阶段：生成改版方案并进入 await_confirm', allow_abbrev=False)
    p.add_argument('--inspect', required=True, help='inspect.json 路径')
    p.add_argument('--out', required=True, help='diff 与证据输出目录')
    p.add_argument('--log', required=True, help='decision-log.json 路径')
    p.add_argument('--actor', required=True)
    p.add_argument('--schema', default=state.DEFAULT_SCHEMA)
    p.add_argument('--proposal', default=None, help='人工/上游给出的变更清单 JSON')
    args = p.parse_args(argv)

    with open(args.inspect, encoding='utf-8') as f:
        inspect = json.load(f)

    proposal = None
    if args.proposal:
        with open(args.proposal, encoding='utf-8') as f:
            proposal = json.load(f)

    status = inspect.get('status')
    if status == 'blocked':
        raise SystemExit('inspect 被前置自检阻断，不能进入 plan')
    if status == 'indeterminate':
        # 基于不可信基线出方案本身就是缺陷：虽然 apply 仍会拦，但不该让它走这么远
        raise SystemExit('inspect 结果为 indeterminate（客户端 DRC 不可判定）：'
                         '不得基于不可信基线出方案；请先让客户端 DRC 得到确定结果')

    # 门禁前置：先验哈希链 + 当前状态，再生成/落盘 diff。
    # 旧实现先写 diff.json 后才发现当前状态不是 inspect，误跑一次 plan 就会
    # 覆盖待批准方案（apply 虽会因 diffHash 不一致拒绝，但证据目录已被污染）。
    log_data = state.load_log(args.log)
    state.verify_chain(state.load_schema(args.schema), log_data)
    if not log_data['entries']:
        raise SystemExit('审批链为空：请先写入 inspect 状态')
    current = log_data['entries'][-1]['state']
    if current != 'inspect':
        raise SystemExit('plan 只能从 inspect 进入（当前 %r）；未写出 diff' % current)

    changes = build_changes(inspect, proposal)
    if not changes:
        raise SystemExit('没有可提议的变更：inspect 未给出可修项，且未提供 --proposal')

    digest = state.diff_hash(changes)
    cards = build_evidence_cards(inspect)
    # 供应链演示候选（只读）：合成 DEMO- 料号，不进 diffHash / changes / 审批流 / 工程。
    # 只展示「若有真实快照、候选提案长什么样」；真实写入仍须人工提供 libraryUuid+name。
    supply_demo = supply_candidates.build_demo_proposals(inspect, 'rules')
    diff = {
        'stage': 'plan',
        'ts': now_iso(),
        'project': inspect.get('project'),
        'basedOn': os.path.basename(args.inspect),
        'diffHash': digest,
        'changes': changes,
        # 只读证据卡片：不参与 diffHash（只对 changes 求哈希），不进审批流、不写入工程。
        'evidenceCards': cards,
        # 供应链最小演示数据集候选（演示/不可执行）：同样不参与 diffHash 与审批流。
        'supplyDemoProposals': supply_demo,
    }

    os.makedirs(args.out, exist_ok=True)
    diff_path = os.path.join(args.out, 'diff.json')
    with open(diff_path, 'w', encoding='utf-8') as f:
        json.dump(diff, f, ensure_ascii=False, indent=2)
        f.write('\n')

    # 从**落盘文件**读回复算（不是内存里的 changes）：确保序列化后内容与 diffHash
    # 自洽，apply 读同一文件时能算出同一个 hash（评审 P2；内存复算漏掉序列化差异）。
    with open(diff_path, encoding='utf-8') as f:
        reloaded = json.load(f)
    if state.diff_hash(reloaded['changes']) != digest:
        raise SystemExit('diffHash 复算不一致（落盘文件与内存不符），拒绝进入 await_confirm')

    # 先落 plan 状态，再落 await_confirm（状态机要求 inspect -> plan -> await_confirm）
    # 状态门禁已在开头前置完成，此处不再重复读取日志。
    # 子步骤的状态机 JSON 重定向到 stderr，保证 stdout 只有一个可 json.loads 的结果对象。
    with contextlib.redirect_stdout(sys.stderr):
        rc = state.main([
            'append', '--log', args.log, '--schema', args.schema,
            '--state', 'plan', '--from', 'inspect', '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(diff['project'] or ''),
            '--diff-hash', digest,
            '--note', '生成方案：%d 条变更 + %d 张只读证据卡片' % (len(changes), len(cards)),
        ])
        if rc != 0:
            raise SystemExit('写入 plan 状态失败')

        rc = state.main([
            'append', '--log', args.log, '--schema', args.schema,
            '--state', 'await_confirm', '--from', 'plan', '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(diff['project'] or ''),
            '--diff-hash', digest,
            '--note', '方案含 %d 条变更，等待工程师批准' % len(changes),
        ])
        if rc != 0:
            raise SystemExit('写入 await_confirm 失败')

    print(json.dumps({'ok': True, 'diff': diff_path.replace('\\', '/'),
                      'diffHash': digest, 'changes': len(changes),
                      'supplyDemoProposals': len(supply_demo.get('proposals') or []),
                      'state': 'await_confirm'}, ensure_ascii=False))
    return 0


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
