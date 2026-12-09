#!/usr/bin/env python3
"""verify 阶段：客户端 DRC 复验（唯一判定）。

通道口径：**优先走 lceda-pro CLI**（与 apply 写入、第 2 步归零实测同一条路径）；
只有未提供 --client 时才降级到 easyeda-eprj3 的 eda.js 通道（需 --node）。

通过 → 追加 verify 收尾；
不通过 → 追加 inspect，回到迭代；
取不到客户端结果 → 追加 aborted（不可判定不等于通过）。

用法：
  python scripts/verify.py --log <log> --project <x.eprj3> --out <dir> \
      --actor agent:review --client <lceda-pro> \
      [--bridge <eda.js>] [--node <node.exe>]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state  # noqa: E402
import check_project  # noqa: E402
import apply  # noqa: E402  复用 CLI 信封解析 / 调用封装 / 临时目录

# 只用已实测的布尔通道：includeVerboseError=false → boolean，这是唯一判定口径
DRC_JS = """
await eda.dmt_Project.waitForReady(undefined, 60000);
let pcbs = [];
for (let i = 0; i < 120; i++) {
  pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
  if (pcbs.length) break;
  await new Promise(function (r) { setTimeout(r, 500); });
}
if (!pcbs.length) throw new Error('PCB_NOT_FOUND_AFTER_POLL');
const tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if (!tabId) throw new Error('OPEN_PCB_FAILED');
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
if (!ready) throw new Error('PCB_DOC_NOT_READY');
const passed = await eda.pcb_Drc.check(true, false, false);
return { pcbUuid: pcbs[0].uuid, passed: passed };
"""


def collect_client_drc_cli(project: str, client: str, out_dir: str) -> dict:
    """用 lceda-pro CLI 取客户端 DRC 布尔判定。

    返回结构与 check_project.collect_client_drc 兼容（status / passed）。
    任何异常一律 indeterminate —— 绝不默认通过。
    """
    # lceda-pro 是独立进程，open --path 的相对路径按它自己的 cwd 解析。
    # 必须先转绝对路径，否则会打开错误的工程（表现为工程树永远为空 → 轮询耗尽）。
    project = os.path.abspath(project)

    if not client or not os.path.isfile(client):
        return {'status': 'indeterminate', 'reason': 'client-not-provided'}

    if not project.lower().endswith('.eprj3'):
        return {'status': 'indeterminate', 'reason': 'project-not-eprj3',
                'detail': 'open --path 只接受 .eprj/.eprj2/.eprj3 结尾'}

    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(apply.TMP_DIR, exist_ok=True)
    fd, js_path = tempfile.mkstemp(suffix='.js', dir=apply.TMP_DIR)
    session_id = None
    raw_path = os.path.join(out_dir, 'client-drc.raw.json')

    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(DRC_JS)

        opened = apply._run_cli(
            [client, 'open', '--path', project.replace('\\', '/'), '--headless', 'true'],
            180, 'open')
        session_id = (opened or {}).get('sessionId')
        if not session_id:
            return {'status': 'indeterminate', 'reason': 'no-session',
                    'channel': 'lceda-pro-cli'}

        # --timeout 是 CLI 内部预算（默认 60000ms，实测做一轮 open+DRC 不够）
        value = apply._run_cli(
            [client, 'invoke', '--session', session_id,
             '--code-file', js_path.replace('\\', '/'), '--timeout', '300000'],
            600, 'invoke')

        with open(raw_path, 'w', encoding='utf-8') as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write('\n')

        if not value or 'passed' not in value:
            return {'status': 'indeterminate', 'reason': 'no-passed-field',
                    'channel': 'lceda-pro-cli', 'raw': 'client-drc.raw.json'}

        return {'status': 'determinate', 'passed': bool(value['passed']),
                'channel': 'lceda-pro-cli', 'raw': 'client-drc.raw.json'}
    except Exception as exc:  # noqa: BLE001
        try:
            with open(raw_path, 'w', encoding='utf-8') as f:
                f.write('ERROR: %s\n' % exc)
        except OSError:
            pass
        return {'status': 'indeterminate', 'reason': 'cli-error', 'error': str(exc),
                'channel': 'lceda-pro-cli'}
    finally:
        if session_id:
            try:
                subprocess.run([client, 'session', 'close', '--session', session_id, '--destroy'],
                               capture_output=True, text=True, encoding='utf-8',
                               errors='replace', timeout=120)
            except Exception:  # noqa: BLE001
                pass
        try:
            os.unlink(js_path)
        except OSError:
            pass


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
        drc = collect_client_drc_cli(project, args.client, out_dir)
        channel = 'lceda-pro-cli'
    else:
        drc = check_project.collect_client_drc(
            project, args.bridge, out_dir, check_project.resolve_node(args.node))
        channel = 'eda.js'

    result = {'stage': 'verify', 'channel': channel, 'clientDrc': drc}

    if drc['status'] != 'determinate':
        result['status'] = 'indeterminate'
        result['action'] = 'aborted'
        rc = state.main([
            'append', '--log', args.log, '--schema', args.schema,
            '--state', 'aborted', '--from', 'apply', '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(project),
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
            '--note', '客户端 DRC 通过（通道 %s）' % channel,
        ])
        code = 0
    else:
        result['status'] = 'fail'
        result['action'] = 'inspect'
        rc = state.main([
            'append', '--log', args.log, '--schema', args.schema,
            '--state', 'inspect', '--from', 'verify', '--actor', args.actor,
            '--target-kind', 'project', '--target-ref', os.path.basename(project),
            '--note', '客户端 DRC 未通过，回到 inspect 迭代',
        ])
        code = 1

    if rc != 0:
        raise SystemExit('写入状态记录失败')

    path = os.path.join(out_dir, 'verify.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')

    print(json.dumps({'ok': code == 0, 'status': result['status'],
                      'action': result['action'], 'channel': channel,
                      'evidence': path.replace('\\', '/')},
                     ensure_ascii=False))
    return code


if __name__ == '__main__':
    sys.exit(main())
