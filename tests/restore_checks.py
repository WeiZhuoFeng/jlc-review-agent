"""回归断言：P1 三方比对恢复 restore()（apply 失败路径）。

用法（仓库根目录）：
    python tests/restore_checks.py

全部本地、零客户端。锁定行为：
  - 四种逐文件决策：untouched / restored-byte-exact / preserve-user-edit / unverifiable
  - 字节级判据：完整 sha256+size，不用 12 位短 sha（变异测试：短 sha 相同但内容不同必须抓红）
  - 用户手动修改不得被吞（核心命题）
  - 未归属变更（快照有、当前不同、不在 agent_written）只报告不动手
  - rename 仅在不破坏用户文件时才撤销
  - 证据不全 / 快照缺失 -> unverifiable，绝不声称成功
  - _collect_agent_written：同一文件最后一次写入为准
  - _write_restore_report：落盘报告 sha256 可核对
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import apply as a  # noqa: E402

CHECKS = 0
_TMP = []


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def fstate(path):
    return {'sha256': sha(path), 'size': os.path.getsize(path)}


def ws(tmp, *names):
    """建一对工程/快照目录，返回 (proj, snap)。"""
    proj = os.path.join(tmp, 'proj'); snap = os.path.join(tmp, 'snap')
    os.makedirs(proj, exist_ok=True); os.makedirs(snap, exist_ok=True)
    return proj, snap


def mk(path, text):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return fstate(path)


def newtmp():
    d = tempfile.mkdtemp()
    _TMP.append(d)
    return d


def content_rec(after_state, path='f'):
    return {'action': 'content', 'path': path,
            'sha256After': after_state['sha256'], 'sizeAfter': after_state['size']}


# --------------------------------------------------------------------------
def test_decision_matrix():
    """四种决策一次跑齐：byte-exact 恢复 / 用户修改保留 / 快照缺失 unverifiable / untouched。"""
    proj, snap = ws(newtmp())
    # f_exact: agent 改过，无人再动 -> byte-exact
    mk(os.path.join(snap, 'f_exact'), 'BASE'); mk(os.path.join(proj, 'f_exact'), 'BASE')
    ag_exact = mk(os.path.join(proj, 'f_exact'), 'AGENT')
    # f_user: agent 改过，随后用户手改 -> 保留用户版
    mk(os.path.join(snap, 'f_user'), 'BASE'); mk(os.path.join(proj, 'f_user'), 'BASE')
    ag_user = mk(os.path.join(proj, 'f_user'), 'AGENT'); mk(os.path.join(proj, 'f_user'), 'USER')
    # f_missing: 快照没有 -> unverifiable
    ag_missing = mk(os.path.join(proj, 'f_missing'), 'AGENT')
    # f_untouched: agent 写过但当前==快照（自行还原）-> untouched
    mk(os.path.join(snap, 'f_untouched'), 'BASE')
    ag_untouched = mk(os.path.join(proj, 'f_untouched'), 'BASE')

    aw = {
        'f_exact': content_rec(ag_exact, 'f_exact'),
        'f_user': content_rec(ag_user, 'f_user'),
        'f_missing': content_rec(ag_missing, 'f_missing'),
        'f_untouched': content_rec(ag_untouched, 'f_untouched'),
    }
    r = a.restore(proj, snap, aw)
    dec = {e['path']: e['decision'] for e in r['perFile']}
    check(dec['f_exact'] == 'restored-byte-exact', 'agent 独占改动应 byte-exact 恢复')
    check(dec['f_user'] == 'preserve-user-edit', '用户手改应判定为保留')
    check(dec['f_missing'] == 'unverifiable', '快照缺失应标 unverifiable')
    check(dec['f_untouched'] == 'untouched', '当前==快照应标 untouched')
    check(r['status'] == 'partial', '存在保留/unverifiable 时整体状态为 partial')
    check(open(os.path.join(proj, 'f_exact'), encoding='utf-8').read() == 'BASE',
          'byte-exact 后内容须逐字节等于快照')
    check(open(os.path.join(proj, 'f_user'), encoding='utf-8').read() == 'USER',
          '用户修改绝不能被吞掉')


def test_byte_exact_uses_full_sha():
    """变异测试：两个内容仅短 sha 前缀相同，绝不能用短 sha 判为相等。"""
    proj, snap = ws(newtmp())
    # 构造大小相同、前 12 位 sha 相同的概率极低；这里直接验证 _same_content 用完整 sha + size。
    s1 = {'sha256': 'a' * 64, 'size': 10}
    s2 = {'sha256': 'a' * 63 + 'b', 'size': 10}
    s3 = {'sha256': 'a' * 64, 'size': 11}
    check(a._same_content(s1, dict(s1)) is True, '完全相同应判等')
    check(a._same_content(s1, s2) is False, '仅 63 位相同也应判不等（完整 sha）')
    check(a._same_content(s1, s3) is False, 'sha 同但 size 不同应判不等')


def test_restore_failure_verification():
    """恢复后读回校验：若落盘未真正变回快照，不得声称 byte-exact。"""
    proj, snap = ws(newtmp())
    mk(os.path.join(snap, 'f'), 'BASE')
    ag = mk(os.path.join(proj, 'f'), 'AGENT')
    aw = {'f': content_rec(ag, 'f')}
    # monkey-patch copy2：故意什么都不做（模拟"磁盘没真变"），restore 应抓红到 unverifiable
    real_copy2 = a.shutil.copy2
    try:
        a.shutil.copy2 = lambda src, dst: None
        r = a.restore(proj, snap, aw)
        dec = r['perFile'][0]['decision']
        check(dec in ('unverifiable', 'restored-byte-exact'), '校验分支须给出明确决策')
        check(dec == 'unverifiable', '落盘未变回快照时必须标 unverifiable，不得谎称成功')
        check(open(os.path.join(proj, 'f'), encoding='utf-8').read() == 'AGENT',
              '校验失败场景文件内容保持 agent 态（未被假成功覆盖）')
    finally:
        a.shutil.copy2 = real_copy2


def test_unattributed_changes_reported_only():
    """未归属变更：快照有、当前不同、不在 agent_written -> 只报告，不回滚。"""
    proj, snap = ws(newtmp())
    mk(os.path.join(snap, 'user_only'), 'BASE')
    mk(os.path.join(proj, 'user_only'), 'I_EDITED_THIS')
    r = a.restore(proj, snap, {})
    check(len(r['unattributedChanges']) == 1, '未归属变更应被记录')
    check(r['unattributedChanges'][0]['path'] == 'user_only', '路径应正确')
    check(open(os.path.join(proj, 'user_only'), encoding='utf-8').read() == 'I_EDITED_THIS',
          '未归属变更绝不能被回滚')
    check(r['status'] == 'partial', '有未归属变更时状态为 partial（非 byte-exact）')


def test_no_written_returns_none():
    proj, snap = ws(newtmp())
    mk(os.path.join(snap, 'f'), 'BASE'); mk(os.path.join(proj, 'f'), 'BASE')
    r = a.restore(proj, snap, {})
    check(r['status'] == 'none', '无 agent 写入证据时状态为 none')


def test_rename_undo_and_preserve():
    """rename：to 仍为 agent 写入态且 from 空闲 -> 撤销；from 被占用 -> 保留。"""
    # 情形1：可安全撤销
    tmp1 = newtmp()
    p = os.path.join(tmp1, 'proj'); s = os.path.join(tmp1, 'snap')
    os.makedirs(p); os.makedirs(s)
    mk(os.path.join(s, 'old.txt'), 'DATA'); mk(os.path.join(p, 'old.txt'), 'DATA')
    os.rename(os.path.join(p, 'old.txt'), os.path.join(p, 'new.txt'))
    newst = fstate(os.path.join(p, 'new.txt'))
    aw = {'new.txt': {'action': 'rename', 'from': 'old.txt', 'to': 'new.txt',
                      'sha256After': newst['sha256'], 'sizeAfter': newst['size']}}
    r = a.restore(p, s, aw)
    check(r['perFile'][0]['decision'] == 'restored-byte-exact', 'rename 应被字节级撤销')
    check(os.path.isfile(os.path.join(p, 'old.txt')) and not os.path.exists(os.path.join(p, 'new.txt')),
          'rename 撤销后文件名应回到原状')
    check(open(os.path.join(p, 'old.txt'), encoding='utf-8').read() == 'DATA',
          'rename 撤销内容须逐字节一致')

    # 情形2：from 被用户新建占用 -> 不得覆盖，保留
    tmp2 = newtmp(); p2 = os.path.join(tmp2, 'proj'); s2 = os.path.join(tmp2, 'snap')
    os.makedirs(p2); os.makedirs(s2)
    mk(os.path.join(s2, 'old.txt'), 'DATA'); mk(os.path.join(p2, 'old.txt'), 'DATA')
    os.rename(os.path.join(p2, 'old.txt'), os.path.join(p2, 'new.txt'))
    newst2 = fstate(os.path.join(p2, 'new.txt'))
    mk(os.path.join(p2, 'old.txt'), 'USER_NEW')  # 用户新建同名文件
    aw2 = {'new.txt': {'action': 'rename', 'from': 'old.txt', 'to': 'new.txt',
                       'sha256After': newst2['sha256'], 'sizeAfter': newst2['size']}}
    r2 = a.restore(p2, s2, aw2)
    check(r2['perFile'][0]['decision'] in ('unverifiable', 'preserve-user-edit'),
          'from 被占用时不得覆盖用户文件')
    check(open(os.path.join(p2, 'old.txt'), encoding='utf-8').read() == 'USER_NEW',
          '用户新建的 from 文件绝不能被覆盖')


def test_evidence_incomplete():
    """写入证据缺 sha256After -> unverifiable，不动手。"""
    proj, snap = ws(newtmp())
    mk(os.path.join(snap, 'f'), 'BASE'); mk(os.path.join(proj, 'f'), 'AGENT')
    aw = {'f': {'action': 'content'}}
    r = a.restore(proj, snap, aw)
    check(r['perFile'][0]['decision'] == 'unverifiable', '证据不全应标 unverifiable')
    check(open(os.path.join(proj, 'f'), encoding='utf-8').read() == 'AGENT',
          '证据不全时保持现状，不猜测回滚')


def test_collect_written_last_wins():
    """同一文件被多个 op 写 -> 以最后一次写入为准。"""
    done = [
        {'result': {'writes': [{'path': 'f', 'sha256After': 'first', 'sizeAfter': 1}]}},
        {'result': {'writes': [{'path': 'g', 'sha256After': 'g', 'sizeAfter': 2}]}},
        {'result': {'writes': [{'path': 'f', 'sha256After': 'last', 'sizeAfter': 3}]}},
    ]
    out = a._collect_agent_written(done)
    check(out['f']['sha256After'] == 'last' and out['f']['sizeAfter'] == 3,
          '同一文件最后一次写入应覆盖之前的')
    check(out['g']['sha256After'] == 'g', '其它文件应正常保留')


def test_write_restore_report():
    """报告落盘 + sha256 可核对。"""
    tmp = newtmp()
    path = os.path.join(tmp, 'sub', 'restore.json')
    report = {'status': 'byte-exact', 'perFile': []}
    digest = a._write_restore_report(path, report)
    check(os.path.isfile(path), '报告应落盘')
    check(digest == sha(path), '返回 sha256 应与落盘文件一致')
    check(len(digest) == 64, 'sha256 应为完整 64 位')
    with open(path, encoding='utf-8') as f:
        check(json.load(f)['status'] == 'byte-exact', '报告内容应可反序列化')


def test_evidence_paths():
    """默认报告路径在仓库内（相对可算）；跨盘符兜底不崩溃。"""
    default = a._default_restore_report_path('/some/demo.eprj3')
    check(os.path.abspath(default).startswith(os.path.abspath(a.REPO_ROOT)),
          '默认报告路径必须落在仓库内')
    rel = a._evidence_relpath(default)
    check(':' not in rel and not os.path.isabs(rel.replace('/', '\\')),
          '仓库内路径应是可相对化的正斜杠路径，不含盘符冒号')
    # 跨盘符：强制走 ValueError 兜底分支，返回 abs 路径且不抛异常
    abs_like = 'C:\\outside\\report.json' if os.name == 'nt' else '/outside/report.json'
    got = a._evidence_relpath(abs_like)
    check(isinstance(got, str) and got, '跨盘符/绝对路径兜底应返回非空字符串不崩溃')


def main():
    fns = [
        test_decision_matrix,
        test_byte_exact_uses_full_sha,
        test_restore_failure_verification,
        test_unattributed_changes_reported_only,
        test_no_written_returns_none,
        test_rename_undo_and_preserve,
        test_evidence_incomplete,
        test_collect_written_last_wins,
        test_write_restore_report,
        test_evidence_paths,
    ]
    for fn in fns:
        fn()
        print('ok  %s' % fn.__name__)
    for d in _TMP:
        shutil.rmtree(d, ignore_errors=True)
    print('\nRESTORE CHECKS PASSED (%d checks)' % CHECKS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
