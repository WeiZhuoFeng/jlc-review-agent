#!/usr/bin/env python3
"""apply 阶段：白名单写入 + 工程快照 + 失败回滚。

三条硬约束：
  1. 没有任何跳过审批的参数（不存在 --force / --yes / --skip-approve）。
  2. 批准只认已落盘的 apply 条目（approvedBy / approvalSource / diffHash），
     不接受命令行传入的批准信息。
  3. 操作必须命中 ALLOWED_OPS 白名单，列表外直接拒绝；白名单是机器可读的。

EDA 相关 op 的执行方式：
  lceda-pro open --path <dir>.eprj3 --headless true
  → lceda-pro invoke --session <id> --code-file <js>
  → lceda-pro session close --session <id> --destroy（finally 保证）

临时 JS 写在仓库内 `_review_tmp/`，**不放工程目录、不放系统 temp**；
成功与失败路径都会删除，不留残留。

执行顺序：严格按 diff['changes'] 的给定顺序执行，**不排序、不去重**——
顺序由 plan 阶段产出决定（例如 sch.setNoConnect 必须早于 pcb.importChanges）。

用法（批准动作由人先写入日志）：
  python scripts/state.py append --log <log> --state apply --from await_confirm \
      --approved-by human:<id> --approval-source human-cli --diff-hash <sha256:..> ...
  python scripts/apply.py --log <log> --diff <diff.json> --project <x.eprj3> \
      --snapshot <snapshot_dir> --actor agent:review \
      [--client <lceda-pro>] [--bridge <eda.js>] [--node <node.exe>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP_DIR = os.path.join(REPO_ROOT, '_review_tmp')


# --------------------------------------------------------------------------
# 执行上下文：所有路径均由命令行传入，代码内不写死任何机器绝对路径
# --------------------------------------------------------------------------
class PreflightError(RuntimeError):
    """环境前置不可用（客户端缺失/未连上），尚未写入任何工程文件。

    用于区分「环境没就绪」与「写入失败」：前者零写入、不消耗已落盘的人工批准，
    审批链保持停在 apply，环境修复后可直接重跑 apply，不必重走 plan/approve。
    这与 aborted（真实写入失败终态）语义不同，绝不用于掩盖 handler 执行失败。
    """


class Ctx(object):
    """handler 执行上下文。"""

    def __init__(self, project_dir, actor, client=None, bridge=None, node=None):
        self.project_dir = os.path.abspath(project_dir)
        self.actor = actor
        self.client = client
        self.bridge = bridge
        self.node = node

    def require_client(self):
        if not self.client or not os.path.isfile(self.client):
            raise PreflightError('该 op 需要 EDA 客户端：请用 --client 传入 lceda-pro 可执行文件路径')
        return self.client


# --------------------------------------------------------------------------
# CLI 调用与信封解析
# --------------------------------------------------------------------------
def _parse_envelope(text: str) -> dict:
    text = (text or '').strip()
    start = text.find('{')
    if start < 0:
        raise RuntimeError('CLI 输出中找不到 JSON 信封：%r' % text[:200])
    return json.loads(text[start:])


def _run_cli(cmd, timeout, what):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError('%s 超时（%ss）' % (what, timeout))
    except OSError as exc:
        raise RuntimeError('%s 无法启动：%s' % (what, exc))
    env = _parse_envelope(r.stdout)
    if not env.get('ok'):
        err = env.get('error') or {}
        raise RuntimeError('%s 失败：[%s] %s' % (what, err.get('code'), err.get('message')))
    return env.get('value')


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _file_state(path: str):
    if not path or not os.path.isfile(path):
        return None
    st = os.stat(path)
    return {'size': st.st_size, 'mtime_ns': st.st_mtime_ns, 'sha256': _sha256_file(path)}


def _rel(project_dir: str, path: str) -> str:
    """相对工程目录的路径（正斜杠）——restore 汇总写入证据、定位快照文件的唯一键。"""
    return os.path.relpath(os.path.abspath(path), os.path.abspath(project_dir)).replace('\\', '/')


def _write_record(project_dir: str, path: str, before: dict, after: dict,
                  extra: dict = None) -> dict:
    """把一次 handler 落盘升级为恢复用的证据记录。

    字段约定（P1 restore 三方比对）：
      path           相对工程目录的正斜杠路径，作为 A/B/C 三方对同一文件的键
      sha256Before   完整 64 位（不用 12 位短 sha 做字节级判定）
      sha256After    完整 64 位
      sizeBefore/sizeAfter
      action         'content'（内容改动，字节级回滚）| 'rename'（改名，见 rename handler）
    完整字段是新增的、非破坏性的：旧字段 beforeSha/afterSha/shaBefore/shaAfter 继续保留，
    report.py 与历史 evidence 不受影响。
    """
    rec = {
        'path': _rel(project_dir, path),
        'action': 'content',
        'sha256Before': before['sha256'],
        'sha256After': after['sha256'],
        'sizeBefore': before['size'],
        'sizeAfter': after['size'],
    }
    if extra:
        rec.update(extra)
    return rec


def _find_first(project_dir: str, subdir: str, suffix: str):
    root = os.path.join(project_dir, subdir)
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in sorted(filenames):
            if name.endswith(suffix):
                return os.path.join(dirpath, name)
    return None


def _wait_disk_change(path: str, before: dict, tries: int = 30, interval: float = 0.5) -> dict:
    """轮询磁盘，直到文件确实变化（size 或 sha256）。

    (c) 落盘校验：API 返回 true 不代表已写盘——本轮 importChanges 报 true 但 PCB 一字节未变。
    因此必须在关会话前确认目标文件真的变了；读不到变化一律判失败，不靠堆等待时间蒙。
    """
    last = None
    for _ in range(tries):
        cur = _file_state(path)
        if cur and (cur['size'] != before['size'] or cur['sha256'] != before['sha256']):
            return cur
        last = cur
        time.sleep(interval)
    raise RuntimeError('NO_DISK_CHANGE：%ds 内目标文件未变化（size=%s sha256=%s）'
                       % (int(tries * interval),
                          (last or {}).get('size'), (last or {}).get('sha256', '')[:12]))


def _run_in_eda_session(ctx, js_body: str, watch=None) -> dict:
    """开一次无头会话执行 js_body；确认落盘后再关会话，无论成败都删临时脚本。

    watch: [(path, before_state)] —— 有关联文件时，invoke 返回后先在 Python 侧轮询磁盘变化，
    确认真的写盘再 close；不变化则抛错（由调用方回滚）。
    """
    client = ctx.require_client()

    # 实测：open --path 只接受 .eprj/.eprj2/.eprj3 结尾的路径
    if not ctx.project_dir.lower().endswith('.eprj3'):
        raise RuntimeError(
            '工程路径必须以 .eprj3 结尾（收到：%s）；'
            'lceda-pro open --path 只接受 .eprj/.eprj2/.eprj3' % ctx.project_dir)

    os.makedirs(TMP_DIR, exist_ok=True)
    fd, js_path = tempfile.mkstemp(suffix='.js', dir=TMP_DIR)
    session_id = None
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(js_body)

        opened = _run_cli(
            [client, 'open', '--path', ctx.project_dir.replace('\\', '/'), '--headless', 'true'],
            180, 'open')
        session_id = (opened or {}).get('sessionId')
        if not session_id:
            raise RuntimeError('open 未返回 sessionId：%r' % (opened,))

        # --timeout 是 CLI 内部预算（默认 60000ms，实测做一轮 open+DRC 不够）；
        # 与 _run_cli 的 subprocess 超时是两层，需分开设
        value = _run_cli(
            [client, 'invoke', '--session', session_id,
             '--code-file', js_path.replace('\\', '/'), '--timeout', '300000'],
            600, 'invoke')

        # (c) 落盘确认：不认 API 返回值，只认磁盘实际变化
        for path, before in (watch or []):
            _wait_disk_change(path, before)
        return value
    finally:
        if session_id:
            try:
                # (b) 不带 --destroy：让客户端走正常关闭/保存流程，避免丢弃未落盘的改动
                subprocess.run([client, 'session', 'close', '--session', session_id],
                               capture_output=True, text=True, encoding='utf-8',
                               errors='replace', timeout=120)
            except Exception:  # noqa: BLE001
                pass
        try:
            os.unlink(js_path)
        except OSError:
            pass


# --------------------------------------------------------------------------
# op：交付物改名
# --------------------------------------------------------------------------
def _op_rename(ctx, change: dict) -> dict:
    """交付物改名：只在工程目录内、且不覆盖已有文件。"""
    src_name = change['params']['from']
    dst_name = change['params']['to']
    src = os.path.abspath(os.path.join(ctx.project_dir, src_name))
    dst = os.path.abspath(os.path.join(ctx.project_dir, dst_name))
    if os.path.dirname(src) != os.path.abspath(ctx.project_dir):
        raise PermissionError('源文件不在工程根目录：%s' % src_name)
    if os.path.dirname(dst) != os.path.abspath(ctx.project_dir):
        raise PermissionError('目标文件不在工程根目录：%s' % dst_name)
    if not os.path.isfile(src):
        raise FileNotFoundError(src_name)
    if os.path.exists(dst):
        raise FileExistsError(dst_name)
    before = _file_state(src)
    os.rename(src, dst)
    after = _file_state(dst)
    rec = {
        'path': _rel(ctx.project_dir, dst),
        'action': 'rename',
        'from': src_name,
        'to': dst_name,
        'sha256Before': before['sha256'],
        'sha256After': after['sha256'],
        'sizeBefore': before['size'],
        'sizeAfter': after['size'],
    }
    return {'renamed': [src_name, dst_name], 'writes': [rec]}


# --------------------------------------------------------------------------
# op：打 No-Connect（实测于 04：返回 ok，磁盘新增 ATTR key=NO_CONNECT）
# --------------------------------------------------------------------------
def _op_set_no_connect(ctx, change: dict) -> dict:
    ref = change['target']['ref']
    if '.' not in ref:
        raise ValueError('target.ref 应为 <位号>.<引脚号>，收到：%s' % ref)
    designator, pin_number = ref.split('.', 1)

    js = """
