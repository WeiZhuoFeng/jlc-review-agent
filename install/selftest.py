#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""install/selftest.py — 安装自检（纯标准库，不改工程、不调客户端）。

检查三件事：
  1. 仓库侧交付物齐全（Skill 源、规则、schema、脚本、测试、启动提示词）；
  2. WorkBuddy 用户级技能目录已安装 SKILL.md / reference / _repo-pointer.json，
     且指针指回当前仓库（避免规则与代码双份事实来源）；
  3. 可选跑十三套纯本地回归（--run-tests），并给出逐套退出码。

用法：
  python install/selftest.py
  python install/selftest.py --run-tests        # 连带跑十三套回归
  python install/selftest.py --skill-dir /path/to/skills/reviews --out evidence.json

输出：stdout 是 JSON（含 ok / checks / ts）；--out 同时落盘同一份 JSON。
退出码：0 全部通过；1 有失败项。DSH 是否自动加载 *不由本脚本判定*——
那需要用户本人在全新 DSH 窗口实测。本脚本只在仓库存在合法实测证据文件
（install/autoload-evidence.json 且 verified=true、machine 与当前主机一致）时，
才如实回显 dshAutoLoadVerified:true；证据跨机器不迁移，无证据、机器不匹配或
字段不全一律 false，绝不冒充已验证。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone

REQUIRED_REPO_FILES = (
    'jlc-review.py',
    'skills/review/SKILL.md',
    'skills/review/reference/api-names.md',
    'rules/dfm.json',
    '.review/decision-log.schema.json',
    'scripts/report.py',
    'scripts/apply.py',
    'tests/report_checks.py',
    'install/START_PROMPT.txt',
)
TEST_SUITES = (
    ('schema', ['.review/decision-log.schema.json']),
    ('state', []),
    ('apply', []),
    ('report', []),
    ('silk', []),
    ('cli', []),
    ('plan', []),
    ('interface', []),
    ('pcb_ops', []),
    ('restore', []),
    ('evidence_gate', []),
    ('supply_candidates', []),
    ('validate_rules', []),
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def norm(path: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(os.path.expanduser(path))))


def default_skill_dir() -> str:
    """优先环境变量，其次 WorkBuddy 用户级 reviews 目录。"""
    return (os.environ.get('WORKBUDDY_SKILL_DIR')
            or os.path.join(os.path.expanduser('~'), '.workbuddy', 'skills', 'reviews'))


def add_result(results, cid, ok, detail, **extra):
    rec = {'id': cid, 'ok': bool(ok), 'detail': detail}
    rec.update(extra)
    results.append(rec)
    return rec


def check_repo(results, repo: str):
    missing = [p for p in REQUIRED_REPO_FILES
               if not os.path.isfile(os.path.join(repo, *p.split('/')))]
    add_result(results, 'repo-files', not missing,
               '仓库交付物齐全' if not missing else '缺少：' + ', '.join(missing),
               required=list(REQUIRED_REPO_FILES), missing=missing)


def check_skill_install(results, repo: str, skill_dir: str):
    skill_md = os.path.join(skill_dir, 'SKILL.md')
    ref_md = os.path.join(skill_dir, 'reference', 'api-names.md')
    pointer_path = os.path.join(skill_dir, '_repo-pointer.json')
    add_result(results, 'skill-md', os.path.isfile(skill_md),
               '已安装 Skill：%s' % skill_md if os.path.isfile(skill_md)
               else '未找到 %s（先跑 install-skill.ps1 / .sh）' % skill_md)
    if os.path.isfile(skill_md):
        add_result(results, 'skill-md-sha256', True, sha256_file(skill_md),
                   path=skill_md, sha256=sha256_file(skill_md))

    add_result(results, 'skill-reference', os.path.isfile(ref_md),
               'reference/api-names.md 已安装' if os.path.isfile(ref_md)
               else '缺少 reference/api-names.md')

    if not os.path.isfile(pointer_path):
        add_result(results, 'repo-pointer', False,
                   '缺少 %s（Skill 内相对路径无法解析）' % pointer_path)
        return
    try:
        with open(pointer_path, encoding='utf-8') as f:
            pointer = json.load(f)
    except (OSError, ValueError) as exc:
        add_result(results, 'repo-pointer', False, '指针 JSON 解析失败：%s' % exc)
        return
    pointed = pointer.get('repoRoot')
    ok = bool(pointed) and norm(pointed) == norm(repo)
    add_result(results, 'repo-pointer', ok,
               '_repo-pointer.json 指回当前仓库' if ok
               else '指针 repoRoot=%r 与当前仓库 %r 不一致' % (pointed, repo),
               pointed=pointed, expected=norm(repo))


