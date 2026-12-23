#!/usr/bin/env python3
"""审批链状态机与哈希链校验。

兑现 `.review/decision-log.schema.json` 里的两处前向引用：
  1. x-appendOnly      —— 只追加校验（seq 连续 + entryHash/prevHash 哈希链）
  2. x-stateTransitions —— 状态转换白名单判定

只依赖 Python 标准库。

子命令：
  init    --log <path> --project-path <rel> --name <name>
  append  --log <path> --state <s> --from <s|null> --actor <a>
          --target-kind <k> --target-ref <r> [--diff-hash sha256:..]
          [--note ..] [--evidence kind:path:sha256]... [--evidence ..]
          [--approved-by ..] [--approval-source ..]
  check   --log <path> [--schema <path>]   # 同时重算上下文并输出 staleApprovals / envChanges
  context --log <path>                     # 单看依赖上下文哈希与 stale 标记
  env     --log <path>                     # 单看批准环境（hostname/tty）变更提示
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import socket
import sys
from datetime import datetime

DEFAULT_SCHEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              '..', '.review', 'decision-log.schema.json')


# --------------------------------------------------------------------------
# 规范化与哈希
# --------------------------------------------------------------------------
def canonical_json(obj) -> str:
    """键排序 + 紧凑分隔符 + 不转义中文，作为一切哈希的输入。"""
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def normalize_change(change: dict) -> dict:
    """规范化单条变更：只保留稳定字段。

    刻意丢弃 ts / id / 任何时间戳类字段，保证 plan 算出的 diffHash
    在 apply 时能复算出同一个值。
    """
    volatile = {'ts', 'timestamp', 'id', 'createdAt', 'updatedAt', 'entryHash', 'prevHash'}
    out = {k: v for k, v in change.items() if k not in volatile}
    if 'target' in out and isinstance(out['target'], dict):
        out['target'] = {k: out['target'][k] for k in sorted(out['target'])}
    if 'params' in out and isinstance(out['params'], dict):
        out['params'] = {k: out['params'][k] for k in sorted(out['params'])}
    return out


def diff_hash(changes) -> str:
    """对变更清单求摘要，返回 'sha256:<hex>'。

    **保留数组原顺序**：apply 严格按 diff 给定顺序执行，若哈希前先排序，
    agent 就能对调两条 op（如把 importChanges 挪到 setNoConnect 之前）而
    diffHash 不变——批准的方案与实际执行语义不一致（第四轮评审发现）。
    """
    normalized = [normalize_change(c) for c in changes]
    return 'sha256:' + sha256_hex(canonical_json(normalized))


def diff_hash_legacy(changes) -> str:
    """旧版"排序后哈希"，仅用于复核历史日志（2026-12-09 及更早）。

    历史 case3 的 diffHash 是按排序算的；不得用它校验新方案，否则顺序语义
    又被抹掉。新 plan/apply 一律用 diff_hash()。
    """
    normalized = [normalize_change(c) for c in changes]
    normalized.sort(key=lambda c: canonical_json(c))
    return 'sha256:' + sha256_hex(canonical_json(normalized))


def entry_hash(entry: dict) -> str:
    """本条内容哈希：去掉 entryHash 自身后求 SHA-256（prevHash 参与计算）。"""
    body = {k: v for k, v in entry.items() if k != 'entryHash'}
    return sha256_hex(canonical_json(body))


# --------------------------------------------------------------------------
# 批准失效标记（依赖上下文哈希）
# --------------------------------------------------------------------------
def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def context_hash(data: dict) -> str | None:
    """当前依赖上下文摘要：工程关键文件 + 规则表内容。

    只覆盖可机器验证的上游输入（.esch2 / .epcb2 / 工程内 .json / rules/*.json）。
    无法定位工程目录时返回 None —— 宁可"不可比对"，也不编一个假哈希。
    """
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rel_project = (data.get('project') or {}).get('path')
    if not rel_project:
        return None
    project = os.path.join(repo_root, rel_project)
    if not os.path.isdir(project):
        return None
    items = []
    for root, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        for name in sorted(files):
            if not name.endswith(('.esch2', '.epcb2', '.json')):
                continue
            full = os.path.join(root, name)
            rel = os.path.relpath(full, repo_root).replace('\\', '/')
            items.append([rel, _file_sha256(full)])
    rules_dir = os.path.join(repo_root, 'rules')
    if os.path.isdir(rules_dir):
        for name in sorted(os.listdir(rules_dir)):
            if not name.endswith('.json'):
                continue
            full = os.path.join(rules_dir, name)
            if os.path.isfile(full):
                items.append(['rules/' + name, _file_sha256(full)])
    if not items:
        return None
    items.sort()
    return 'sha256:' + sha256_hex(canonical_json(items))


def context_status(data: dict) -> dict:
    """重算当前上下文，与历史批准比对；stale 只标注、不强制撤销。

    历史条目没有 contextHash（或当前上下文不可计算）时 verifiable=False，
    不标 stale —— 避免把"无法比对"误报成"批准失效"。
    """
    current = context_hash(data)
    approvals = []
    for e in data.get('entries', []):
        if e.get('state') != 'apply':
            continue
        recorded = e.get('contextHash')
        verifiable = bool(recorded and current)
        approvals.append({
            'seq': e.get('seq'),
            'entryHash': e.get('entryHash'),
            'contextHash': recorded,
            'currentContextHash': current,
            'verifiable': verifiable,
            'stale': bool(verifiable and recorded != current),
        })
    return {
        'currentContextHash': current,
        'staleCount': sum(1 for a in approvals if a['stale']),
        'approvals': approvals,
        'note': 'stale 仅建议重新确认；不改变链合法性，不强制撤销批准。',
    }


def environment_status(data: dict) -> dict:
    """批准环境一致性提示：比较相邻 apply 条目的 hostname / tty。

    把已有 environment 字段从"只存着"变成"可提示的信号"：若某次批准在
    hostname=A / tty=X 落下，下一次批准来自不同 hostname 或不同 tty，标一条
    "环境变更"，提醒工程师确认是否预期（换机器/换终端）。

    红线：
      - 不是身份认证——CLI 无身份、字段可自行构造，提示不构成信任依据；
      - 只提示、不判失败——不影响 ok、链合法性、状态转换（与 stale 同构）；
      - 历史日志无 environment 字段的 apply 条目跳过，不误报"环境变更"。
    """
    approvals = []
    for e in data.get('entries', []):
        if e.get('state') != 'apply':
            continue
        env = e.get('environment')
        if not isinstance(env, dict) or not env:
            continue
        approvals.append({
            'seq': e.get('seq'),
            'entryHash': e.get('entryHash'),
            'hostname': env.get('hostname'),
            'tty': env.get('tty'),
        })
    changes = []
    for prev, cur in zip(approvals, approvals[1:]):
        diff = {}
        for field in ('hostname', 'tty'):
            if prev.get(field) != cur.get(field):
                diff[field] = {'from': prev.get(field), 'to': cur.get(field)}
        if diff:
            changes.append({
                'fromSeq': prev['seq'], 'toSeq': cur['seq'],
                'fromEntryHash': prev.get('entryHash'),
                'toEntryHash': cur.get('entryHash'),
                'changed': diff,
            })
    return {
        'approvalCount': len(approvals),
        'envChangeCount': len(changes),
        'envChanges': changes,
        'note': '环境变更仅提示复核，不是身份认证、不改变链合法性；换机器或终端可能是预期行为。',
    }


# --------------------------------------------------------------------------
# schema / 状态机
# --------------------------------------------------------------------------
def load_schema(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def transition_allowed(schema: dict, from_state, to_state) -> bool:
    matrix = schema['x-stateTransitions']['matrix']
    key = 'null' if from_state is None else from_state
    return to_state in matrix.get(key, [])


# --------------------------------------------------------------------------
# 日志读写
# --------------------------------------------------------------------------
def load_log(path: str) -> dict:
    if not os.path.exists(path):
        raise SystemExit('日志不存在: %s（先用 init 创建）' % path)
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def save_log(path: str, data: dict) -> None:
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=False)
        f.write('\n')
    os.replace(tmp, path)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def ts_skew_seconds(entries: list, ts: str) -> float | None:
    """新时间戳相对链上末条的偏移秒数（正=前进，负=回拨）。

    用 datetime 比较而非字符串：偏移不同（如 +08:00 vs Z）的 ISO 串字典序不可靠。
    解析失败返回 None（不误伤旧日志），由 schema 层另行约束格式。
    """
    if not entries:
        return None
    try:
        prev = datetime.fromisoformat(entries[-1]['ts'])
        cur = datetime.fromisoformat(ts)
    except (ValueError, KeyError, TypeError):
        return None
    return (cur - prev).total_seconds()


def ts_monotonic(entries: list, ts: str) -> bool:
    """新时间戳不早于链上最后一条。墙钟回拨视为伪造信号，拒绝追加。"""
    skew = ts_skew_seconds(entries, ts)
    return True if skew is None else skew >= 0


def capture_environment(entries: list, ts: str) -> dict:
    """采集审批环境上下文（apply 条目专用，纳入 entryHash）。

    不是强认证——CLI 无身份、字段可自行构造——但能提高伪造心理成本、细化事后追溯：
      - tty：是否在交互终端落盘的批准
      - hostname / pid：哪台机器、哪个进程
      - python：解释器版本
      - tsSkewSec：本条与上条时间戳的偏移秒数（真实测量，不是恒 true 的标志；
        回拨已被 cmd_append 门禁拒绝，此处为正数或 0；首条为 null）
    """
    try:
        tty = bool(sys.stdin.isatty())
    except (AttributeError, ValueError):
        tty = False
    skew = ts_skew_seconds(entries, ts)
    return {
        'tty': tty,
        'hostname': socket.gethostname(),
        'pid': os.getpid(),
        'python': '%d.%d' % sys.version_info[:2],
        'tsSkewSec': None if skew is None else round(skew, 3),
    }


# --------------------------------------------------------------------------
# 校验：只追加 + 哈希链 + 状态转换
# --------------------------------------------------------------------------
class ChainError(Exception):
    pass


def verify_chain(schema: dict, data: dict) -> None:
    entries = data.get('entries', [])
    prev = None
    for idx, entry in enumerate(entries):
        where = 'entry #%d (seq=%r)' % (idx + 1, entry.get('seq'))

        if entry.get('seq') != idx + 1:
            raise ChainError('%s: seq 必须从 1 起连续递增，发现 %r' % (where, entry.get('seq')))

        if entry.get('prevHash') != prev:
            raise ChainError('%s: prevHash 与上一条 entryHash 不符（历史被改写或条目被删）' % where)

        recomputed = entry_hash(entry)
        if entry.get('entryHash') != recomputed:
            raise ChainError('%s: entryHash 校验失败（内容被改写）期望 %s 实际 %s'
                             % (where, recomputed, entry.get('entryHash')))

        if idx > 0:
            frm = entries[idx - 1].get('state')
            to = entry.get('state')
            if not transition_allowed(schema, frm, to):
                raise ChainError('%s: 非法状态转换 %s -> %s（见 x-stateTransitions）'
                                 % (where, frm, to))
            if entry.get('fromState') != frm:
                raise ChainError('%s: fromState=%r 与前一条 state=%r 不一致'
                                 % (where, entry.get('fromState'), frm))
        else:
            if not transition_allowed(schema, None, entry.get('state')):
                raise ChainError('%s: 首条状态必须是 inspect，实际 %r'
                                 % (where, entry.get('state')))

        prev = entry['entryHash']


def parse_evidence(ref: str) -> dict:
    """解析 kind:path:sha256，path 允许含 Windows 盘符冒号（C:/...）。

    split/rsplit 都会把 "artifact:C:/x.json:<sha>" 切错（盘符冒号紧邻分隔符），
    所以按结构匹配：kind 以字母开头，sha256 固定 64 位十六进制，path 吃中间全部。
    """
    m = re.match(r'^([A-Za-z][A-Za-z0-9_-]*):(.+):([0-9a-f]{64})$', ref)
    if not m:
        raise ValueError('--evidence 格式应为 kind:path:sha256，收到: %s' % ref)
    return {'kind': m.group(1), 'path': m.group(2), 'sha256': m.group(3)}


def check_apply_gate(schema: dict, entries: list, entry: dict) -> None:
    """apply 必须批准齐全、来源合法、diffHash 与最近一条 await_confirm 一致。

    只判空是不够的：approvalSource 必须落在 schema 枚举内，approvedBy 必须是
    human:<id>。否则 agent 自己写一条 approvedBy=agent:self / approvalSource=auto
    也能过门禁，人工审批就形同虚设。
    """
    for field in ('approvedBy', 'approvalSource', 'diffHash'):
        if not entry.get(field):
            raise ChainError('apply 缺少必填字段 %s（批准只能来自落盘记录，不接受命令行传入）' % field)

    allowed_sources = (schema.get('definitions', {})
                       .get('entry', {}).get('properties', {})
                       .get('approvalSource', {}).get('enum'))
    if allowed_sources and entry['approvalSource'] not in allowed_sources:
        raise ChainError('approvalSource=%r 不在 schema 允许的来源内：%s'
                         % (entry['approvalSource'], ', '.join(allowed_sources)))
    if not str(entry['approvedBy']).startswith('human:'):
        raise ChainError('approvedBy=%r 必须以 human: 开头：apply 只能由人工批准，'
                         'agent 不得自批' % entry['approvedBy'])

    pending = None
    for prev in reversed(entries):
        if prev.get('state') == 'await_confirm':
            pending = prev
            break
    if pending is None:
        raise ChainError('apply 之前没有 await_confirm 记录，拒绝执行')
    if pending.get('diffHash') != entry.get('diffHash'):
        raise ChainError('apply 的 diffHash 与 await_confirm 不一致（方案被替换或 diff 被改动）')


# --------------------------------------------------------------------------
# 子命令
# --------------------------------------------------------------------------
def cmd_init(args) -> int:
    if os.path.exists(args.log):
        raise SystemExit('日志已存在，拒绝覆盖: %s' % args.log)
    data = {
        'schemaVersion': '1.0.0',
        'project': {'path': args.project_path, 'name': args.name},
        'entries': [],
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
    save_log(args.log, data)
    print(canonical_json({'ok': True, 'log': args.log, 'project': data['project']}))
    return 0


def cmd_append(args) -> int:
    schema = load_schema(args.schema)
    data = load_log(args.log)
    entries = data['entries']
    verify_chain(schema, data)

    frm = None if args.from_state in (None, 'null', 'None') else args.from_state
    # --from 必须与链上真实末状态一致：否则一条 --from await_confirm 就能在
    # verify 之后写 apply，append 成功但链被写断（第四轮评审复现）。
    # 白名单只判 (from,to) 是否合法，不保证 from 就是当前状态，两者都要查。
    actual = entries[-1]['state'] if entries else None
    if frm != actual:
        raise SystemExit('--from=%r 与链上当前状态 %r 不符：只能从当前状态继续追加'
                         % (frm, actual))

    ts = now_iso()
    # 墙钟回拨拒绝：批准时间倒退是伪造/篡改链的信号（秒级粒度，同秒允许）
    if not ts_monotonic(entries, ts):
        skew = ts_skew_seconds(entries, ts)
        raise SystemExit('时间戳回拨：新记录 %s 早于链上末条 %s（偏移 %s 秒），拒绝追加；'
                         '若为时钟超前/历史遗留，请校准系统时间后重试'
                         % (ts, entries[-1].get('ts'), skew))

    entry = {
        'seq': len(entries) + 1,
        'id': args.id or ('e%03d' % (len(entries) + 1)),
        'ts': ts,
        'state': args.state,
        'fromState': frm,
        'actor': args.actor,
        'target': {'kind': args.target_kind, 'ref': args.target_ref},
        'evidence': [],
        'prevHash': entries[-1]['entryHash'] if entries else None,
    }
    for ev in args.evidence or []:
        try:
            entry['evidence'].append(parse_evidence(ev))
        except ValueError as exc:
            raise SystemExit(str(exc))
    if args.note:
        entry['note'] = args.note
    if args.diff_hash:
        entry['diffHash'] = args.diff_hash
    if args.approved_by:
        entry['approvedBy'] = args.approved_by
    if args.approval_source:
        entry['approvalSource'] = args.approval_source
    if args.triggered_by:
        # 根因回溯指针：必须指向链上已存在的条目 id，防止瞎填一个不存在/未来的 id。
        # 可选字段，不新增状态、不改变合法转换表；纳入 entryHash（下方统一计算）。
        known_ids = {e.get('id') for e in entries}
        if args.triggered_by not in known_ids:
            raise SystemExit('--triggered-by=%r 不在链上（已知 id: %s）'
                             % (args.triggered_by, ', '.join(sorted(str(x) for x in known_ids))))
        if args.triggered_by == entry['id']:
            raise SystemExit('--triggered-by 不得指向自身')
        entry['triggeredBy'] = args.triggered_by

    if not transition_allowed(schema, frm, args.state):
        raise SystemExit('非法状态转换 %r -> %r（见 x-stateTransitions）' % (frm, args.state))

    if args.state == 'apply':
        check_apply_gate(schema, entries, entry)
        # 审批环境上下文：纳入 entryHash，历史日志无此字段不受影响（哈希按条目自身内容算）。
        # 明确不是身份认证，只是提高伪造心理成本 + 事后追溯颗粒度（第二轮评审 P2）。
        entry['environment'] = capture_environment(entries, ts)
        # 批准时的依赖上下文锚点：纳入 entryHash，之后上游证据变了可被 check 标 stale。
        # 可选字段（工程目录不可定位时不写），历史日志无此字段仍合法。
        ch = context_hash(data)
        if ch:
            entry['contextHash'] = ch

    entry['entryHash'] = entry_hash(entry)
    entries.append(entry)
    save_log(args.log, data)
    print(canonical_json({'ok': True, 'seq': entry['seq'], 'state': entry['state'],
                          'entryHash': entry['entryHash']}))
    return 0


def verify_evidence(data: dict, base_dir: str) -> list:
    """重算每条 evidence 指向文件的 sha256，返回问题描述列表。

    parse_evidence 只管格式、verify_chain 只管链：写进假 sha 也能通过 check。
    本函数补上"证据文件真的存在且内容匹配"这一环（第四轮评审）。
    """
    problems = []
    for entry in data.get('entries', []):
        for ev in entry.get('evidence', []):
            path = ev.get('path', '')
            full = path if os.path.isabs(path) else os.path.join(base_dir, path)
            label = 'entry #%s %s' % (entry.get('seq'), path)
            if not os.path.isfile(full):
                problems.append('%s: 证据文件不存在' % label)
                continue
            with open(full, 'rb') as f:
                actual = hashlib.sha256(f.read()).hexdigest()
            if actual != ev.get('sha256'):
                problems.append('%s: sha256 不匹配（记录 %s / 实际 %s）'
                                % (label, ev.get('sha256'), actual))
    return problems


def cmd_check(args) -> int:
    schema = load_schema(args.schema)
    data = load_log(args.log)
    try:
        verify_chain(schema, data)
    except ChainError as exc:
        print(canonical_json({'ok': False, 'error': str(exc)}))
        return 1
    entries = data['entries']
    result = {'ok': True, 'entries': len(entries),
              'lastState': entries[-1]['state'] if entries else None,
              'lastHash': entries[-1]['entryHash'] if entries else None}
    # 批准失效标记：只标注 stale，不影响 ok / 链合法性（判断权留给工程师）。
    ctx = context_status(data)
    result['currentContextHash'] = ctx['currentContextHash']
    result['staleCount'] = ctx['staleCount']
    result['staleApprovals'] = [a for a in ctx['approvals'] if a['stale']]
    # 批准环境变更提示：只提示、不影响 ok 与链合法性（与 stale 同构）。
    envst = environment_status(data)
    result['envChangeCount'] = envst['envChangeCount']
    result['envChanges'] = envst['envChanges']
    if args.verify_evidence:
        # 相对路径以仓库根为基准（与 verify.evidence_arg 的 REPO_ROOT 一致）。
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        problems = verify_evidence(data, repo_root)
        result['evidenceChecked'] = True
        result['evidenceProblems'] = problems
        if problems:
            result['ok'] = False
            print(canonical_json(result))
            return 2
    print(canonical_json(result))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description='审批链状态机与哈希链校验', allow_abbrev=False)
    sub = p.add_subparsers(dest='cmd', required=True)

    i = sub.add_parser('init', help='初始化 decision-log', allow_abbrev=False)
    i.add_argument('--log', required=True)
    i.add_argument('--project-path', required=True, help='仓库内相对路径')
    i.add_argument('--name', required=True)
    i.set_defaults(func=cmd_init)

    a = sub.add_parser('append', help='追加一条状态记录', allow_abbrev=False)
    a.add_argument('--log', required=True)
    a.add_argument('--schema', default=DEFAULT_SCHEMA)
    a.add_argument('--state', required=True)
    a.add_argument('--from', dest='from_state', required=True)
    a.add_argument('--actor', required=True)
    a.add_argument('--target-kind', required=True)
    a.add_argument('--target-ref', required=True)
    a.add_argument('--id', default=None)
    a.add_argument('--note', default=None)
    a.add_argument('--diff-hash', default=None)
    a.add_argument('--evidence', action='append', default=None)
    a.add_argument('--approved-by', default=None)
    a.add_argument('--approval-source', default=None)
    a.add_argument('--triggered-by', default=None,
                   help='根因回溯：指向链上已存在条目的 id（verify 失败时指向触发它的 apply 条目）；'
                        '可选，不新增状态、不改变转换表')
    a.set_defaults(func=cmd_append)

    c = sub.add_parser('check', help='校验只追加与哈希链', allow_abbrev=False)
    c.add_argument('--log', required=True)
    c.add_argument('--schema', default=DEFAULT_SCHEMA)
    c.add_argument('--verify-evidence', action='store_true',
                   help='同时重算每条 evidence 文件的 sha256，核对是否匹配')
    c.set_defaults(func=cmd_check)

    x = sub.add_parser('context', help='查看依赖上下文哈希与 stale 批准标记', allow_abbrev=False)
    x.add_argument('--log', required=True)
    x.set_defaults(func=cmd_context)

    e = sub.add_parser('env', help='查看批准环境（hostname/tty）变更提示，只提示不判失败', allow_abbrev=False)
    e.add_argument('--log', required=True)
    e.set_defaults(func=cmd_env)
    return p


def cmd_context(args) -> int:
    data = load_log(args.log)
    print(canonical_json(context_status(data)))
    return 0


def cmd_env(args) -> int:
    data = load_log(args.log)
    print(canonical_json(environment_status(data)))
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