const out = {};
const DESIGNATOR = %s;
const PIN_NUMBER = %s;
await eda.dmt_Project.waitForReady(undefined, 60000);

// 实测：waitForReady 返回 true 后 getCurrentProjectInfo() 仍可能为 null，必须轮询。
// 判据用 uuid（实测字段名；返回对象没有 uid）
let proj = null;
for (let i = 0; i < 120; i++) {
  proj = await eda.dmt_Project.getCurrentProjectInfo();
  if (proj && proj.uuid) break;
  await new Promise(function (r) { setTimeout(r, 500); });
}
if (!proj || !proj.uuid) throw new Error('PROJECT_NOT_READY_AFTER_POLL');

// 实测：waitForReady 返回 true 后工程树仍可能为空，必须轮询
let schs = [], pages = [];
for (let i = 0; i < 120; i++) {
  schs = (await eda.dmt_Schematic.getAllSchematicsInfo()) || [];
  pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
  if (schs.length && pages.length) break;
  await new Promise(function (r) { setTimeout(r, 500); });
}
if (!pages.length) throw new Error('SCH_PAGE_NOT_FOUND_AFTER_POLL');

const identity = { projectId: proj.uuid, schematicName: schs[0].name, pageName: pages[0].name };

const tabId = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
if (!tabId) throw new Error('OPEN_PAGE_FAILED');
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
if (!ready) throw new Error('PAGE_NOT_READY');

const comp = await eda.sch_SourcePrimitiveComponent.get(
  Object.assign({}, identity, { designator: DESIGNATOR }));
if (!comp || !comp.ok) throw new Error('COMPONENT_NOT_FOUND: ' + JSON.stringify(comp && comp.error));
const primitiveId = comp.value.primitiveId;

const geo = await eda.sch_SourcePin.getGeometry(Object.assign({}, identity, { primitiveId: primitiveId }));
if (!geo || !geo.ok) throw new Error('PIN_GEOMETRY_FAILED: ' + JSON.stringify(geo && geo.error));
const pin = (geo.value || []).find(function (p) { return String(p.pinNumber) === String(PIN_NUMBER); });
if (!pin) throw new Error('PIN_NOT_FOUND: ' + PIN_NUMBER);

const res = await eda.sch_SourcePin.setNoConnect(Object.assign({}, identity, {
  primitiveId: primitiveId, pinId: pin.pinId, noConnect: true
}));
if (!res || !res.ok) throw new Error('SET_NO_CONNECT_FAILED: ' + JSON.stringify(res && res.error));

