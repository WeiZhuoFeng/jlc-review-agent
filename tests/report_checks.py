"""回归断言：把两轮独立评审在 report.py 发现的诚信/健壮性问题固化下来。

用法（仓库根目录）：
    python tests/report_checks.py

这些用例防止后续改动把已修复的问题带回来：
  - badge(bool) 上色（passed:true 不能显示灰标）
  - 转录数字 vs 运行时数字的措辞分支（诚信红线）
  - 扁平 / 嵌套两种 diskChanged 的 size 与 NO_CONNECT 对齐
  - 无扩展名截图降级、复制失败降级
  - collect_pending 覆盖三类不确定来源
纯标准库，不碰工程、不调客户端。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import report as r  # noqa: E402
import verify as v  # noqa: E402

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def test_badge_bool():
    """第一轮评审 #1：bool 曾被当字符串 'true' 不在白名单，显示灰标。"""
    check('badge ok' in r.badge(True), 'badge(True) 必须绿标(ok)')
    check('badge bad' in r.badge(False), 'badge(False) 必须红标(bad)')
    check('badge warn' in r.badge('indeterminate'), 'indeterminate 必须黄标(warn)')


def test_reliability_wording():
    """第二轮评审 #1：转录数字不得声称已按磁盘复核（诚信红线）。"""
    runtime = {'sourceType': 'apply-runtime', 'ops': [
        {'op': 'sch.setNoConnect', 'diskChanged': {
            'shaBefore': 'a', 'shaAfter': 'b',
            'sizeBefore': 1, 'sizeAfter': 2}}]}
    no_disk = {'sourceType': 'apply-runtime', 'ops': [
        {'op': 'deliverable.rename'}]}
    transcribed = {'sourceType': 'transcribed-from-devlog',
                   'source': 'DEVLOG.md', 'ops': []}
    h_run = r.render_apply_summary(runtime)
    h_no = r.render_apply_summary(no_disk)
    h_trans = r.render_apply_summary(transcribed)
    check('已按磁盘' in h_run, 'apply-runtime 有 diskChanged 应声明已按磁盘复核')
    check('未带磁盘证据' in h_no, '无 diskChanged 的 op 不得蹭“已按磁盘复核”')
    check('本次运行未复核' in h_trans, 'transcribed 必须声明本次运行未复核')
    check('已按磁盘' not in h_trans, 'transcribed 绝不能出现已按磁盘复核的假断言')


def test_flat_disk_changed_fields():
    """第二轮评审 #2：运行时扁平结构要显示完整 size 对与 NO_CONNECT。"""
    summary = {'sourceType': 'apply-runtime', 'ops': [{
        'op': 'sch.setNoConnect', 'elapsedSec': 11.9,
        'diskChanged': {
            'shaBefore': 'c16e19ea69f3', 'shaAfter': 'd81096eb6ea7',
            'sizeBefore': 352931, 'sizeAfter': 354339, 'sizeDelta': 2408,
            'noConnectBefore': 0, 'noConnectAfter': 1,
        },
    }]}
    h = r.render_apply_summary(summary)
    check('352931 → 354339' in h, '扁平结构必须显示 size 前后绝对值')
    check('NO_CONNECT 0→1' in h, '扁平结构必须显示 NO_CONNECT 前后值')


def test_nested_disk_changed_fields():
    """早期 DEVLOG 转录的嵌套 schematic/pcb 结构仍要正确渲染。"""
    summary = {'sourceType': 'transcribed-from-devlog', 'ops': [
        {'op': 'sch.setNoConnect', 'schematic': {
            'shaBefore': 'x', 'shaAfter': 'y',
            'sizeBefore': 352931, 'sizeAfter': 354339,
            'noConnectBefore': 0, 'noConnectAfter': 1,
        }},
        {'op': 'pcb.importChanges', 'pcb': {
            'shaBefore': 'p', 'shaAfter': 'q',
            'sizeBefore': 243892, 'sizeAfter': 253483,
        }},
    ]}
    h = r.render_apply_summary(summary)
    check('352931 → 354339' in h, '嵌套 schematic 必须显示 size 对')
    check('243892 → 253483' in h, '嵌套 pcb 必须显示 size 对')
    check('NO_CONNECT 0→1' in h, '嵌套 schematic 必须显示 NO_CONNECT')


