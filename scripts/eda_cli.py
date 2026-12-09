#!/usr/bin/env python3
"""EDA CLI 通道：用 lceda-pro 的 open/invoke/close 采集客户端 DRC。

为什么单独抽一个模块：
  verify.py 已 `import check_project`，若 check_project 反过来 import verify 会成环。
  所以把「CLI 通道的 DRC 采集」放进本模块，verify 与 check_project 都从这里 import。
  依赖方向单向：eda_cli -> apply（复用 _run_cli / _parse_envelope / TMP_DIR），无回边。

判定口径：只用 pcb_Drc.check(true, false, false) 的布尔值；verbose 仅用于取类别名。
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile

import apply  # 低层 CLI 调用与临时目录（apply 不 import 本模块，无循环）

# 只用已实测的布尔通道；附带取一次类别名供证据展示，不用它做判定
DRC_JS = """
const sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
await eda.dmt_Project.waitForReady(undefined, 60000);

let pcbs = [];
for (let i = 0; i < 120; i++) {
  pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
  if (pcbs.length) break;
  await sleep(500);
}
if (!pcbs.length) throw new Error('PCB_NOT_FOUND_AFTER_POLL');

const tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
if (!tabId) throw new Error('OPEN_PCB_FAILED');
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
if (!ready) throw new Error('PCB_DOC_NOT_READY');

// 唯一判定口径：includeVerboseError=false → boolean
const passed = await eda.pcb_Drc.check(true, false, false);

// 仅取类别名用于证据（顶层即类别）
const detail = await eda.pcb_Drc.check(true, false, true);
const cats = [];
for (const n of (Array.isArray(detail) ? detail : [])) {
  const t = Array.isArray(n.title) ? n.title.join(' ') : String(n.title || '');
  if (t && cats.indexOf(t) < 0) cats.push(t);
}
return { pcbUuid: pcbs[0].uuid, passed: passed, categoryCount: cats.length, categories: cats };
"""


def collect_client_drc_cli(project: str, client: str, out_dir: str) -> dict:
    """用 lceda-pro CLI 取客户端 DRC。返回结构与 check_project 的 clientDrc 兼容。

    任何异常一律 indeterminate —— 绝不默认通过。
    """
    # lceda-pro 是独立进程，open --path 的相对路径按它自己的 cwd 解析，必须转绝对路径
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

        # --timeout 是 CLI 内部预算（默认 60s 不够）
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

        return {'status': 'determinate',
                'passed': bool(value['passed']),
                'channel': 'lceda-pro-cli',
                'categoryCount': value.get('categoryCount'),
                'categories': value.get('categories'),
                'raw': 'client-drc.raw.json'}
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