const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
const persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: proj.uuid, timeoutMs: 120000 });
return {
  designator: DESIGNATOR, pinNumber: String(PIN_NUMBER),
  primitiveId: primitiveId, pinId: pin.pinId, noConnect: true,
  consistent: consistent, persist: persist
};
""" % (json.dumps(designator), json.dumps(str(pin_number)))

    sch_path = _find_first(ctx.project_dir, 'sch', '.esch2')
    if not sch_path:
        raise RuntimeError('找不到原理图源文件（sch/**/*.esch2）')
    before = _file_state(sch_path)
    with open(sch_path, encoding='utf-8', errors='replace') as f:
        no_connect_before = f.read().count('NO_CONNECT')

    value = _run_in_eda_session(ctx, js, watch=[(sch_path, before)])
    if not value or value.get('noConnect') is not True:
        raise RuntimeError('setNoConnect 未返回成功标记：%r' % (value,))
    consistent = value.get('consistent') or {}
    persist = value.get('persist') or {}
    if not consistent.get('ok'):
        raise RuntimeError('waitForAllDocsConsistent 未通过：%r' % (consistent,))
    if not persist.get('ok'):
        raise RuntimeError('waitForPersistReady 未通过：%r' % (persist,))

    # 判据升级：不认 API 返回值，只认磁盘实际变化
    after = _file_state(sch_path)
    if not after or after['sha256'] == before['sha256']:
        raise RuntimeError('setNoConnect 未落盘：原理图 SHA-256 未变（%s）'
                           % (before or {}).get('sha256', '')[:12])
    with open(sch_path, encoding='utf-8', errors='replace') as f:
        no_connect_after = f.read().count('NO_CONNECT')
    if no_connect_after <= no_connect_before:
        raise RuntimeError('setNoConnect 未落盘：NO_CONNECT 数量未增加（%d → %d）'
                           % (no_connect_before, no_connect_after))

    return {
        'designator': value.get('designator'),
        'pinNumber': value.get('pinNumber'),
        'primitiveId': value.get('primitiveId'),
        'pinId': value.get('pinId'),
        'noConnect': True,
        # 字段与早期 DEVLOG 转录结构对齐，避免 report 兼容分支丢绝对值：
        # 旧简写 beforeSha/afterSha/size 保留（向后兼容），同时补全套显式字段。
        'diskChanged': {
            'beforeSha': before['sha256'][:12], 'afterSha': after['sha256'][:12],
            'size': after['size'],
            'shaBefore': before['sha256'][:12], 'shaAfter': after['sha256'][:12],
            'sizeBefore': before['size'], 'sizeAfter': after['size'],
            'sizeDelta': after['size'] - before['size'],
            'noConnectBefore': no_connect_before, 'noConnectAfter': no_connect_after,
        },
        'writes': [_write_record(ctx.project_dir, sch_path, before, after)],
    }


# --------------------------------------------------------------------------
# op：替换器件（受限 MVP：目标器件由提案人工提供，agent/LLM 不得自选）
# --------------------------------------------------------------------------
def _op_replace_part(ctx, change: dict) -> dict:
    """替换原理图器件。

    约束（写死在本函数里，不靠文档约定）：
      * 目标器件必须由 proposal 的 params 显式给出 libraryUuid + name，
        本函数**不提供任何默认值、不做候选料号推荐**——快照为空，没有事实来源。
      * replace 由 EDA 内部按 libraryUuid + name 做容差判定；不接受时返回
        REPLACE_REJECTED 且**完全不改动**工程，此时直接失败回滚。
      * replace 返回 ok 只表示进了 Source 队列；必须等两个屏障，并用 get 复核
        器件确实变了，最后以磁盘 .esch2 的 sha256/size 变化为准。
    """
    params = change.get('params') or {}
    library_uuid = params.get('libraryUuid')
    name = params.get('name')
    if not isinstance(library_uuid, str) or not library_uuid.strip():
        raise ValueError('sch.replacePart 缺少 params.libraryUuid（必须由提案人工提供，'
                         '不得由 agent/LLM 自选）')
    if not isinstance(name, str) or not name.strip():
        raise ValueError('sch.replacePart 缺少 params.name（目标库内唯一名称，'
                         '必须由提案人工提供）')

    ref = (change.get('target') or {}).get('ref') or ''
    if not ref or '.' in ref:
        raise ValueError('sch.replacePart 的 target.ref 应为器件位号（如 R1），收到：%r' % ref)
    designator = ref

    js = """
const DESIGNATOR = %s;
const LIBRARY_UUID = %s;
const NAME = %s;

await eda.dmt_Project.waitForReady(undefined, 60000);

// 实测：waitForReady 返回 true 后 getCurrentProjectInfo() 仍可能为 null，必须轮询
let proj = null;
for (let i = 0; i < 120; i++) {
  proj = await eda.dmt_Project.getCurrentProjectInfo();
  if (proj && proj.uuid) break;
  await new Promise(function (r) { setTimeout(r, 500); });
}
if (!proj || !proj.uuid) throw new Error('PROJECT_NOT_READY_AFTER_POLL');

// 实测：工程树也可能滞后，必须轮询
let schs = [], pages = [];
for (let i = 0; i < 120; i++) {
  schs = (await eda.dmt_Schematic.getAllSchematicsInfo()) || [];
  pages = (await eda.dmt_Schematic.getAllSchematicPagesInfo()) || [];
  if (schs.length && pages.length) break;
  await new Promise(function (r) { setTimeout(r, 500); });
}
if (!pages.length) throw new Error('SCH_PAGE_NOT_FOUND_AFTER_POLL');

const identity = { projectId: proj.uuid, schematicName: schs[0].name, pageName: pages[0].name };

const tabId = await eda.dmt_EditorControl.openDocument(pages[0].uuid);
if (!tabId) throw new Error('OPEN_PAGE_FAILED');
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
if (!ready) throw new Error('PAGE_NOT_READY');

const beforeComp = await eda.sch_SourcePrimitiveComponent.get(
  Object.assign({}, identity, { designator: DESIGNATOR }));
if (!beforeComp || !beforeComp.ok) {
  throw new Error('COMPONENT_NOT_FOUND: ' + JSON.stringify(beforeComp && beforeComp.error));
}
const primitiveId = beforeComp.value.primitiveId;
const beforeProps = JSON.stringify(beforeComp.value.properties || {});

const res = await eda.sch_SourcePrimitiveComponent.replace(Object.assign({}, identity, {
  primitiveId: primitiveId, libraryUuid: LIBRARY_UUID, name: NAME
}));
if (!res || !res.ok) {
  const err = (res && res.error) || {};
  throw new Error('REPLACE_FAILED: ' + (err.code || 'UNKNOWN') + ' ' + (err.message || ''));
}

const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
const persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: proj.uuid, timeoutMs: 120000 });

// 复核：器件属性必须真的变了（replace 返回 ok 只代表进了队列）
const afterComp = await eda.sch_SourcePrimitiveComponent.get(
  Object.assign({}, identity, { designator: DESIGNATOR }));
if (!afterComp || !afterComp.ok) {
  throw new Error('COMPONENT_GONE_AFTER_REPLACE: ' + JSON.stringify(afterComp && afterComp.error));
}
const afterProps = JSON.stringify(afterComp.value.properties || {});