def test_compare_no_extension():
    """第二轮评审：无扩展名截图应降级为文字，不产出坏 <img>。

    用一个真实存在的无扩展名临时文件，真正覆盖 render_compare 的
    “无扩展名”分支（不是用不存在路径冒充）。
    """
    import tempfile
    tmpdir = tempfile.mkdtemp(prefix='report-check-')
    noext = os.path.join(tmpdir, 'screenshot')
    with open(noext, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')  # 内容像 PNG，但没有扩展名
    try:
        h = r.render_compare(noext, None)
        check('无图片扩展名' in h, '无扩展名截图必须命中“跳过展示”分支')
        check('<img' not in h, '无扩展名截图不得产出 img 标签')
    finally:
        os.remove(noext)
        os.rmdir(tmpdir)

    # 不存在路径的降级分支单独覆盖
    h2 = r.render_compare('/definitely/not/exist/before.png', None)
    check('<img' not in h2, '不存在的截图不得产出 img 标签')
    check('muted' in h2, '不存在的截图应降级为 muted 文字')


def test_collect_pending_sources():
    """第一轮评审 #5：三类不确定来源都要进待确认区块。"""
    inspect = {
        'clientDrc': {'status': 'collected', 'passed': False},
        'localDrc': {'status': 'collected', 'decision': 'advisory'},
    }
    diff = {'changes': [{'op': 'sch.fixNetLabel', 'target': {'kind': 'net', 'ref': 'VCC'}}]}
    verify = {'clientDrc': {'status': 'indeterminate', 'categoriesError': 'verbose timeout'}}
    items = [x['item'] for x in r.collect_pending(inspect, diff, verify, None)]
    check(any('检查阶段' in i for i in items), '检查阶段 indeterminate 必须进待确认')
    check(any('本地 DRC' in i for i in items), '本地 DRC advisory 必须进待确认')
    check(any('复验阶段' in i for i in items), '复验 indeterminate 必须进待确认')
    check(any('DRC 类别明细' in i for i in items), 'categoriesError 必须进待确认')
    check(any('sch.fixNetLabel' in i for i in items), '未实现 op 必须进待确认')


def test_html_has_all_sections():
    """报告必须包含八个区块，缺一即为退化。"""
    h = r.build_html(
        {'clientDrc': {}, 'localDrc': {}, 'deliverables': {'findings': []}},
        {'changes': []}, {}, {}, [], [],
        apply_summary={'sourceType': 'apply-runtime', 'ops': []},
    )
    for section in ('一、总览', '二、发现的问题', '三、改版方案', '四、改后复验',
                    '五、待人工确认', '六、实测落盘数字', '七、审批链时间线'):
        check(section in h, '报告缺少区块：%s' % section)


def test_edge_cases():
    """第三轮评审：旧简写还原、NC 单侧、nested 非 dict 三处边界。"""
    # 旧简写 size + sizeDelta 应还原出 sizeBefore
    s = {'sourceType': 'transcribed-from-devlog', 'source': 'x', 'ops': [
        {'op': 'pcb.importChanges',
         'diskChanged': {'size': 253483, 'sizeDelta': 9591}}]}
    check('243892 → 253483' in r.render_apply_summary(s),
          '旧简写 size+sizeDelta 应还原 243892 → 253483')
    # NC 只有单侧时不得渲染 0→None
    s2 = {'sourceType': 'apply-runtime', 'ops': [
        {'op': 'x', 'diskChanged': {'noConnectBefore': 0, 'noConnectAfter': None}}]}
    check('0→None' not in r.render_apply_summary(s2), 'NC 单侧不得渲染箭头')
    # nested 是非 dict 时不得抛 AttributeError
    s3 = {'sourceType': 'apply-runtime', 'ops': [
        {'op': 'x', 'schematic': 'bad'}]}
    try:
        r.render_apply_summary(s3)
        ok = True
    except Exception:
        ok = False
    check(ok, 'nested 非 dict 不得崩溃')


def test_sample_report_no_uppercase_bool():
    """仓库样例 report.html 不得残留大写 passed:True/False（评审发现曾漂移）。"""
    sample = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          'evidence', 'case3', 'report.html')
    # 样例已入库（git ls-files 可查），缺失说明 checkout 不完整或样例被误删，
    # 必须是硬失败而非 SKIP——否则样例被移走时这条断言会静默假绿（第三轮 P2-6）。
    check(os.path.isfile(sample), '入库样例 report.html 缺失， CI checkout 不完整: %s' % sample)
    html = open(sample, encoding='utf-8').read()
    check('passed:True' not in html, '样例报告残留 passed:True')
    check('passed:False' not in html, '样例报告残留 passed:False')


