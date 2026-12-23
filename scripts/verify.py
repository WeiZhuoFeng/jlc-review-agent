#!/usr/bin/env python3
"""verify 阶段：客户端 DRC 复验（唯一判定）。

通道口径：**优先走 lceda-pro CLI**（与 apply 写入同一条路径，采集逻辑在 eda_cli）；
只有未提供 --client 时才降级到 easyeda-eprj3 的 eda.js 通道（需 --node）。

通过 → 追加 verify 收尾；
不通过 → 先追加 verify（记 passed:false），再追加 inspect 回到迭代；
取不到客户端结果 → 追加 aborted（不可判定不等于通过）。

用法：
  python scripts/verify.py --log <log> --project <x.eprj3> --out <dir> \
      --actor agent:review --client <lceda-pro> \
      [--bridge <eda.js>] [--node <node.exe>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state  # noqa: E402
import check_project  # noqa: E402
import eda_cli  # noqa: E402

# 兼容旧引用（冒烟脚本用过 verify.collect_client_drc_cli）
collect_client_drc_cli = eda_cli.collect_client_drc_cli

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def decide(drc: dict, channel: str) -> dict:
    """把 DRC 结果翻译成判定 + 要追加的状态序列（纯函数，便于回归测试）。

    判定字段（status/action）必须在 verify.json 落盘**之前**算好：
    第四轮评审发现上一轮把落盘提前后忘了同步前置这两个字段，导致新落盘的
    verify.json 缺判定结论，旧样例恰好有这两个字段而掩盖了回归。
    """
    if drc.get('status') != 'determinate':
        return {
            'status': 'indeterminate', 'action': 'aborted', 'code': 3,
            'states': [('aborted', 'apply',
                        '客户端 DRC 不可判定，终止而非放行：%s' % drc.get('reason'))],
        }
    if drc.get('passed'):
        return {
            'status': 'pass', 'action': 'verify', 'code': 0,
            'states': [('verify', 'apply', '客户端 DRC 通过（通道 %s）' % channel)],
        }
    return {
        'status': 'fail', 'action': 'inspect', 'code': 1,
        'states': [
            ('verify', 'apply',
             '客户端 DRC 未通过（passed:false，通道 %s），记录后回到 inspect 迭代' % channel),
            ('inspect', 'verify', '客户端 DRC 未通过，回到 inspect 迭代'),
        ],
    }


# 环境前置不可用（客户端未连上 / 通道启动失败）：这不是对改版的判定结论，
# 而是"没条件复验"。此时不写 aborted、保留已落盘批准，环境就绪后可直接重跑 verify。
# 真正拿到客户端结果却不可判定（如超时）仍按 decide() 写 aborted，不无限重试。
PREFLIGHT_REASONS = frozenset({
    'client-not-provided', 'cli-error', 'doctor-failed', 'no-client',
    'client-unavailable', 'precheck-failed',
    'bridge-not-provided', 'node-not-found', 'probe-script-missing',
    'bridge-error',
})


def is_preflight_unavailable(drc: dict) -> bool:
    """区分环境前置不可用与判定级 indeterminate（纯函数）。"""
    return (drc.get('status') == 'indeterminate'
            and drc.get('reason') in PREFLIGHT_REASONS)


def evidence_arg(path: str) -> str:
    """把落盘的 verify.json 转成 state.py 要求的 kind:path:sha256 引用。

    verify.json 是本次 DRC 判定的事实来源；不把它挂到状态条目上，审批链就
    只剩一句 note，无法回溯到原始证据（schema 对此有明确要求）。
    """
    with open(path, 'rb') as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    try:
        rel = os.path.relpath(path, REPO_ROOT)
    except ValueError:
        # 仓库与证据目录不在同一盘符时 relpath 会抛错；如实记录绝对路径，
        # 不能为了凑格式把路径改成假的。state.py 用 split(':', 2) 解析。
        rel = path
    return 'artifact:%s:%s' % (rel.replace('\\', '/'), digest)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description='verify 阶段：客户端 DRC 复验', allow_abbrev=False)
    p.add_argument('--log', required=True)
    p.add_argument('--project', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--actor', required=True)
    p.add_argument('--bridge', default=None, help='easyeda-eprj3 的 eda.js（降级通道用）')
    p.add_argument('--client', default=None, help='lceda-pro 可执行文件（首选通道）')
    p.add_argument('--node', default=None, help='node 可执行文件（降级通道用）')
    p.add_argument('--schema', default=state.DEFAULT_SCHEMA)
    args = p.parse_args(argv)

    project = os.path.abspath(args.project)
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)

    data = state.load_log(args.log)
    schema = state.load_schema(args.schema)
    state.verify_chain(schema, data)
    if not data['entries'] or data['entries'][-1].get('state') != 'apply':
        raise SystemExit('verify 只能跟在 apply 之后（当前 %r）'
                         % (data['entries'][-1].get('state') if data['entries'] else None))

    # 首选 lceda-pro CLI 通道；无 client 时才降级到 eda.js
    if args.client:
        drc = eda_cli.collect_client_drc_cli(project, args.client, out_dir)
        channel = 'lceda-pro-cli'
    else:
        drc = check_project.collect_client_drc(
            project, args.bridge, out_dir, check_project.resolve_node(args.node))
        channel = 'eda.js'

    # 先算判定，再落盘证据文件：verify.json 必须自带 status/action，
    # 且落盘内容要与状态条目引用的 sha256 完全一致（先落盘后不可再改）。
    decision = decide(drc, channel)
    preflight = is_preflight_unavailable(drc)
    if preflight:
        decision = {**decision, 'action': 'preflight-retry', 'states': []}
    result = {'stage': 'verify', 'channel': channel, 'clientDrc': drc,
              'status': decision['status'], 'action': decision['action']}
    if preflight:
        result['preflightUnavailable'] = True
        result['approvalPreserved'] = True

    # 根因回溯（评审 P1）：复验未通过时，指向触发本次改版的最近一条 apply 审批。
    # 只做一步标注、不新增状态（verify 失败仍走 verify→inspect），不自动撤销批准。
    # 回溯 id 取链上最近的 apply 条目；找不到就不写字段，绝不为凑格式瞎填。
    triggered_by = None
    if decision['status'] == 'fail':
        applies = [e for e in data['entries'] if e.get('state') == 'apply']
        if applies:
            triggered_by = applies[-1].get('id')
    if triggered_by:
        result['triggeredBy'] = triggered_by

    path = os.path.join(out_dir, 'verify.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    evidence = evidence_arg(path)

    rc = 0
    for st, frm, note in decision['states']:
        # 失败路径仍需先落 verify（apply→verify）再回 inspect（verify→inspect），
        # 直接写 inspect 会造成非法转换（2026-12-09 实测链断）。
        if triggered_by and st in ('verify', 'inspect'):
            note += '；根因回溯：%s（此前批准的 op 复验未通过，相关批准可能需重新评估）' % triggered_by
        cmd = [
            'append', '--log', args.log, '--schema', args.schema,
            '--state', st, '--from', frm, '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(project),
            '--evidence', evidence, '--note', note,
        ]
        if triggered_by and st in ('verify', 'inspect'):
            cmd += ['--triggered-by', triggered_by]
        rc = state.main(cmd)
        if rc != 0:
            raise SystemExit('写入状态记录失败（%s）' % st)

    code = decision['code']

    # verify.json 已在追加状态前落盘并被引用，此处只输出位置。
    out = {'ok': code == 0, 'status': result['status'],
           'action': result['action'], 'channel': channel,
           'triggeredBy': triggered_by,
           'evidence': path.replace('\\', '/')}
    if preflight:
        out.update({'preflightUnavailable': True, 'approvalPreserved': True,
                    'reason': drc.get('reason'),
                    'hint': '环境就绪后直接重跑 verify，无需重新 approve'})
    print(json.dumps(out, ensure_ascii=False))
    return code


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