return {
  designator: DESIGNATOR, primitiveId: primitiveId,
  libraryUuid: LIBRARY_UUID, name: NAME,
  changed: beforeProps !== afterProps,
  beforeProps: beforeProps, afterProps: afterProps,
  consistent: consistent, persist: persist
};
""" % (json.dumps(designator), json.dumps(library_uuid.strip()), json.dumps(name.strip()))

    sch_path = _find_first(ctx.project_dir, 'sch', '.esch2')
    if not sch_path:
        raise RuntimeError('找不到原理图源文件（sch/**/*.esch2）')
    before = _file_state(sch_path)

    value = _run_in_eda_session(ctx, js, watch=[(sch_path, before)])
    if not value:
        raise RuntimeError('sch.replacePart 未返回结果')
    consistent = value.get('consistent') or {}
    persist = value.get('persist') or {}
    if not consistent.get('ok'):
        raise RuntimeError('waitForAllDocsConsistent 未通过：%r' % (consistent,))
    if not persist.get('ok'):
        raise RuntimeError('waitForPersistReady 未通过：%r' % (persist,))
    if value.get('changed') is not True:
        raise RuntimeError('sch.replacePart 未生效：器件属性前后一致（可能被内部容差判定拒绝）')

    # 红线：不认 API 返回 true，只认磁盘真的变了
    after = _file_state(sch_path)
    if not after or after['sha256'] == before['sha256']:
        raise RuntimeError('sch.replacePart 未落盘：原理图 SHA-256 未变（%s）'
                           % (before or {}).get('sha256', '')[:12])

    return {
        'designator': value.get('designator'),
        'primitiveId': value.get('primitiveId'),
        'libraryUuid': value.get('libraryUuid'),
        'name': value.get('name'),
        'replaced': True,
        'diskChanged': {
            'beforeSha': before['sha256'][:12], 'afterSha': after['sha256'][:12],
            'size': after['size'],
            'shaBefore': before['sha256'][:12], 'shaAfter': after['sha256'][:12],
            'sizeBefore': before['size'], 'sizeAfter': after['size'],
            'sizeDelta': after['size'] - before['size'],
        },
        'writes': [_write_record(ctx.project_dir, sch_path, before, after)],
    }


# --------------------------------------------------------------------------
# op：原理图 → PCB 同步（Import Changes 的自动化）
# --------------------------------------------------------------------------
def _op_import_changes(ctx, change: dict) -> dict:
    js = """
await eda.dmt_Project.waitForReady(undefined, 60000);

// 实测：waitForReady 返回 true 后 getCurrentProjectInfo() 仍可能为 null，必须轮询。
// 判据用 uuid（实测字段名；返回对象没有 uid）
let proj = null;
for (let i = 0; i < 120; i++) {
  proj = await eda.dmt_Project.getCurrentProjectInfo();
  if (proj && proj.uuid) break;
  await new Promise(function (r) { setTimeout(r, 500); });
}
if (!proj || !proj.uuid) throw new Error('PROJECT_NOT_READY_AFTER_POLL');

// 实测：waitForReady 返回 true 后 getAllPcbsInfo() 仍可能为空，必须轮询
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

// force=true：跳过「导入更新」弹窗并等待导入完成（无头环境不能弹窗）
const imported = await eda.pcb_Document.importChanges(undefined, true);

// 官方口径：importChanges 只作用于编辑器内存文档模型，必须显式 save 才落盘；
// save 返回 true 也不等于磁盘已更新（由 Python 侧的落盘判据核验）
const saved = await eda.pcb_Document.save();

const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
const persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: proj.uuid, timeoutMs: 120000 });
return { pcbUuid: pcbs[0].uuid, imported: imported, saved: saved,
         consistent: consistent, persist: persist };
"""

    pcb_path = _find_first(ctx.project_dir, 'pcb', '.epcb2')
    if not pcb_path:
        raise RuntimeError('找不到 PCB 源文件（pcb/**/*.epcb2）')
    before = _file_state(pcb_path)

    value = _run_in_eda_session(ctx, js, watch=[(pcb_path, before)])
    if not value or value.get('imported') is not True:
        raise RuntimeError('importChanges 未返回 true：%r' % (value,))
    if value.get('saved') is not True:
        raise RuntimeError('pcb_Document.save() 未返回 true：%r' % (value.get('saved'),))
    consistent = value.get('consistent') or {}
    persist = value.get('persist') or {}
    if not consistent.get('ok'):
        raise RuntimeError('waitForAllDocsConsistent 未通过：%r' % (consistent,))
    if not persist.get('ok'):
        raise RuntimeError('waitForPersistReady 未通过：%r' % (persist,))

    # 判据升级：不认 API 返回值，只认磁盘实际变化。
    # 实测反例：importChanges 返回 true 但 PCB 一字节未变（sha256 与快照相同）。
    after = _file_state(pcb_path)
    if not after:
        raise RuntimeError('importChanges 后找不到 PCB 源文件')
    if after['sha256'] == before['sha256']:
        raise RuntimeError('importChanges 未落盘：PCB SHA-256 与改前相同（%s）——'
                           'API 返回 true 不等于已写盘' % before['sha256'][:12])
    if after['size'] <= before['size']:
        raise RuntimeError('importChanges 未落盘：PCB size 未增长（%d → %d）'
                           % (before['size'], after['size']))

    return {'pcbUuid': value.get('pcbUuid'), 'imported': True, 'saved': True,
            'diskChanged': {
                'beforeSha': before['sha256'][:12], 'afterSha': after['sha256'][:12],
                'sizeDelta': after['size'] - before['size'],
                'shaBefore': before['sha256'][:12], 'shaAfter': after['sha256'][:12],
                'sizeBefore': before['size'], 'sizeAfter': after['size'],
            },
            'writes': [_write_record(ctx.project_dir, pcb_path, before, after)],
            }


# --------------------------------------------------------------------------
# op：PCB 局部改版（2026-12-14 解锁，三条路径的落盘判据各自独立）
# --------------------------------------------------------------------------
_PCB_DOC_OPEN_JS = """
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
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000)))
  throw new Error('PCB_DOC_NOT_READY');
"""


def _pcb_disk_evidence(before: dict, after: dict, extra: dict,
                       ctx=None, pcb_path: str = None) -> dict:
    """PCB op 的落盘证据：只认 sha256+size 变化，不认 API 返回值。

    前三个参数为历史签名（测试与其它调用方沿用）；ctx/pcb_path 为 P1 新增可选参数——
    传入时额外产出 writes 供 restore 汇总，不传时行为与旧版一致（非破坏性）。
    """
    if not after or after['sha256'] == before['sha256']:
        raise RuntimeError('PCB 改版未落盘：SHA-256 未变（%s）' % before['sha256'][:12])
    ev = {
        'shaBefore': before['sha256'][:12], 'shaAfter': after['sha256'][:12],
        'sizeBefore': before['size'], 'sizeAfter': after['size'],
        'sizeDelta': after['size'] - before['size'],
        'beforeSha': before['sha256'][:12], 'afterSha': after['sha256'][:12],
    }
    ev.update(extra)
    out = {'diskChanged': ev}
    if ctx is not None and pcb_path:
        out['writes'] = [_write_record(ctx.project_dir, pcb_path, before, after)]
    return out


def _op_silk_avoid(ctx, change: dict) -> dict:
    """pcb.silkAvoid：本地确定性避让封装内丝印，必须用 pcb_silk.detect 复检。

    不经过客户端会话（实测画布级图元 API 管不到封装内 POLY），执行期间不应有客户端
    打开同一工程。无违规时返回 no-violations 且不写文件，不制造无意义落盘。
    """
    import silk_avoid  # 局部导入：只在命中该 op 时加载
    p = change.get('params') or {}
    res = silk_avoid.apply_silk_avoid(
        ctx.project_dir, pcb_file=p.get('pcbFile'),
        margin=float(p.get('margin', 2.0)),
        max_shift=float(p.get('maxShift', 400.0)))
    if res['status'] in ('no-violations', 'not-applicable', 'no-change'):
        return res
    if not res.get('diskChanged'):
        raise RuntimeError('pcb.silkAvoid 无落盘证据：%r' % res.get('status'))
    if res['afterViolations'] >= res['beforeViolations']:
        raise RuntimeError('pcb.silkAvoid 复检未通过：%d → %d'
                           % (res['beforeViolations'], res['afterViolations']))
    return res


def _op_edge_fit(ctx, change: dict) -> dict:
    """pcb.edgeFit：改板框折线（层 11）的 polygon，参数驱动、非自动算法。"""
    p = change.get('params') or {}
    pid, poly, lw = p.get('primitiveId'), p.get('polygon'), p.get('lineWidth')
    if not pid or not isinstance(poly, list):
        raise ValueError('pcb.edgeFit 需要 params.primitiveId 与 params.polygon'
                         '（pcb_MathPolygon.createPolygon 的参数数组）')
    js = """
