#!/usr/bin/env python3
"""EDA CLI 通道：用 lceda-pro 的 open/invoke/close 采集客户端 DRC。

为什么单独抽一个模块：
  verify.py 已 `import check_project`，若 check_project 反过来 import verify 会成环。
  所以把「CLI 通道的 DRC 采集」放进本模块，verify 与 check_project 都从这里 import。
  依赖方向单向：eda_cli -> apply（复用 _run_cli / _parse_envelope / TMP_DIR），无回边。

采集分两段，**各自独立会话**（2026-12-09 实测教训）：
  第一段（必需）：只调 pcb_Drc.check(true, false, false) 拿 passed。
      这是唯一判定口径。verify 与 inspect 都走这一段。
  第二段（可选）：单独会话只调 check(true, false, true) 拿类别名，独立 60s 预算。
      4.1.128 上 verbose 分支会挂死（4.1.126 只要 ~1s）；拿不到就如实置 null 并记原因，
      **绝不影响 determinate 判定**，也绝不让它拖住第一段已得到的结果。
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile

import apply  # 低层 CLI 调用与临时目录（apply 不 import 本模块，无循环）

# 第一段：唯一判定口径，不含任何 verbose 调用
DRC_BOOL_JS = """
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
return { pcbUuid: pcbs[0].uuid, passed: passed };
"""

# 第二段：仅取类别名，失败不影响判定
DRC_CATS_JS = """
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

const detail = await eda.pcb_Drc.check(true, false, true);
const cats = [];
for (const n of (Array.isArray(detail) ? detail : [])) {
  const t = Array.isArray(n.title) ? n.title.join(' ') : String(n.title || '');
  if (t && cats.indexOf(t) < 0) cats.push(t);
}
return { categoryCount: cats.length, categories: cats };
"""


def _run_once(project: str, client: str, out_dir: str, js: str,
              raw_name: str, invoke_timeout_ms: int, proc_timeout_s: int):
    """一次独立会话：open → invoke → close(destroy) → 清理临时 JS。

    返回 (value, error)。任何异常都收敛成 error 字符串，不向外抛。
    """
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(apply.TMP_DIR, exist_ok=True)
    fd, js_path = tempfile.mkstemp(suffix='.js', dir=apply.TMP_DIR)
    session_id = None
    raw_path = os.path.join(out_dir, raw_name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(js)

        opened = apply._run_cli(
            [client, 'open', '--path', project.replace('\\', '/'), '--headless', 'true'],
            180, 'open')
        session_id = (opened or {}).get('sessionId')
        if not session_id:
            return None, 'no-session'

        value = apply._run_cli(
            [client, 'invoke', '--session', session_id,
             '--code-file', js_path.replace('\\', '/'),
             '--timeout', str(invoke_timeout_ms)],
            proc_timeout_s, 'invoke')

        with open(raw_path, 'w', encoding='utf-8') as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write('\n')
        return value, None
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        try:
            with open(raw_path, 'w', encoding='utf-8') as f:
                f.write('ERROR: %s\n' % msg)
        except OSError:
            pass
        low = msg.lower()
        if 'timeout' in low:
            return None, 'verbose-timeout' if invoke_timeout_ms <= 60000 else 'timeout'
        return None, msg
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


def collect_client_drc_cli(project: str, client: str, out_dir: str,
                           with_categories: bool = False) -> dict:
    """用 lceda-pro CLI 取客户端 DRC。

    第一段必须成功才可能 determinate；第二段（类别名）失败只记 null + 原因。
    任何异常一律 indeterminate —— 绝不默认通过。
    """
    # lceda-pro 是独立进程，open --path 的相对路径按它自己的 cwd 解析，必须转绝对路径
    project = os.path.abspath(project)

    if not client or not os.path.isfile(client):
        return {'status': 'indeterminate', 'reason': 'client-not-provided'}
    if not project.lower().endswith('.eprj3'):
        return {'status': 'indeterminate', 'reason': 'project-not-eprj3',
                'detail': 'open --path 只接受 .eprj/.eprj2/.eprj3 结尾'}

    # 第一段：只认布尔
    value, err = _run_once(project, client, out_dir, DRC_BOOL_JS,
                           'client-drc.raw.json', 300000, 600)
    if err:
        return {'status': 'indeterminate', 'reason': 'cli-error', 'error': err,
                'channel': 'lceda-pro-cli', 'categoryCount': None, 'categories': None}
    if not value or 'passed' not in value:
        return {'status': 'indeterminate', 'reason': 'no-passed-field',
                'channel': 'lceda-pro-cli', 'categoryCount': None, 'categories': None}

    result = {'status': 'determinate',
              'passed': bool(value['passed']),
              'channel': 'lceda-pro-cli',
              'raw': 'client-drc.raw.json',
              'categoryCount': None,
              'categories': None}

    # 第二段：可选，独立会话 + 独立 60s 预算；失败只记原因，不影响判定
    if with_categories:
        cats, cerr = _run_once(project, client, out_dir, DRC_CATS_JS,
                               'client-drc-categories.raw.json', 60000, 120)
        if cerr:
            result['categoriesError'] = cerr
            result['categoriesRaw'] = 'client-drc-categories.raw.json'
        elif cats and 'categories' in cats:
            result['categoryCount'] = cats.get('categoryCount')
            result['categories'] = cats.get('categories')
            result['categoriesRaw'] = 'client-drc-categories.raw.json'
        else:
            result['categoriesError'] = 'no-categories-field'
    return result
