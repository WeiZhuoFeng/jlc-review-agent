#!/usr/bin/env python3
"""apply 阶段：白名单写入 + 工程快照 + 失败回滚。

三条硬约束：
  1. 没有任何跳过审批的参数（不存在 --force / --yes / --skip-approve）。
  2. 批准只认已落盘的 apply 条目（approvedBy / approvalSource / diffHash），
     不接受命令行传入的批准信息。
  3. 操作必须命中 ALLOWED_OPS 白名单，列表外直接拒绝；白名单是机器可读的。

用法（批准动作由人先写入日志）：
  python scripts/state.py append --log <log> --state apply --from await_confirm \
      --approved-by human:<id> --approval-source human-cli --diff-hash <sha256:..> ...
  python scripts/apply.py --log <log> --diff <diff.json> --project <x.eprj3> \
      --snapshot <snapshot_dir> --actor agent:review
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state  # noqa: E402


# --------------------------------------------------------------------------
# 机器可读白名单：只有这里列出的 op 允许执行
# --------------------------------------------------------------------------
def _op_rename(project_dir: str, change: dict) -> dict:
    """交付物改名：只在工程目录内、且不覆盖已有文件。"""
    src_name = change['params']['from']
    dst_name = change['params']['to']
    src = os.path.abspath(os.path.join(project_dir, src_name))
    dst = os.path.abspath(os.path.join(project_dir, dst_name))
    if os.path.dirname(src) != os.path.abspath(project_dir):
        raise PermissionError('源文件不在工程根目录：%s' % src_name)
    if os.path.dirname(dst) != os.path.abspath(project_dir):
        raise PermissionError('目标文件不在工程根目录：%s' % dst_name)
    if not os.path.isfile(src):
        raise FileNotFoundError(src_name)
    if os.path.exists(dst):
        raise FileExistsError(dst_name)
    os.rename(src, dst)
    return {'renamed': [src_name, dst_name]}


def _not_implemented(op: str):
    def _handler(project_dir: str, change: dict) -> dict:
        raise NotImplementedError(
            '%s 需要 EDA 客户端桥（Source API），骨架阶段未实现；拒绝假装成功' % op)
    return _handler


ALLOWED_OPS = {
    'sch.setNoConnect': _not_implemented('sch.setNoConnect'),
    'sch.replacePart': _not_implemented('sch.replacePart'),
    'sch.addDecap': _not_implemented('sch.addDecap'),
    'sch.fixNetLabel': _not_implemented('sch.fixNetLabel'),
    'pcb.silkAvoid': _not_implemented('pcb.silkAvoid'),
    'pcb.edgeFit': _not_implemented('pcb.edgeFit'),
    'pcb.keepout': _not_implemented('pcb.keepout'),
    'deliverable.rename': _op_rename,
}


def load_last_apply(log_path: str, schema_path: str) -> dict:
    schema = state.load_schema(schema_path)
    data = state.load_log(log_path)
    state.verify_chain(schema, data)
    entries = data['entries']
    if not entries or entries[-1].get('state') != 'apply':
        raise SystemExit('最后一条状态不是 apply（当前 %r）：必须先有落盘的批准条目'
                         % (entries[-1].get('state') if entries else None))
    entry = entries[-1]
    for field in ('approvedBy', 'approvalSource', 'diffHash'):
        if not entry.get(field):
            raise SystemExit('apply 条目缺少 %s：批准只认落盘记录' % field)
    return entry


def snapshot(project_dir: str, snapshot_dir: str) -> None:
    if os.path.exists(snapshot_dir):
        raise SystemExit('快照目录已存在，拒绝覆盖：%s' % snapshot_dir)
    shutil.copytree(project_dir, snapshot_dir)


def rollback(project_dir: str, snapshot_dir: str) -> None:
    if os.path.isdir(snapshot_dir):
        if os.path.isdir(project_dir):
            shutil.rmtree(project_dir)
        shutil.copytree(snapshot_dir, project_dir)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description='apply 阶段（无跳过审批的参数；批准只认落盘记录）')
    p.add_argument('--log', required=True)
    p.add_argument('--diff', required=True)
    p.add_argument('--project', required=True)
    p.add_argument('--snapshot', required=True, help='快照目录（不得已存在）')
    p.add_argument('--actor', required=True)
    p.add_argument('--schema', default=state.DEFAULT_SCHEMA)
    args = p.parse_args(argv)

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
        raise SystemExit('diffHash 不一致：落盘批准=%s 当前 diff=%s（方案被改动）'
                         % (entry['diffHash'], recomputed))

    # 执行前先校验全部 op 都在白名单
    for change in diff['changes']:
        if change['op'] not in ALLOWED_OPS:
            raise SystemExit('操作不在白名单内，拒绝执行：%s' % change['op'])

    project_dir = os.path.abspath(args.project)
    snapshot_dir = os.path.abspath(args.snapshot)
    snapshot(project_dir, snapshot_dir)

    done = []
    try:
        for change in diff['changes']:
            done.append(ALLOWED_OPS[change['op']](project_dir, change))
    except Exception as exc:  # noqa: BLE001
        rollback(project_dir, snapshot_dir)
        state.main(['append', '--log', args.log, '--schema', args.schema,
                    '--state', 'aborted', '--from', 'apply', '--actor', args.actor,
                    '--target-kind', 'project', '--target-ref', os.path.basename(project_dir),
                    '--note', '写入失败并已回滚：%s' % exc])
        print(json.dumps({'ok': False, 'rolledBack': True, 'error': str(exc)},
                         ensure_ascii=False))
        return 3

    print(json.dumps({'ok': True, 'applied': len(done), 'snapshot': snapshot_dir,
                      'results': done}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