const ID = %s;
const POLY = %s;
const LW = %s;
%s
const before = await eda.pcb_PrimitivePolyline.get(ID);
if (!before) throw new Error('EDGE_FIT_TARGET_NOT_FOUND: ' + ID);
const prop = { polygon: eda.pcb_MathPolygon.createPolygon(POLY) };
if (LW !== null) prop.lineWidth = LW;
const mod = await eda.pcb_PrimitivePolyline.modify(ID, prop);
if (!mod) throw new Error('EDGE_FIT_MODIFY_FAILED');
const after = await eda.pcb_PrimitivePolyline.get(ID);
if (!after) throw new Error('EDGE_FIT_GET_FAILED');
const saved = await eda.pcb_Document.save();
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
return { primitiveId: ID, beforeSource: before.getState_Polygon().getSource(),
         afterSource: after.getState_Polygon().getSource(),
         lineWidth: after.getState_LineWidth(), saved: saved, consistent: consistent };
""" % (json.dumps(str(pid)), json.dumps(poly), json.dumps(lw), _PCB_DOC_OPEN_JS)

    pcb_path = _find_first(ctx.project_dir, 'pcb', '.epcb2')
    if not pcb_path:
        raise RuntimeError('找不到 PCB 源文件（pcb/**/*.epcb2）')
    before = _file_state(pcb_path)
    value = _run_in_eda_session(ctx, js, watch=[(pcb_path, before)])
    if not value or value.get('saved') is not True:
        raise RuntimeError('pcb.edgeFit 未保存：%r' % (value or {}).get('saved'))
    if not (value.get('consistent') or {}).get('ok'):
        raise RuntimeError('pcb.edgeFit 一致性等待未通过：%r' % value.get('consistent'))
    got = [str(x) for x in (value.get('afterSource') or [])]
    want = [str(x) for x in poly]
    if got != want:
        raise RuntimeError('pcb.edgeFit 读回 polygon 与期望不一致：%r != %r' % (got, want))
    return _pcb_disk_evidence(before, _file_state(pcb_path),
                              {'primitiveId': str(pid), 'polygonAfter': value['afterSource'],
                               'lineWidthAfter': value.get('lineWidth')},
                              ctx=ctx, pcb_path=pcb_path)


def _op_keepout(ctx, change: dict) -> dict:
    """pcb.keepout：创建/修改禁止区域（pcb_PrimitiveRegion），参数驱动。"""
    p = change.get('params') or {}
    mode = p.get('mode', 'create')
    if mode not in ('create', 'modify'):
        raise ValueError('pcb.keepout 的 params.mode 只能是 create|modify')
    if mode == 'modify' and not p.get('primitiveId'):
        raise ValueError('pcb.keepout modify 需要 params.primitiveId')
    if mode == 'create':
        if not isinstance(p.get('polygon'), list) or p.get('layer') is None:
            raise ValueError('pcb.keepout create 需要 params.layer 与 params.polygon')
    js = """
const MODE = %s;
const ID = %s;
const LAYER = %s;
const POLYGON = %s;
const RULETYPE = %s;
const REGIONNAME = %s;
const LINEWIDTH = %s;
const LOCK = %s;
%s
let id = ID, result;
if (MODE === 'create') {
  const poly = eda.pcb_MathPolygon.createPolygon(POLYGON);
  const r = await eda.pcb_PrimitiveRegion.create(
      LAYER, poly, RULETYPE, REGIONNAME, LINEWIDTH, LOCK);
  if (!r) throw new Error('KEEPOUT_CREATE_FAILED');
  id = String(r.getState_PrimitiveId());
} else {
  const prop = {};
  if (LAYER !== null) prop.layer = LAYER;
  if (POLYGON !== null) prop.polygon = eda.pcb_MathPolygon.createPolygon(POLYGON);
  if (RULETYPE !== null) prop.ruleType = RULETYPE;
  if (REGIONNAME !== null) prop.regionName = REGIONNAME;
  if (LINEWIDTH !== null) prop.lineWidth = LINEWIDTH;
  if (LOCK !== null) prop.primitiveLock = LOCK;
  const r = await eda.pcb_PrimitiveRegion.modify(ID, prop);
  if (!r) throw new Error('KEEPOUT_MODIFY_FAILED');
}
const got = await eda.pcb_PrimitiveRegion.get(id);
if (!got) throw new Error('KEEPOUT_GET_FAILED: ' + id);
const saved = await eda.pcb_Document.save();
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
return { mode: MODE, primitiveId: id, layer: got.getState_Layer(),
         ruleType: got.getState_RuleType(), saved: saved, consistent: consistent };