def test_verify_decide_has_status_action():
    """第四轮评审 #6：verify.json 必须自带 status/action（旧回归被旧样例掩盖）。"""
    ok = v.decide({'status': 'determinate', 'passed': True}, 'cli')
    check(ok['status'] == 'pass' and ok['action'] == 'verify', 'pass 判定缺失')
    check(ok['code'] == 0 and ok['states'][0][0] == 'verify', 'pass 状态序列错误')
    fail = v.decide({'status': 'determinate', 'passed': False}, 'cli')
    check(fail['status'] == 'fail' and fail['action'] == 'inspect', 'fail 判定缺失')
    check([s[0] for s in fail['states']] == ['verify', 'inspect'],
          'fail 必须先 verify 再 inspect，不得跳过')
    und = v.decide({'status': 'indeterminate', 'reason': 'no client'}, 'cli')
    check(und['status'] == 'indeterminate' and und['action'] == 'aborted', '不可判定判定缺失')


def test_diff_hash_order_sensitive():
    """第四轮评审 #2：调变更顺序必须改变 diffHash（apply 按顺序执行）。"""
    import state as s
    a = [{'op': 'A', 'target': {'kind': 'pin', 'ref': 'U1.6'}},
         {'op': 'B', 'target': {'kind': 'project', 'ref': 'x'}}]
    check(s.diff_hash(a) != s.diff_hash(list(reversed(a))),
          'diffHash 必须对顺序敏感')
    # legacy 仍按排序算，供历史日志复核
    legacy = [{'op': 'B', 'target': {'kind': 'project', 'ref': 'x'}},
              {'op': 'A', 'target': {'kind': 'pin', 'ref': 'U1.6'}}]
    check(s.diff_hash_legacy(a) == s.diff_hash_legacy(legacy),
          'legacy diffHash 必须保持顺序无关')


def test_report_section_numbers_unique():
    """第四轮评审：时间线与对照图不能都编号"七"。"""
    h = r.render_compare('a.png', 'b.png')
    check('八、改版前后对照图' in h, '对照图应为第八节')
    full = r.build_html({}, {}, {}, {}, [], [], before='a.png', after='b.png')
    check(full.count('七、') == 1, '报告中"七、"编号重复')


def test_verify_evidence_ref():
    """verify 落盘证据必须能被 state.py 的 --evidence 解析（含跨盘符路径）。"""
    import hashlib
    import tempfile
    import verify as v
    fd, path = tempfile.mkstemp(prefix='verify-evidence-', suffix='.json')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write('{"stage":"verify","passed":true}')
        ref = v.evidence_arg(path)
        import state as s
        parsed = s.parse_evidence(ref)
        check(parsed['kind'] == 'artifact', '证据种类必须是 artifact')
        expected = hashlib.sha256(open(path, 'rb').read()).hexdigest()
        check(parsed['sha256'] == expected, '证据 sha256 必须与落盘文件一致')
        check('\\' not in parsed['path'], '证据路径必须统一正斜杠')
        # 跨盘符路径（C:/...）也必须能解析，这是本轮修复的核心边界
        drive_ref = 'artifact:C:/tmp/verify.json:' + expected
        parsed_drive = s.parse_evidence(drive_ref)
        check(parsed_drive['path'] == 'C:/tmp/verify.json',
              'Windows 盘符路径不得被冒号切碎')
    finally:
        if os.path.exists(path):
            os.remove(path)


def test_reason_non_string_rationale():
    """第三轮评审 P1：rationale 非字符串不得让 HTML 报告崩溃。

    diff.json 是明文，build_changes 不校验 rationale 类型；此前
    authoritative + "；理由：" + why 遇到数字/数组/dict 会抛 TypeError。
    """
    for val in (123, ['x'], {'why': 'x'}, True):
        ch = {'op': 'sch.fixNetLabel', 'rationale': val,
              'target': {'kind': 'net', 'ref': 'VCC'}}
        try:
            html = r.render_changes([ch])
        except Exception as exc:
            raise AssertionError('rationale=%r 不得崩溃: %s' % (val, exc))
        check(r.esc(str(val)) in html, 'rationale=%r 应原样展示' % (val,))
        check('理由：' in html, 'rationale=%r 应带理由前缀' % (val,))
    # falsy rationale 回退到 note；两者都空时不出现理由前缀
    h = r.render_changes([{'op': 'x', 'rationale': 0, 'note': '回退理由'}])
    check('理由：回退理由' in h, 'rationale=0 应回退到 note')
    h2 = r.render_changes([{'op': 'x', 'rationale': None}])
    check('理由：' not in h2, 'rationale 为空时不得出现理由前缀')