def check_start_prompt(results, repo: str):
    path = os.path.join(repo, 'install', 'START_PROMPT.txt')
    if not os.path.isfile(path):
        add_result(results, 'start-prompt', False, '缺少 START_PROMPT.txt')
        return
    with open(path, encoding='utf-8') as f:
        text = f.read()
    ok = ('SKILL.md' in text and 'await_confirm' in text and '不得自行写入工程' in text)
    add_result(results, 'start-prompt', ok,
               '启动提示词含 Skill 加载与 await_confirm 门禁'
               if ok else '启动提示词缺少 Skill 加载 / await_confirm / 禁止自行写入三要素')


def run_regressions(results, repo: str):
    for name, extra in TEST_SUITES:
        cmd = [sys.executable, os.path.join('tests', name + '_checks.py')] + extra
        try:
            proc = subprocess.run(cmd, cwd=repo, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True,
                                  encoding='utf-8', errors='replace', timeout=180)
            out = (proc.stdout or '').strip().splitlines()
            tail = out[-1] if out else '(no output)'
            add_result(results, 'regression-' + name, proc.returncode == 0,
                       tail, exitCode=proc.returncode)
        except Exception as exc:
            add_result(results, 'regression-' + name, False, '运行失败：%s' % exc)


def read_autoload_evidence(repo: str, hostname: str | None = None) -> dict:
    """读取人工实测证据，决定 dshAutoLoadVerified。

    只有证据文件存在、verified 为 true、machine 与当前主机一致、且具备判定
    所需的最小字段时，才回显已验证；其余情况一律 false —— 自检脚本自身绝不
    冒充已验证，旧机器的证据也不跨机器迁移。
    """
    empty = {'verified': False, 'reason': 'no-evidence',
             'verifiedOn': None, 'dshVersion': None, 'machine': None}
    path = os.path.join(repo, 'install', 'autoload-evidence.json')
    if not os.path.isfile(path):
        return empty
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {**empty, 'reason': 'unreadable-evidence'}
    required = ('verified', 'machine', 'verifiedOn', 'verdict',
                'method', 'observed', 'reportedBy')
    if not all(k in data for k in required):
        return {**empty, 'reason': 'incomplete-evidence'}
    if data.get('verified') is not True or data.get('verdict') != 'auto-load-effective':
        return {**empty, 'reason': 'not-verified'}
    current = (hostname or socket.gethostname()).strip().lower()
    recorded = str(data.get('machine') or '').strip().lower()
    if not recorded or recorded != current:
        return {**empty, 'reason': 'machine-mismatch', 'machine': recorded}
    return {
        'verified': True,
        'reason': 'human-evidence',
        'verifiedOn': data['verifiedOn'],
        'machine': recorded,
        'dshVersion': data.get('dshVersion'),
        'method': data['method'],
        'observed': data['observed'],
        'reportedBy': data['reportedBy'],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='审查 Skill 安装自检')
    parser.add_argument('--repo', default=os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), help='仓库根（默认取脚本上级目录）')
    parser.add_argument('--skill-dir', default=default_skill_dir(),
                        help='已安装 Skill 目录（默认 ~/.workbuddy/skills/reviews）')
    parser.add_argument('--run-tests', action='store_true', help='连带跑十三套本地回归')
    parser.add_argument('--out', help='把 JSON 结果同时写到该路径')
    args = parser.parse_args(argv)

    results = []
    check_repo(results, args.repo)
    check_skill_install(results, args.repo, args.skill_dir)
    check_start_prompt(results, args.repo)
    if args.run_tests:
        run_regressions(results, args.repo)

    evidence = read_autoload_evidence(args.repo)
    if evidence['verified']:
        note = ('已据本人新窗口实测证据回显生效：%s（机器：%s，宿主版本：%s）。'
                '证据由 install/autoload-evidence.json 提供，非本脚本自证。'
                % (evidence['verifiedOn'], evidence['machine'], evidence['dshVersion']))
    elif evidence['reason'] == 'machine-mismatch':
        note = ('本自检不判定宿主从新窗口自动加载；证据文件的 machine 与当前主机不匹配'
                '（证据不跨机器迁移），输出 false，需在本机本人新窗口实测后回填。')
    else:
        note = ('本自检不判定宿主从新窗口自动加载；无有效实测证据'
                '（install/autoload-evidence.json），输出 false。')

    report = {
        'ok': all(r['ok'] for r in results),
        'ts': utc_now(),
        'repoRoot': norm(args.repo),
        'skillDir': norm(args.skill_dir),
        'dshAutoLoadVerified': evidence['verified'],
        'dshAutoLoadNote': note,
        'dshAutoLoadEvidence': {
            'reason': evidence['reason'],
            'verifiedOn': evidence['verifiedOn'],
            'machine': evidence['machine'],
            'dshVersion': evidence['dshVersion'],
        },
        'checks': results,
    }
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    print(payload)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(payload + '\n')
    return 0 if report['ok'] else 1


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == '__main__':
    sys.exit(main())
