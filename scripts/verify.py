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
    p = argparse.ArgumentParser(description='verify 阶段：客户端 DRC 复验')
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

    result = {'stage': 'verify', 'channel': channel, 'clientDrc': drc}

    # 事实来源先落盘：状态条目要引用它的 sha256，而哈希链只追加、不能事后补引用。
    path = os.path.join(out_dir, 'verify.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    evidence = evidence_arg(path)

    if drc['status'] != 'determinate':
        result['status'] = 'indeterminate'
        result['action'] = 'aborted'
        rc = state.main([
            'append', '--log', args.log, '--schema', args.schema,
            '--state', 'aborted', '--from', 'apply', '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(project),
            '--evidence', evidence,
            '--note', '客户端 DRC 不可判定，终止而非放行：%s' % drc.get('reason'),
        ])
        code = 3
    elif drc['passed']:
        result['status'] = 'pass'
        result['action'] = 'verify'
        rc = state.main([
            'append', '--log', args.log, '--schema', args.schema,
            '--state', 'verify', '--from', 'apply', '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(project),
            '--evidence', evidence,
            '--note', '客户端 DRC 通过（通道 %s）' % channel,
        ])
        code = 0
    else:
        result['status'] = 'fail'
        result['action'] = 'inspect'
        # 失败也要先落 verify 状态（apply→verify），再回到 inspect（verify→inspect）。
        # 直接写 inspect 会跳过 verify，造成 apply→inspect 非法转换
        # （2026-12-09 实测：链被写断，state.py check 报错）。
        rc = state.main([
            'append', '--log', args.log, '--schema', args.schema,
            '--state', 'verify', '--from', 'apply', '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(project),
            '--evidence', evidence,
            '--note', '客户端 DRC 未通过（passed:false，通道 %s），记录后回到 inspect 迭代' % channel,
        ])
        if rc != 0:
            raise SystemExit('写入 verify 状态失败（passed:false）')
        rc = state.main([
            'append', '--log', args.log, '--schema', args.schema,
            '--state', 'inspect', '--from', 'verify', '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(project),
            '--evidence', evidence,
            '--note', '客户端 DRC 未通过，回到 inspect 迭代',
        ])
        code = 1

    if rc != 0:
        raise SystemExit('写入状态记录失败')

    # verify.json 已在追加状态前落盘并被引用，此处只输出位置。
    print(json.dumps({'ok': code == 0, 'status': result['status'],
                      'action': result['action'], 'channel': channel,
                      'evidence': path.replace('\\', '/')},
                     ensure_ascii=False))
    return code


if __name__ == '__main__':
    sys.exit(main())