def test_addDecap_pending_not_placeholder():
    """advisory 的 addDecap 不能被误写成“占位、走到会 aborted”。"""
    diff = {'changes': [
        {'op': 'sch.addDecap', 'target': {'kind': 'part', 'ref': 'U1'},
         'manualSteps': ['放置电容'], 'whyNotAuto': 'Unique ID 关联'},
    ]}
    pend = r.collect_pending({}, diff, None, None)
    item = [p for p in pend if 'sch.addDecap' in p['item']]
    check(bool(item), 'addDecap 应进待确认')
    check('未实现的改版操作' not in item[0]['item'], 'addDecap 不是占位 op')
    check('Unique ID' in item[0]['why'], '待确认应说明 Unique ID 关联风险')
    # 非列表 manualSteps 不能让报告渲染崩溃（明文 diff 无类型校验）
    h = r.render_changes([{'op': 'sch.addDecap', 'manualSteps': 'bad',
                           'target': {'kind': 'part', 'ref': 'U1'}}])
    check('手动清单' not in h, '非列表 manualSteps 不渲染清单')


def test_silk_render():
    """DFM-SLK：报告须展示丝印违规，indeterminate 须进待确认。"""
    inspect = {'dfmSilk': {
        'status': 'fail', 'threshold': 4, 'violationCount': 1,
        'violations': [{'footprint': 'LED0603', 'silkId': 'e1', 'silkLayer': 3,
                        'silkWidth': 6, 'padId': 'e3', 'padNum': '2',
                        'distance': 0, 'required': 7}],
    }}
    out = r.render_silk(inspect)
    check('<table>' in out, '丝印违规须渲染成表格')
    check('LED0603' in out, '须显示违规封装名')
    check('不通过' in out, 'status=fail 须显示不通过')
    # 无 dfmSilk 时不渲染（兼容旧 inspect.json）
    check(r.render_silk({}) == '', '旧报告无 dfmSilk 时不得渲染空节')
    pend = r.collect_pending({'dfmSilk': {'status': 'indeterminate', 'note': '全圆弧'}},
                             None, None, None)
    check(any('丝印' in p['item'] for p in pend), '丝印 indeterminate 须进待确认')


def _card_diff():
    return {'changes': [
        {'op': 'sch.setNoConnect', 'target': {'kind': 'pin', 'ref': 'U1.6'},
         'params': {}, 'rationale': 'STDBY 有意 NC'},
        {'op': 'pcb.importChanges', 'target': {'kind': 'project', 'ref': 'case3'},
         'rationale': '同步网表'},
    ]}


def _card_summary(source='apply-runtime'):
    return {'sourceType': source, 'ops': [
        {'op': 'sch.setNoConnect', 'target': 'U1.6', 'diskChanged': {
            'shaBefore': 'c16e19ea69f3', 'shaAfter': 'd81096eb6ea7',
            'sizeBefore': 352931, 'sizeAfter': 354339,
            'noConnectBefore': 0, 'noConnectAfter': 1}},
        {'op': 'pcb.importChanges', 'target': 'case3', 'diskChanged': {
            'shaBefore': 'd096c5e79bb4', 'shaAfter': 'bd14d3b537af',
            'sizeBefore': 243892, 'sizeAfter': 253483, 'sizeDelta': 9591}},
    ]}


def test_change_evidence_cards_aligns_plan_and_actual():
    """P1 方案 A：diff(期望) 与 apply-summary(实测) 按 op 对齐成卡片。"""
    h = r.render_change_evidence_cards(
        _card_diff(), _card_summary(), {'clientDrc': {'passed': True}})
    check('改版前后证据对照卡片' in h, '须有对照卡片标题')
    check('非截图' in h and '不是前后截图' in h, '必须声明不是截图/视觉 diff')
    check('U1.6' in h and 'STDBY' in h, '须展示目标与期望理由')
    check('noConnectBefore=0' in h and 'noConnectAfter=1' in h, '须展示实测业务值 NO_CONNECT')
    check('c16e19ea69f3' in h and 'd81096eb6ea7' in h, '须展示落盘前后 sha')
    check('352931 → 354339' in h and '243892 → 253483' in h, '须展示完整 size 对')
    check('passed:true' in h, '须带改后复验状态')