""" % (json.dumps(mode), json.dumps(str(p.get('primitiveId') or '')),
       json.dumps(p.get('layer')), json.dumps(p.get('polygon')),
       json.dumps(p.get('ruleType')), json.dumps(p.get('regionName')),
       json.dumps(p.get('lineWidth')), json.dumps(p.get('primitiveLock')),
       _PCB_DOC_OPEN_JS)

    pcb_path = _find_first(ctx.project_dir, 'pcb', '.epcb2')
    if not pcb_path:
        raise RuntimeError('找不到 PCB 源文件（pcb/**/*.epcb2）')
    before = _file_state(pcb_path)
    value = _run_in_eda_session(ctx, js, watch=[(pcb_path, before)])
    if not value or value.get('saved') is not True:
        raise RuntimeError('pcb.keepout 未保存：%r' % (value or {}).get('saved'))
    if not (value.get('consistent') or {}).get('ok'):
        raise RuntimeError('pcb.keepout 一致性等待未通过：%r' % value.get('consistent'))
    if not value.get('primitiveId'):
        raise RuntimeError('pcb.keepout 未返回 primitiveId')
    return _pcb_disk_evidence(before, _file_state(pcb_path),
                              {'mode': mode, 'primitiveId': value['primitiveId'],
                               'layer': value.get('layer'),
                               'ruleType': value.get('ruleType')},
                              ctx=ctx, pcb_path=pcb_path)


# --------------------------------------------------------------------------
# 占位 op
# --------------------------------------------------------------------------
def _not_implemented(op: str):
    def _handler(ctx, change: dict) -> dict:
        raise NotImplementedError(
            '%s 尚未实现（需要 Source API 调用）；拒绝假装成功' % op)
    return _handler


# --------------------------------------------------------------------------
# 机器可读白名单：只有这里列出的 op 允许执行
# --------------------------------------------------------------------------
ALLOWED_OPS = {
    'sch.setNoConnect': _op_set_no_connect,
    'sch.replacePart': _op_replace_part,
    'sch.addDecap': _not_implemented('sch.addDecap'),
    'sch.fixNetLabel': _not_implemented('sch.fixNetLabel'),
    'pcb.importChanges': _op_import_changes,
    'pcb.silkAvoid': _op_silk_avoid,
    'pcb.edgeFit': _op_edge_fit,
    'pcb.keepout': _op_keepout,
    'deliverable.rename': _op_rename,
}


# --------------------------------------------------------------------------
# 门禁与快照
# --------------------------------------------------------------------------
def load_last_apply(log_path: str, schema_path: str) -> dict:
    schema = state.load_schema(schema_path)
    data = state.load_log(log_path)
    state.verify_chain(schema, data)
    entries = data['entries']
    if not entries or entries[-1].get('state') != 'apply':
        raise SystemExit('最后一条状态不是 apply（当前 %r）：必须先有落盘的批准条目'
                         % (entries[-1].get('state') if entries else None))
    entry = entries[-1]
    # 与 state.py append 时共用同一套门禁：不仅判字段存在，还校验批准来源
    # 在 schema 枚举内、批准人必须是 human:<id>。防止 agent 自批的落盘条目
    # 在 append 后被手工改写绕过。
    try:
        state.check_apply_gate(schema, entries, entry)
    except state.ChainError as exc:
        raise SystemExit('落盘批准条目不合法：%s' % exc)
    return entry


def snapshot(project_dir: str, snapshot_dir: str) -> None:
    if os.path.exists(snapshot_dir):
        raise SystemExit('快照目录已存在，拒绝覆盖：%s' % snapshot_dir)
    shutil.copytree(project_dir, snapshot_dir)


def rollback(project_dir: str, snapshot_dir: str) -> None:
    """[已弃用] 全量覆盖回滚。会吞掉审批等待期工程师的手动修改，P1 起由 restore 取代。
    保留仅为向后兼容可能的外部调用；新代码不要再调用它。"""
    if os.path.isdir(snapshot_dir):
        if os.path.isdir(project_dir):
            shutil.rmtree(project_dir)
        shutil.copytree(snapshot_dir, project_dir)


def _restore_snapshot_files(snapshot_dir: str) -> dict:
    """快照 A：相对路径 -> {sha256, size}。只收普通文件，跳过目录/链接。"""
    out = {}
    if not os.path.isdir(snapshot_dir):
        return out
    root = os.path.abspath(snapshot_dir)
    for dirpath, _dirs, names in os.walk(root):
        for n in names:
            full = os.path.join(dirpath, n)
            st = _file_state(full)
            if st:
                out[_rel(root, full)] = st
    return out


def _same_content(a: dict, b: dict) -> bool:
    """字节级相等判据：完整 sha256 + size 都相同才算相等（不用 12 位短 sha）。"""
    return bool(a and b and a['sha256'] == b['sha256'] and a['size'] == b['size'])


def restore(project_dir: str, snapshot_dir: str, agent_written: dict) -> dict:
    """P1 三方快照比对恢复：只回滚 agent 能证明写过、且之后无人动过的文件。

    三方：
      A = 快照（apply 前 snapshot_dir 的内容，逐文件 sha256+size）
      B = agent 写入后（agent_written[path] 的 sha256After/sizeAfter，来自各 handler 的 writes）
      C = 恢复时刻当前磁盘（实时 sha256+size）

    逐文件决策表（宁可不回滚，也不吞用户修改）：
      C == A                       -> untouched（用户没动/agent 已自行还原）
      C == B 且 B != A             -> 字节级恢复为 A，读回校验通过后 restored-byte-exact
      C != A 且 C != B             -> 用户手动改过 -> 保留 C，preserve-user-edit
      快照缺失该文件/证据不全       -> 不动，unverifiable

    rename 特殊处理：agent 把 from 改名为 to；仅当 to 当前内容 == B 且 from 当前不存在时
    才改名回 from（字节级），否则保留现状标 unverifiable/preserve-user-edit。

    另扫描「快照与当前不一致、但不在 agent_written 里」的未归属变更，记入
    unattributedChanges（unverifiable，绝不改动）——把"我无法判定来源的变更"如实告知用户。

    agent_written: {相对路径: write_record}（同一文件最后一次写入为准）。
    返回: {'status': 'byte-exact'|'partial'|'none', 'perFile': [],
           'userEditsPreserved': [], 'unverifiable': [], 'unattributedChanges': []}
    """
    snapshot_files = _restore_snapshot_files(snapshot_dir)
    per_file = []
    user_edits = []
    unverifiable = []

    for path in sorted(agent_written):
        rec = agent_written[path] or {}
        action = rec.get('action', 'content')
        a = snapshot_files.get(path)
        c = _file_state(os.path.join(project_dir, path.replace('/', os.sep)))
        b = None
        if rec.get('sha256After') is not None and rec.get('sizeAfter') is not None:
            b = {'sha256': rec['sha256After'], 'size': rec['sizeAfter']}

        entry = {
            'path': path, 'action': action,
            'shaBefore': (a or {}).get('sha256'),
            'shaAfter': (b or {}).get('sha256'),
            'shaCurrent': (c or {}).get('sha256'),
        }

        if b is None:
            # 证据不全（handler 未产出完整写入证据）：保守不动
            entry['decision'] = 'unverifiable'
            entry['note'] = '写入证据缺 sha256After/sizeAfter，无法判定来源'
            unverifiable.append(path)
            per_file.append(entry)
            continue

        if action == 'rename':
            src = rec.get('from')
            dst = rec.get('to') or path
            if not src or not dst:
                entry['decision'] = 'unverifiable'
                entry['note'] = 'rename 证据缺 from/to'
                unverifiable.append(path)
                per_file.append(entry)
                continue
            src_a = snapshot_files.get(_rel(project_dir, os.path.join(project_dir, src)))
            src_now = _file_state(os.path.join(project_dir, src))
            # 只有"to 仍是 agent 写入后的内容 且 from 未被占用"才可安全改回
            if _same_content(c, b) and src_now is None:
                try:
                    os.rename(os.path.join(project_dir, dst),
                              os.path.join(project_dir, src))
                    back = _file_state(os.path.join(project_dir, src))
                    if _same_content(back, src_a):
                        entry['decision'] = 'restored-byte-exact'
                        entry['note'] = 'rename 撤销：%s -> %s，字节级校验通过' % (dst, src)
                    else:
                        entry['decision'] = 'unverifiable'
                        entry['note'] = 'rename 撤销后字节校验失败：%s' % src
                        unverifiable.append(path)
                except OSError as exc:
                    entry['decision'] = 'unverifiable'
                    entry['note'] = 'rename 撤销失败：%s' % exc
                    unverifiable.append(path)
            elif src_now is not None and not _same_content(c, b):
                entry['decision'] = 'preserve-user-edit'
                entry['note'] = 'to 内容已变或 from 已被占用，保留现状'
                user_edits.append(path)
            else:
                entry['decision'] = 'unverifiable'
                entry['note'] = 'rename 现状不满足安全撤销条件（to 内容变化或 from 被占用）'
                unverifiable.append(path)
            per_file.append(entry)
            continue

        # content 类三方比对
        if a is None:
            entry['decision'] = 'unverifiable'
            entry['note'] = '快照中缺失该文件，无法判定来源'
            unverifiable.append(path)
        elif c is None:
            entry['decision'] = 'unverifiable'
            entry['note'] = '当前磁盘找不到该文件，保守不重建'
            unverifiable.append(path)
        elif _same_content(c, a):
            entry['decision'] = 'untouched'
            entry['note'] = '当前内容 == 快照（用户未改动或已自行还原）'
        elif _same_content(c, b):
            # 只有 agent 改过：从快照字节级恢复，读回校验
            try:
                shutil.copy2(os.path.join(snapshot_dir, path.replace('/', os.sep)),
                             os.path.join(project_dir, path.replace('/', os.sep)))
                back = _file_state(os.path.join(project_dir, path.replace('/', os.sep)))
                if _same_content(back, a):
                    entry['decision'] = 'restored-byte-exact'
                    entry['note'] = '字节级恢复为快照，读回 sha256+size 校验通过'
                else:
                    entry['decision'] = 'unverifiable'
                    entry['note'] = '恢复后读回 sha256+size 与快照不符，拒绝声称成功'
                    unverifiable.append(path)
            except OSError as exc:
                entry['decision'] = 'unverifiable'
                entry['note'] = '恢复写入失败：%s' % exc
                unverifiable.append(path)
        else:
            entry['decision'] = 'preserve-user-edit'
            entry['note'] = '当前内容既非快照也非 agent 写入态，判定为用户手动修改，保留'
            user_edits.append(path)
        per_file.append(entry)

    # 未归属变更：快照里有、当前不一致、且不在 agent_written 中 —— 只报告不动手
    unattributed = []
    for path, a in sorted(snapshot_files.items()):
        if path in agent_written:
            continue
        c = _file_state(os.path.join(project_dir, path.replace('/', os.sep)))
        if not _same_content(a, c):
            unattributed.append({
                'path': path,
                'shaSnapshot': a['sha256'],
                'shaCurrent': (c or {}).get('sha256'),
                'note': '非 agent 写入证据覆盖的变更，来源未知，保留现状不回滚',
            })

    # 状态语义：partial 优先——只要有用户修改/未验证/未归属变更需要告知，就不是干净的 byte-exact。
    # none 仅表示「agent 没写过、且无任何需报告的变更」；byte-exact 表示写过的都逐字节恢复干净。
    if user_edits or unverifiable or unattributed:
        status = 'partial'
    elif not agent_written:
        status = 'none'
    else:
        status = 'byte-exact'

    return {
        'status': status,
        'perFile': per_file,
        'userEditsPreserved': sorted(user_edits),
        'unverifiable': sorted(unverifiable),
        'unattributedChanges': unattributed,
    }


def _collect_agent_written(done: list) -> dict:
    """从已成功的 done[] 汇总写入证据；同一文件最后一次写入为准。"""
    out = {}
    for item in done:
        for rec in ((item.get('result') or {}).get('writes') or []):
            if isinstance(rec, dict) and rec.get('path'):
                out[rec['path']] = rec
    return out


def _default_restore_report_path(project_dir: str) -> str:
    """默认报告落在仓库内 _review_tmp/（gitignore），确保 evidence 相对路径可算。
    命名带工程 basename + 时间戳，避免多次失败互相覆盖。"""
    name = '%s.%d.restore.json' % (os.path.basename(project_dir), int(time.time() * 1000))
    return os.path.join(REPO_ROOT, '_review_tmp', 'restore-reports', name)


def _write_restore_report(path: str, report: dict) -> str:
    """落盘 restore 报告，返回其 sha256（供 aborted 条目的 artifact evidence 引用）。"""
    full = os.path.abspath(path)
    parent = os.path.dirname(full)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(full, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return _sha256_file(full)


def _evidence_relpath(path: str) -> str:
    """报告相对仓库根的正斜杠路径；跨盘符无法相对化时返回绝对路径的斜杠形式。
    schema 的 evidence.path 只要求非空字符串，abs 路径虽不理想但可回溯。"""
    try:
        return os.path.relpath(os.path.abspath(path), REPO_ROOT).replace('\\', '/')
    except ValueError:
        return os.path.abspath(path).replace('\\', '/')


# --------------------------------------------------------------------------
def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description='apply 阶段（无跳过审批的参数；批准只认落盘记录）', allow_abbrev=False)
    p.add_argument('--log', required=True)
    p.add_argument('--diff', required=True)
    p.add_argument('--project', required=True)
    p.add_argument('--snapshot', required=True, help='快照目录（不得已存在）')
    p.add_argument('--actor', required=True)
    p.add_argument('--schema', default=state.DEFAULT_SCHEMA)
    p.add_argument('--client', default=None, help='lceda-pro 可执行文件（EDA 相关 op 必填）')
    p.add_argument('--bridge', default=None, help='easyeda-eprj3 的 eda.js（预留，供将来 op 使用）')
    p.add_argument('--node', default=None, help='node 可执行文件（预留，供将来 op 使用）')
    p.add_argument('--summary', default=None,
                   help='成功后落盘实测数字到该 JSON（如 tests/evidence/case3/apply-summary.json）；'
                        '失败路径不写，保持 aborted 语义')
    p.add_argument('--restore-report', default=None,
                   help='失败回滚时落盘三方比对报告到该 JSON（默认仓库内 _review_tmp/restore-reports/）；'
                        '报告作为 artifact evidence 注入 aborted 条目')
    args = p.parse_args(argv)

    # 清理上一轮成功残留的 summary：同一 case 重跑失败时，旧的成功数字
    # 若留在原路径，会被 report.py 当作本轮实测读取（假成功）。
    # 所有“已定位到 summary 路径后”的失败路径都必须调用它——不只是 try/except，
    # diffHash 校验、白名单校验、快照冲突等 pre-try 失败也要清。
    def drop_stale_summary() -> bool:
        if not args.summary:
            return False
        stale = os.path.abspath(args.summary)
        if not os.path.isfile(stale):
            return False
        try:
            os.remove(stale)
            return True
        except OSError:
            return False

    # 拒绝任何形式的跳过参数（防未来误加）
    forbidden = {'--force', '--yes', '--skip-approve', '--no-verify'}
    hit = [a for a in (argv if argv is not None else sys.argv[1:]) if a.split('=')[0] in forbidden]
    if hit:
        raise SystemExit('拒绝执行：不支持跳过审批的参数 %s' % ', '.join(hit))

    entry = load_last_apply(args.log, args.schema)

    with open(args.diff, encoding='utf-8') as f:
        diff = json.load(f)
    recomputed = state.diff_hash(diff['changes'])
    if recomputed != entry['diffHash']:
        drop_stale_summary()
        raise SystemExit('diffHash 不一致：落盘批准=%s 当前 diff=%s（方案被改动）'
                         '；已清理旧 summary' % (entry['diffHash'], recomputed))

    # 执行前先校验全部 op 都在白名单
    for change in diff['changes']:
        if change['op'] not in ALLOWED_OPS:
            drop_stale_summary()
            raise SystemExit('操作不在白名单内，拒绝执行：%s；已清理旧 summary' % change['op'])

    project_dir = os.path.abspath(args.project)
    snapshot_dir = os.path.abspath(args.snapshot)
    ctx = Ctx(project_dir, args.actor, args.client, args.bridge, args.node)
    try:
        snapshot(project_dir, snapshot_dir)
    except SystemExit:
        # 快照目录已存在属 pre-try 失败，也要清理旧 summary：
        # 否则 report.py 会把上一轮的成功数字当成这一轮的实测（第四轮评审）。
        drop_stale_summary()
        raise

    done = []
    try:
        # 严格按 diff 给定顺序执行：不排序、不去重（顺序由 plan 决定）
        # 逐 op 计时并随结果打印，便于定位是哪一个 op 卡住
        for change in diff['changes']:
            t0 = time.monotonic()
            res = ALLOWED_OPS[change['op']](ctx, change)
            elapsed = round(time.monotonic() - t0, 1)
            done.append({'op': change['op'], 'elapsedSec': elapsed, 'result': res})
            print(json.dumps({'op': change['op'], 'elapsedSec': elapsed, 'ok': True},
                             ensure_ascii=False), flush=True)
    except BaseException as exc:  # noqa: BLE001
        # 环境前置不可用且零写入：不写 aborted，保留已落盘的人工批准。
        # 仍做三方比对实证工程未被 agent 触碰；环境就绪后可直接重跑 apply，
        # 不必重走 plan/approve（仅环境类前置失败适用，写入失败仍走 aborted）。
        if isinstance(exc, PreflightError) and not done:
            summary_removed = drop_stale_summary()
            preflight_check = restore(project_dir, snapshot_dir, {})
            print(json.dumps({
                'ok': False, 'preflightFailed': True, 'approvalPreserved': True,
                'restored': preflight_check['status'],
                'error': str(exc) or type(exc).__name__,
                'summaryRemoved': summary_removed,
                'hint': '客户端就绪后直接重跑 apply，无需重新 plan/approve',
            }, ensure_ascii=False))
            return 3

        # KeyboardInterrupt 继承 BaseException 而非 Exception：若只捕 Exception，
        # Ctrl-C 会跳过恢复与 aborted，留下半写入的工程和停在 apply 的链（第四轮评审）。
        # P1：全量 rollback 会吞掉审批等待期工程师的手动修改，改为三方比对 restore——
        # 只回滚 agent 能证明写过、且之后无人动过的文件；其余一律保留。
        agent_written = _collect_agent_written(done)
        restore_report = restore(project_dir, snapshot_dir, agent_written)

        # 报告落盘（默认仓库内 _review_tmp/，不污染工程目录；可用 --restore-report 指定）。
        # 作为 artifact evidence 注入 aborted 条目，供事后核对逐文件决策。
        report_path = os.path.abspath(
            args.restore_report or _default_restore_report_path(project_dir))
        try:
            report_sha = _write_restore_report(report_path, restore_report)
            report_rel = _evidence_relpath(report_path)
            evidence_arg = ['--evidence', 'artifact:%s:%s' % (report_rel, report_sha)]
        except OSError:
            # 报告落盘失败不能反过来吞掉原始失败；降级为无 evidence 的 aborted
            evidence_arg = []
            report_rel = None

        # summaryRemoved 反映“是否真的删了”，不是“是否传了 --summary”。
        summary_removed = drop_stale_summary()
        interrupted = isinstance(exc, (KeyboardInterrupt, SystemExit))
        note = '%s并已三方比对恢复（%s，保留用户修改 %d 处）：%s' % (
            '用户中断' if interrupted else '写入失败',
            restore_report['status'], len(restore_report['userEditsPreserved']), exc)
        state.main(['append', '--log', args.log, '--schema', args.schema,
                    '--state', 'aborted', '--from', 'apply', '--actor', args.actor,
                    '--target-kind', 'project', '--target-ref', os.path.basename(project_dir),
                    '--note', note] + evidence_arg)
        print(json.dumps({
            'ok': False, 'rolledBack': False,
            'restored': restore_report['status'],
            'userEditsPreserved': restore_report['userEditsPreserved'],
            'unattributedChanges': len(restore_report.get('unattributedChanges') or []),
            'unverifiable': restore_report['unverifiable'],
            'perFile': restore_report['perFile'],
            'restoreReport': report_rel,
            'interrupted': interrupted,
            'error': str(exc) or type(exc).__name__,
            'summaryRemoved': summary_removed}, ensure_ascii=False))
        return 130 if interrupted else 3

    print(json.dumps({'ok': True, 'applied': len(done), 'snapshot': snapshot_dir,
                      'results': done}, ensure_ascii=False))

    # 实测数字直接落盘，不再靠 DEVLOG 人工转录。
    # 数据全部取自 done[]（handler 已用磁盘 sha/size 复核过），此处只做结构化汇总，不重算。
    if args.summary:
        summary_path = os.path.abspath(args.summary)
        summary_dir = os.path.dirname(summary_path)
        if summary_dir and not os.path.isdir(summary_dir):
            os.makedirs(summary_dir, exist_ok=True)
        summary = {
            'stage': 'apply-summary',
            'sourceType': 'apply-runtime',
            'note': '由 apply.py 成功后直接落盘；数字取自各 op 的 diskChanged（已按磁盘 sha/size 复核）。',
            'case': os.path.basename(os.path.dirname(summary_path)),
            'project': os.path.basename(project_dir),
            'result': {'exit': 0, 'opCount': len(done)},
            'ops': [{
                'op': item['op'],
                'elapsedSec': item['elapsedSec'],
                'diskChanged': (item.get('result') or {}).get('diskChanged'),
            } for item in done],
            'snapshot': os.path.basename(snapshot_dir),
            'diffHash': entry.get('diffHash'),
            'approvedBy': entry.get('approvedBy'),
        }
        with open(summary_path, 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(json.dumps({'summary': summary_path}, ensure_ascii=False), flush=True)

    return 0


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
