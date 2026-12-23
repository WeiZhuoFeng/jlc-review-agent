"""state.py 行为验证：正例走通、反例必须被拒绝。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

PY = sys.executable
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, '..', 'scripts', 'state.py')
SCHEMA = os.path.join(HERE, '..', '.review', 'decision-log.schema.json')

PASS = 0


def run(*args):
    # 固定 encoding + errors：用户环境若设 PYTHONIOENCODING=gbk 等，默认 text=True
    # 会按本地编码解码子进程输出而抛 UnicodeDecodeError，导致断言误判。
    return subprocess.run([PY, STATE] + list(args), capture_output=True, text=True,
                          encoding='utf-8', errors='replace')


def expect_ok(label, *args):
    global PASS
    r = run(*args)
    assert r.returncode == 0, '%s 期望成功，实际 %d\n%s%s' % (label, r.returncode, r.stdout, r.stderr)
    PASS += 1
    return r


def expect_fail(label, *args):
    global PASS
    r = run(*args)
    assert r.returncode != 0, '%s 期望被拒绝，实际成功\n%s' % (label, r.stdout)
    PASS += 1
    return r


def main():
    global PASS
    tmp = tempfile.mkdtemp(prefix='state-test-')
    log = os.path.join(tmp, 'decision-log.json')
    try:
        expect_ok('init', 'init', '--log', log, '--project-path',
                  'examples/demo.eprj3', '--name', 'demo')
        expect_ok('inspect', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'inspect', '--from', 'null', '--actor', 'agent:test',
                  '--target-kind', 'project', '--target-ref', 'demo.eprj3')
        expect_ok('plan', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'plan', '--from', 'inspect', '--actor', 'agent:test',
                  '--target-kind', 'pin', '--target-ref', 'U1.6')
        expect_ok('await_confirm', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'await_confirm', '--from', 'plan', '--actor', 'agent:test',
                  '--target-kind', 'pin', '--target-ref', 'U1.6',
                  '--diff-hash', 'sha256:' + 'a' * 64)

        # 反例 1：apply 缺批准
        expect_fail('apply-no-approval', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6',
                    '--diff-hash', 'sha256:' + 'a' * 64)

        # 反例 2：apply 的 diffHash 与 await_confirm 不一致
        expect_fail('apply-wrong-diff', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6',
                    '--diff-hash', 'sha256:' + 'b' * 64,
                    '--approved-by', 'human:tester', '--approval-source', 'human-cli')

        # 反例 2b：approvalSource 不在 schema 枚举内（auto 不是人工批准来源）
        expect_fail('apply-auto-source', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6',
                    '--diff-hash', 'sha256:' + 'a' * 64,
                    '--approved-by', 'human:tester', '--approval-source', 'auto')

        # 反例 2c：approvedBy 不是 human:<id>（agent 不得自批）
        expect_fail('apply-agent-self-approve', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6',
                    '--diff-hash', 'sha256:' + 'a' * 64,
                    '--approved-by', 'agent:self', '--approval-source', 'human-cli')

        # 正例：带批准且 diffHash 一致
        expect_ok('apply', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                  '--target-kind', 'pin', '--target-ref', 'U1.6',
                  '--diff-hash', 'sha256:' + 'a' * 64,
                  '--approved-by', 'human:tester', '--approval-source', 'human-cli')
        expect_ok('verify', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'verify', '--from', 'apply', '--actor', 'agent:test',
                  '--target-kind', 'pin', '--target-ref', 'U1.6')

        # 正例：apply 条目带审批环境上下文，且字段纳入哈希链。
        data = json.load(open(log, encoding='utf-8'))
        apply_entry = [e for e in data['entries'] if e['state'] == 'apply'][-1]
        env = apply_entry.get('environment') or {}
        for key in ('tty', 'hostname', 'pid', 'python', 'tsSkewSec'):
            assert key in env, 'apply.environment 缺字段 %s' % key
        assert isinstance(env['tsSkewSec'], (int, float)) and env['tsSkewSec'] >= 0, \
            '正常追加应 tsSkewSec>=0（真实偏移，非恒 true 标志）：%r' % env.get('tsSkewSec')
        # 篡改 environment 必须破坏 entryHash → check 失败
        tampered_env = os.path.join(tmp, 'tampered-env-log.json')
        d2 = json.load(open(log, encoding='utf-8'))
        [e for e in d2['entries'] if e['state'] == 'apply'][-1]['environment']['hostname'] = 'forged'
        json.dump(d2, open(tampered_env, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
        expect_fail('tamper-environment', 'check', '--log', tampered_env, '--schema', SCHEMA)
        PASS += 1

        # 反例 3：非法状态转换（verify -> apply 不允许）
        expect_fail('illegal-transition', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'verify', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6')

        # 反例 3b：--from 与链上当前状态不符（verify 状态下伪称 await_confirm）
        expect_fail('from-state-mismatch', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'apply', '--from', 'await_confirm', '--actor', 'agent:test',
                    '--target-kind', 'pin', '--target-ref', 'U1.6',
                    '--diff-hash', 'sha256:' + 'a' * 64,
                    '--approved-by', 'human:tester', '--approval-source', 'human-cli')

        expect_ok('check-clean', 'check', '--log', log, '--schema', SCHEMA)
        expect_ok('check-evidence-empty', 'check', '--log', log, '--schema', SCHEMA,
                  '--verify-evidence')

        # 反例 4：篡改历史条目内容，哈希链必须报错
        data = json.load(open(log, encoding='utf-8'))
        data['entries'][1]['actor'] = 'agent:tampered'
        json.dump(data, open(log + '.tampered', 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=2)
        expect_fail('tamper', 'check', '--log', log + '.tampered', '--schema', SCHEMA)

        # 反例 5：删除中间条目，seq 连续性必须报错
        data = json.load(open(log, encoding='utf-8'))
        del data['entries'][2]
        json.dump(data, open(log + '.deleted', 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=2)
        expect_fail('deleted-entry', 'check', '--log', log + '.deleted', '--schema', SCHEMA)

        # 反例 6：plan 前置门禁——当前状态是 verify 时必须拒绝，且不得写出 diff.json。
        # 旧实现先写 diff 后查状态，误跑一次 plan 就会覆盖待批准方案。
        plan_py = os.path.join(HERE, '..', 'scripts', 'plan.py')
        inspect_json = os.path.join(HERE, 'evidence', 'case3', 'inspect.json')
        proposal_json = os.path.join(HERE, 'evidence', 'case3', 'proposal.json')
        plan_out = os.path.join(tmp, 'plan-out')
        r = subprocess.run(
            [PY, plan_py, '--inspect', inspect_json, '--proposal', proposal_json,
             '--out', plan_out, '--log', log, '--actor', 'agent:test'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
        assert r.returncode != 0, 'plan 在 verify 状态应被拒绝，实际成功'
        assert not os.path.isfile(os.path.join(plan_out, 'diff.json')), \
            'plan 被拒绝时不得写出 diff.json（会污染待批准方案）'
        PASS += 1

        # 反例 7：evidence 文件缺失时 --verify-evidence 必须报错。
        # 注意要重算 entryHash/prevHash，否则会先被哈希链拦住，测不到证据校验。
        sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
        import state as st
        fake_ev = os.path.join(tmp, 'fake-evidence-log.json')
        data = json.load(open(log, encoding='utf-8'))
        data['entries'][4]['evidence'] = [
            {'kind': 'artifact', 'path': 'no/such/file.json', 'sha256': '0' * 64}]
        for i, e in enumerate(data['entries']):
            e['prevHash'] = (data['entries'][i - 1]['entryHash']
                             if i else None)
            e['entryHash'] = st.entry_hash(e)
        json.dump(data, open(fake_ev, 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=2)
        expect_fail('evidence-missing', 'check', '--log', fake_ev,
                    '--schema', SCHEMA, '--verify-evidence')
        # 不带 --verify-evidence 时仍只看链，保持向后兼容
        expect_ok('evidence-skip-by-default', 'check', '--log', fake_ev, '--schema', SCHEMA)

        # 时间戳单调性：回拨拒绝、相同秒允许、跨时区正确比较。
        assert st.ts_monotonic([], '2026-12-11T00:00:00+08:00') is True, '空链单调'
        assert st.ts_monotonic([{'ts': '2026-12-11T00:00:00+08:00'}],
                               '2026-12-11T00:00:00+08:00') is True, '同秒允许'
        assert st.ts_monotonic([{'ts': '2026-12-11T00:00:00+08:00'}],
                               '2026-12-10T23:00:00+08:00') is False, '回拨拒绝'
        # 跨时区：08:00 的 01:00 = UTC 的 17:00(前一日)，后者更大 → 单调
        assert st.ts_monotonic([{'ts': '2026-12-11T01:00:00+08:00'}],
                               '2026-12-10T18:00:00Z') is True, '跨时区前进用 datetime'
        # 关键补测：跨时区**回拨**必须 False。若实现用字符串字典序或解析失败恒 True，
        # 这条会挂——防止"测了跨时区却测不出到底用没用 datetime"（评审 P2）。
        assert st.ts_monotonic([{'ts': '2026-12-11T00:00:00Z'}],
                               '2026-12-11T01:00:00+08:00') is False, \
            '跨时区回拨必须拒绝（01:00+08:00 = 前一日17:00Z < 当日00:00Z）'
        # tsSkewSec 反映真实偏移：prev 01:00+08 = 17:00Z，cur 18:00Z → 前进 3600 秒
        skew = st.ts_skew_seconds([{'ts': '2026-12-11T01:00:00+08:00'}],
                                  '2026-12-10T18:00:00Z')
        assert skew == 3600.0, 'tsSkewSec 跨时区应为 3600 秒，实际 %r' % skew
        # 解析失败返回 None（不误伤旧日志）
        assert st.ts_skew_seconds([{'ts': 'not-a-time'}], '2026-12-11T00:00:00Z') is None, \
            '异常 ts 应返回 None'
        PASS += 7

        # triggered_by 根因回溯：可选字段、指向链上已有 id、纳入 entryHash、不新增状态。
        # 当前链末状态是 verify，合法后继是 inspect（verify 失败回溯的典型落点）。
        data_before = json.load(open(log, encoding='utf-8'))
        apply_id = [e for e in data_before['entries'] if e['state'] == 'apply'][-1]['id']
        bad_ref = 'e999'
        expect_fail('triggered-by-unknown', 'append', '--log', log, '--schema', SCHEMA,
                    '--state', 'inspect', '--from', 'verify', '--actor', 'agent:test',
                    '--target-kind', 'project', '--target-ref', 'demo.eprj3',
                    '--triggered-by', bad_ref)
        expect_ok('triggered-by-valid', 'append', '--log', log, '--schema', SCHEMA,
                  '--state', 'inspect', '--from', 'verify', '--actor', 'agent:test',
                  '--target-kind', 'project', '--target-ref', 'demo.eprj3',
                  '--triggered-by', apply_id)
        data_after = json.load(open(log, encoding='utf-8'))
        last = data_after['entries'][-1]
        assert last.get('triggeredBy') == apply_id, 'triggeredBy 应落盘为上游 apply id'
        assert last['state'] == 'inspect', '回溯不得新增状态（verify→inspect 保持）'
        # 篡改 triggeredBy 必须破坏 entryHash → check 失败
        tampered = os.path.join(tmp, 'tampered-triggered.json')
        d3 = json.load(open(log, encoding='utf-8'))
        d3['entries'][-1]['triggeredBy'] = 'e001'
        json.dump(d3, open(tampered, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
        expect_fail('tamper-triggeredBy', 'check', '--log', tampered, '--schema', SCHEMA)
        # 历史日志无该字段仍合法（不带 --triggered-by 的追加已在上面通过）
        expect_ok('check-no-triggered-by-ok', 'check', '--log', log, '--schema', SCHEMA)

        # ---- 批准环境变更提示（environment_status，纯函数 + check/env 输出）----
        sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))
        import state as st
        # 两条 apply：hostname 相同、tty 不同 → 一条 envChange，仅 tty 变化
        entries = [
            {'state': 'apply', 'seq': 2, 'entryHash': 'h2',
             'environment': {'hostname': 'BOX-A', 'tty': True}},
            {'state': 'inspect', 'seq': 3},
            {'state': 'apply', 'seq': 6, 'entryHash': 'h6',
             'environment': {'hostname': 'BOX-A', 'tty': False}},
        ]
        es = st.environment_status({'entries': entries})
        assert es['approvalCount'] == 2, '应只统计 2 条 apply'
        assert es['envChangeCount'] == 1, '相邻 apply 环境不同应报 1 条变更'
        assert 'tty' in es['envChanges'][0]['changed'], '变化字段应为 tty'
        assert 'hostname' not in es['envChanges'][0]['changed'], 'hostname 未变不应列入'
        assert es['envChanges'][0]['fromSeq'] == 2 and es['envChanges'][0]['toSeq'] == 6
        PASS += 5
        # hostname 变化也能抓到
        entries[2]['environment'] = {'hostname': 'BOX-B', 'tty': False}
        es2 = st.environment_status({'entries': entries})
        assert set(es2['envChanges'][0]['changed']) == {'hostname', 'tty'}, \
            'hostname 与 tty 都变应两个字段都列出'
        PASS += 1
        # 历史日志无 environment → 不误报
        es3 = st.environment_status({'entries': [
            {'state': 'apply', 'seq': 2}, {'state': 'apply', 'seq': 6}]})
        assert es3['approvalCount'] == 0 and es3['envChangeCount'] == 0, \
            '无 environment 字段的 apply 应跳过、不误报环境变更'
        PASS += 1
        # 环境相同 → 零变更
        entries[2]['environment'] = {'hostname': 'BOX-A', 'tty': True}
        assert st.environment_status({'entries': entries})['envChangeCount'] == 0
        PASS += 1
        # check 输出含新字段；env 子命令可单看
        chk = json.loads(expect_ok('check-with-env', 'check', '--log', log,
                                   '--schema', SCHEMA).stdout)
        assert 'envChangeCount' in chk and 'envChanges' in chk, \
            'check 输出应包含 envChangeCount/envChanges'
        env_out = json.loads(expect_ok('env-subcommand', 'env', '--log', log).stdout)
        assert 'approvalCount' in env_out and 'envChangeCount' in env_out, \
            'env 子命令应输出 approvalCount/envChangeCount'
        PASS += 2
        # 英文 Windows + 管道重定向默认 cp1252：ensure_ascii=False 的中文 JSON 会
        # 抛 UnicodeEncodeError（GitHub Actions Windows 实测）。入口必须强制 UTF-8。
        cp1252_env = os.environ.copy()
        cp1252_env['PYTHONIOENCODING'] = 'cp1252'
        r_cp = subprocess.run([PY, STATE, 'env', '--log', log], capture_output=True,
                              text=True, encoding='utf-8', errors='replace', env=cp1252_env)
        assert r_cp.returncode == 0, 'cp1252 管道下 state.py env 必须成功：%s' % r_cp.stderr
        assert json.loads(r_cp.stdout)['approvalCount'] == env_out['approvalCount'], \
            'cp1252 管道下应输出与正常环境一致的合法 UTF-8 JSON'
        PASS += 1

        print('STATE CHECKS PASSED (%d cases)' % PASS)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