def test_change_evidence_cards_honesty():
    """诚信红线：transcribed 不声称已复核；无 summary 不编造；只有实测标缺期望。"""
    transcribed = dict(_card_summary('transcribed-from-devlog'), source='DEVLOG.md')
    h = r.render_change_evidence_cards(_card_diff(), transcribed)
    check('本轮未复核磁盘' in h, 'transcribed 必须声明本轮未复核')
    check('transcribed-from-devlog' in h, '须显示转录来源')
    check('apply-runtime</strong>' not in h, 'transcribed 不得蹭 apply-runtime 措辞')
    # 无 summary：只显示期望，实测侧为空，绝不出现编造 sha
    h2 = r.render_change_evidence_cards(_card_diff(), None)
    check('实测侧为空' in h2, '无 summary 须声明实测侧为空')
    check('c16e19ea69f3' not in h2, '无 summary 不得编造实测 sha')
    # 只有实测：期望侧如实标缺方案
    h3 = r.render_change_evidence_cards({}, _card_summary())
    check('缺 diff 方案' in h3, '只有实测须标缺期望对照')
    # 两边都空：不渲染空节
    check(r.render_change_evidence_cards({}, {}) == '', '无数据不渲染空卡片')


def test_change_evidence_cards_same_op_no_mismatch():
    """同名 op 多次出现须按游标对齐，不得把 A 的实测配到 B 的期望。"""
    diff = {'changes': [
        {'op': 'sch.setNoConnect', 'target': {'kind': 'pin', 'ref': 'U1.6'}, 'rationale': '第一处'},
        {'op': 'sch.setNoConnect', 'target': {'kind': 'pin', 'ref': 'U2.3'}, 'rationale': '第二处'},
    ]}
    summary = {'sourceType': 'apply-runtime', 'ops': [
        {'op': 'sch.setNoConnect', 'diskChanged': {'shaAfter': 'aaaa11112222', 'sizeAfter': 100}},
        {'op': 'sch.setNoConnect', 'diskChanged': {'shaAfter': 'bbbb33334444', 'sizeAfter': 200}},
    ]}
    h = r.render_change_evidence_cards(diff, summary)
    rows = [part for part in h.split('<tr>') if '<td>' in part]
    row1 = next(x for x in rows if 'U1.6' in x)
    row2 = next(x for x in rows if 'U2.3' in x)
    check('aaaa11112222' in row1, '第一处期望须配第一份实测')
    check('bbbb33334444' in row2, '第二处期望须配第二份实测')


def test_change_evidence_cards_malformed():
    """明文 diff/summary 无类型校验：畸形字段不得让报告崩溃。"""
    diff = {'changes': [
        {'op': 'x', 'params': 'BAD', 'rationale': 123, 'target': 'str'},
        {'op': 'y', 'params': {'a': [1, 2], 'b': True}},
        'not-a-dict',
    ]}
    summary = {'sourceType': 'apply-runtime', 'ops': [
        {'op': 'x', 'diskChanged': 'BAD'},
        {'op': 'y', 'diskChanged': {'size': 253483, 'sizeDelta': 9591, 'path': 42}},
    ]}
    try:
        h = r.render_change_evidence_cards(diff, summary, {'passed': 'weird'})
        ok = True
    except Exception as exc:
        ok = False
        h = ''
    check(ok, '畸形字段不得崩溃')
    check('123' in h, '数字 rationale 应按文本展示')
    check('243892 → 253483' in h, '旧简写 size+sizeDelta 须还原 size 对')


def test_change_evidence_cards_in_full_html():
    """对照卡片须进入第六节，且不影响既有七/八节编号。"""
    h = r.build_html(
        {'clientDrc': {}, 'localDrc': {}, 'deliverables': {'findings': []}},
        _card_diff(), {}, {}, [], [], apply_summary=_card_summary())
    check('改版前后证据对照卡片' in h, '完整报告须含对照卡片')
    check('六、实测落盘数字' in h, '原第六节标题不得变化')
    check(h.count('七、') == 1, '新增卡片不得引入"七、"重复编号')


def test_timeline_triggered_by():
    """根因回溯字段须在时间线展示，不带该字段的历史条目不受影响。"""
    log = {'entries': [
        {'seq': 1, 'id': 'e001', 'state': 'apply', 'fromState': 'await_confirm',
         'actor': 'human:x', 'ts': '2026-12-14T20:00:00+08:00'},
        {'seq': 2, 'id': 'e002', 'state': 'verify', 'fromState': 'apply',
         'actor': 'agent:review', 'ts': '2026-12-14T20:01:00+08:00',
         'triggeredBy': 'e001'},
    ]}
    h = r.render_timeline(log)
    check('根因回溯' in h and 'e001' in h, '时间线须展示 triggeredBy 指向的上游 id')


def test_timeline_environment_change():
    """批准环境须在时间线展示，相邻 hostname/tty 变更标注提示、非认证措辞。"""
    log = {'entries': [
        {'seq': 1, 'id': 'e001', 'state': 'apply', 'fromState': 'await_confirm',
         'actor': 'human:x', 'ts': '2026-12-14T20:00:00+08:00',
         'environment': {'hostname': 'BOX-A', 'tty': True, 'pid': 1, 'python': '3.11'}},
        {'seq': 2, 'id': 'e002', 'state': 'verify', 'fromState': 'apply',
         'actor': 'agent:review', 'ts': '2026-12-14T20:01:00+08:00'},
        {'seq': 3, 'id': 'e003', 'state': 'apply', 'fromState': 'inspect',
         'actor': 'human:x', 'ts': '2026-12-14T20:02:00+08:00',
         'environment': {'hostname': 'BOX-B', 'tty': True, 'pid': 2, 'python': '3.11'}},
    ]}
    h = r.render_timeline(log)
    check('批准环境' in h and 'BOX-A' in h and 'BOX-B' in h, '时间线须展示两次批准的 hostname')
    check('环境变更' in h, '相邻批准环境不同须标注环境变更')
    # 单条批准不应误报环境变更
    one = {'entries': [log['entries'][0]]}
    check('环境变更' not in r.render_timeline(one), '只有一条批准时不得报告环境变更')


def test_severity_groups():
    """严重级别分组：按权威 op 推导，不采信 diff 明文 severity；附可复制手动步骤。"""
    changes = [
        {'op': 'sch.setNoConnect', 'severity': 'critical',
         'target': {'kind': 'pin', 'ref': 'U1.6'}},
        {'op': 'pcb.keepout', 'target': {'kind': 'document', 'ref': 'pcb/board.json'}},
        {'op': 'sch.addDecap', 'target': {'kind': 'part', 'ref': 'U1'},
         'manualSteps': ['在 U1.8 旁放置 100nF', '接到 GND']},
    ]
    html = r.render_severity_groups(changes)
    check('按严重级别分组' in html, '输出含严重级别分组标题')
    check('不采信 diff 明文中的 severity 字段' in html, '明确不采信明文级别')
    check('严重 critical' not in html, '伪造 severity=critical 不得抬高级别')
    check('警告 warning' in html and '提示 info' in html, 'warning/info 分组齐备')
    check('一键复制手动步骤' in html and '在 U1.8 旁放置 100nF' in html,
          'manualSteps 提供可复制文本')
    check('跳转到 EDA 对象' not in html, '不虚构深链接能力')
    check(r.render_severity_groups([]) == '', '空方案不输出级别分组')
    full = r.build_html({'clientDrc': {}, 'localDrc': {}, 'deliverables': {'findings': []}},
                        {'changes': changes}, {}, {}, [], [])
    check('按严重级别分组' in full, '级别分组进入完整 HTML 报告')


def main():
    test_badge_bool()
    test_reliability_wording()
    test_flat_disk_changed_fields()
    test_nested_disk_changed_fields()
    test_compare_no_extension()
    test_collect_pending_sources()
    test_html_has_all_sections()
    test_edge_cases()
    test_sample_report_no_uppercase_bool()
    test_verify_decide_has_status_action()
    test_diff_hash_order_sensitive()
    test_report_section_numbers_unique()
    test_verify_evidence_ref()
    test_reason_non_string_rationale()
    test_addDecap_pending_not_placeholder()
    test_silk_render()
    test_change_evidence_cards_aligns_plan_and_actual()
    test_change_evidence_cards_honesty()
    test_change_evidence_cards_same_op_no_mismatch()
    test_change_evidence_cards_malformed()
    test_change_evidence_cards_in_full_html()
    test_timeline_triggered_by()
    test_timeline_environment_change()
    test_severity_groups()
    print('REPORT CHECKS PASSED (%d checks)' % CHECKS)


if __name__ == '__main__':
    main()
