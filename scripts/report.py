#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
report.py — 把审查证据渲染成单页 HTML 报告

输入（全部可选，缺哪项就在报告里标"未提供"）：
  --inspect     inspect.json
  --diff        diff.json
  --verify      verify.json
  --log         decision-log.json
  --rules-dir   rules/ 目录（用于生成"待人工确认"区块的补数据指引）

输出：
  --out         report.html

设计约束：
  1. 只读证据，不改工程、不调客户端——报告本身不产生任何审查结论。
  2. 纯 Python 标准库；HTML 内联 CSS，不依赖 CDN，离线可打开。
  3. 所有动态文本做 HTML 转义，避免证据里的路径/字符破坏页面。
  4. indeterminate 单独成区块，明确"缺什么数据、怎么补"，不与失败混为一谈。
     这正是本项目"诚实优先"的产品化表达。
"""

from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import sys
from datetime import datetime

CSS = """
<style>
:root { color-scheme: light; }
body { margin: 32px auto; max-width: 900px; padding: 0 20px;
  font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
  color: #1f2328; line-height: 1.65; font-size: 14px; }
h1 { font-size: 22px; font-weight: 600; margin: 0 0 4px; }
h2 { font-size: 16px; font-weight: 600; margin: 28px 0 10px;
  border-bottom: 1px solid #d8dee4; padding-bottom: 6px; }
h3 { font-size: 14px; font-weight: 600; margin: 16px 0 6px; }
h4 { font-size: 13px; font-weight: 600; margin: 12px 0 4px; }
.meta, .small { color: #57606a; font-size: 12px; }
pre.copyable { background: #f6f8fa; border: 1px solid #d8dee4; border-radius: 4px;
  padding: 8px 10px; font-size: 12px; white-space: pre-wrap; user-select: all; }
.badge { display: inline-block; padding: 1px 9px; border-radius: 10px;
  font-size: 12px; font-weight: 600; margin-right: 8px; }
.badge.ok { background: #dafbe1; color: #1a7f37; }
.badge.bad { background: #ffebe9; color: #cf222e; }
.badge.warn { background: #fff8c5; color: #9a6700; }
.badge.muted { background: #eef1f4; color: #57606a; }
table { border-collapse: collapse; width: 100%; margin: 8px 0; }
th, td { border: 1px solid #d8dee4; padding: 7px 10px; text-align: left;
  vertical-align: top; font-size: 13px; }
th { background: #f6f8fa; font-weight: 600; }
code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px;
  background: #f6f8fa; padding: 1px 5px; border-radius: 4px; }
.timeline { border-left: 2px solid #d8dee4; margin: 10px 0 0 8px; padding-left: 18px; }
.event { position: relative; margin-bottom: 16px; }
.event:before { content: ""; position: absolute; left: -25px; top: 5px;
  width: 10px; height: 10px; border-radius: 50%; background: #0969da;
  border: 2px solid #fff; box-shadow: 0 0 0 1px #0969da; }
.event .line { font-size: 13px; }
.event .small { color: #57606a; font-size: 12px; }
.note { background: #f6f8fa; border-left: 3px solid #0969da;
  padding: 10px 14px; margin: 10px 0; }
.warnbox { background: #fff8c5; border-left: 3px solid #9a6700;
  padding: 10px 14px; margin: 10px 0; }
.muted { color: #57606a; }
ul { margin: 6px 0; padding-left: 22px; }
footer { margin-top: 32px; padding-top: 12px; border-top: 1px solid #d8dee4;
  color: #57606a; font-size: 12px; }
</style>
"""


def esc(value) -> str:
    """HTML 转义；None 渲染为空串。"""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def load_json(path: str | None):
    if not path:
        return None
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def badge(status, label=None) -> str:
    # 布尔值必须先归一化：str(True).lower() == "true" 不在任何白名单，
    # 会把 passed:true 渲染成灰标（独立评审发现的诚信问题）。
    if isinstance(status, bool):
        status = "passed" if status else "failed"
    text = label if label is not None else (status if status is not None else "未提供")
    key = str(status).lower() if status is not None else ""
    cls = "ok" if key in ("pass", "passed", "true", "determinate", "collected", "checked") else \
          "bad" if key in ("fail", "failed", "false", "aborted", "rejected", "blocked") else \
          "warn" if key in ("indeterminate", "not-collected", "semi-deterministic") else \
          "muted"
    return '<span class="badge %s">%s</span>' % (cls, esc(text))


def short_hash(value, n=12) -> str:
    if not value:
        return ""
    text = str(value)
    return text if len(text) <= n else text[:n] + "…"


def render_findings(findings) -> str:
    if not findings:
        return '<p class="muted">检查器未给出交付物类发现。</p>'
    rows = []
    for item in findings:
        if isinstance(item, dict):
            # bool 值统一转小写，避免渲染出 <td>True</td> 这种大小写不一致的显示。
            def norm(v):
                if isinstance(v, bool):
                    return "true" if v else "false"
                return v
            cells = "".join("<td>%s</td>" % esc(norm(v)) for v in item.values())
            head = "".join("<th>%s</th>" % esc(k) for k in item.keys())
            rows.append("<table><tr>%s</tr><tr>%s</tr></table>" % (head, cells))
        else:
            rows.append("<p>%s</p>" % esc(item))
    return "\n".join(rows)


def render_silk(inspect) -> str:
    """DFM-SLK 丝印压焊盘：deterministic-script 判定展示。"""
    silk = (inspect or {}).get("dfmSilk") or {}
    if not silk or silk.get("status") in (None, "skipped"):
        return ""
    status = silk.get("status")
    label = {"pass": "通过", "fail": "不通过", "indeterminate": "不可判定"}.get(status, status)
    th = silk.get("threshold")
    out = ['<p class="meta">丝印压焊盘（DFM-SLK，deterministic-script）：状态 %s，阈值 %s mil，命中 %s 处。</p>'
           % (esc(label), esc(th), esc(silk.get("violationCount")))]
    viols = silk.get("violations") or []
    if viols:
        out.append("<table><tr><th>封装</th><th>丝印</th><th>焊盘</th><th>距离/要求(mil)</th></tr>")
        for v in viols:
            out.append("<tr><td>%s</td><td>%s(L%s,w=%s)</td><td>%s(#%s)</td><td>%s / %s</td></tr>" % (
                esc(v.get("footprint")), esc(v.get("silkId")), esc(v.get("silkLayer")),
                esc(v.get("silkWidth")), esc(v.get("padId")), esc(v.get("padNum")),
                esc(v.get("distance")), esc(v.get("required"))))
        out.append("</table>")
    notes = silk.get("notes") or []
    for n in notes:
        out.append('<p class="muted">%s</p>' % esc(n))
    return "\n".join(out)


def render_evidence_cards(diff) -> str:
    """接口级规则的只读证据卡片：只展示，不参与写入也不影响 diffHash。"""
    cards = (diff or {}).get("evidenceCards") or []
    if not cards:
        return ""
    out = ['<p class="meta">接口级规则证据卡片（只读：来自网表拓扑/参数检查，'
           '不进 <code>changes</code>、不参与写入与 diffHash）：</p>']
    out.append("<table><tr><th>规则</th><th>网络</th><th>器件 / 引脚</th>"
               "<th>期望</th><th>实际</th></tr>")
    for c in cards:
        des = c.get("designators") or []
        pins = c.get("pins") or []
        out.append("<tr><td><code>%s</code></td><td>%s</td><td>%s / %s</td>"
                   "<td>%s</td><td>%s</td></tr>" % (
                       esc(c.get("ruleId")), esc(c.get("net")),
                       esc(', '.join(map(str, des))), esc(', '.join(map(str, pins))),
                       esc(c.get("expected")), esc(c.get("actual"))))
    out.append("</table>")
    return "\n".join(out)


def render_dfm_geometry(inspect) -> str:
    """DFM 几何测量：advisory 线索，不冒充 DRC 的通过/失败判定。"""
    dfm = (inspect or {}).get("dfmGeometry") or {}
    if not dfm or dfm.get("status") in (None, "skipped"):
        return ""
    label = {"advisory": "线索", "indeterminate": "不可判定",
             "measured": "已测量"}.get(dfm.get("status"), dfm.get("status"))
    out = ['<p class="meta">DFM 几何测量（本地只读线索）：状态 %s；'
           '最终通过/失败仍以客户端 DRC 为准。</p>' % esc(label)]
    th = dfm.get("thresholds") or {}
    out.append('<p class="meta">阈值(mil)：线宽 %s / 间距 %s / 孔径 %s / 铜到板边 %s；来源 %s。</p>'
               % (esc(th.get("trackWidth")), esc(th.get("clearance")),
                  esc(th.get("minDrill")), esc(th.get("copperToEdge")),
                  esc(dfm.get("thresholdSource"))))
    out.append("<table><tr><th>规则</th><th>实测最小值</th><th>阈值</th><th>命中</th></tr>")
    names = {"trackWidth": "DFM-TRK 线宽", "clearance": "DFM-CLR 间距",
             "minDrill": "DFM-DRL 孔径", "copperToEdge": "DFM-EDG 板边距"}
    for key, name in names.items():
        m = (dfm.get("metrics") or {}).get(key) or {}
        out.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            esc(name), esc(m.get("measuredMin", "—")), esc(m.get("threshold", "—")),
            esc(m.get("breachCount", "—"))))
    out.append("</table>")
    for n in dfm.get("notes") or []:
        out.append('<p class="muted">%s</p>' % esc(n))
    return "\n".join(out)


# 执行能力分区的展示文案。auto 可逆地自动落盘；其余都是「仅建议/需手动」，
# 必须在审批前就让工程师看到，避免走到 apply 才 aborted（第二轮评审 P1）。
_EXEC_LABEL = {
    "auto": ('badge ok', "可自动修复"),
    "advisory": ('badge warn', "仅建议（不写工程）"),
    "manual-only": ('badge warn', "需手动操作（当前不可自动执行）"),
}
# 按 op 名的权威执行能力表。渲染时**以 op 为准**，不盲信 diff 里的 execution 字段：
# diff.json 是明文，手工/LLM 改写可把 pcb.silkAvoid 标成 auto 展示给审批人，
# 虽然 apply 仍会拒（不会造成实际写入），但会误导审批（第二轮评审 P2）。
# 此表与 plan.EXECUTION 同源，刻意独立定义以解耦 report 对 plan 的依赖。
_AUTHORITATIVE_MODE = {
    "sch.setNoConnect": "auto",
    "sch.replacePart": "auto",
    "pcb.importChanges": "auto",
    "deliverable.rename": "auto",
    "sch.addDecap": "advisory",
    "sch.fixNetLabel": "manual-only",
    "pcb.silkAvoid": "auto",
    "pcb.edgeFit": "auto",
    "pcb.keepout": "auto",
}


def _execution_of(ch: dict) -> str:
    # 优先按 op 名复算权威能力；未知 op 保守降级 manual-only。
    # diff 里的 execution 字段仅作审计留痕，不参与渲染判定（防伪造）。
    return _AUTHORITATIVE_MODE.get(ch.get("op"), "manual-only")


def render_changes(changes) -> str:
    if not changes:
        return '<p class="muted">未提供 diff.json，无改版方案可展示。</p>'

    # 执行能力说明用权威文案按 mode 生成，**不读 diff 里的 executionNote**：
    # diff 是明文，手工改 executionNote 可让「需手动操作」徽章旁出现
    # 「已实测可自动落盘」的矛盾说明误导审批人（第三轮评审 P2-4）。
    # rationale/note 是「为什么改」的理由，与执行能力无关，保留展示。
    _AUTHORITATIVE_NOTE = {
        "auto": "经批准后由白名单写入并复验",
        "advisory": "仅输出建议，不写工程",
        "manual-only": "当前不可自动执行，需在 EDA 中手动处理",
    }
    groups = {"auto": [], "advisory": [], "manual-only": []}
    for i, ch in enumerate(changes, 1):
        groups[_execution_of(ch)].append((i, ch))

    out = []
    out.append('<p class="note">改版方案按执行能力分区：<b>可自动修复</b>经批准后由白名单'
               '写入并复验；<b>仅建议/需手动</b>当前不会自动改工程，请在 EDA 中手动处理。'
               '两者都停在 await_confirm 等待批准。</p>')
    out.append("<table><tr><th>#</th><th>操作</th><th>目标</th><th>执行能力</th><th>依据 / 说明</th></tr>")
    for mode in ("auto", "advisory", "manual-only"):
        cls, label = _EXEC_LABEL[mode]
        authoritative = _AUTHORITATIVE_NOTE[mode]
        for i, ch in groups[mode]:
            target = ch.get("target") or {}
            ref = "%s: %s" % (target.get("kind", ""), target.get("ref", ""))
            # rationale/note 只作为「改版理由」附加，绝不让 diff 的字段覆盖权威执行能力说明。
            # rationale 来自明文 diff，未经类型校验：数字 / 数组 / dict 都会
            # 在字符串拼接时抛 TypeError（第三轮评审 P1）。先 truthy 判断再
            # str() 归一，既保留原样文本也不让畸形输入打断报告生成。
            why = ch.get("rationale") or ch.get("note") or ""
            reason = authoritative + ("；理由：" + str(why) if why else "")
            reason_html = esc(reason)
            # advisory 项可附安全手动清单与不自动执行原因；只作文本展示，
            # 不参与执行能力判定（能力永远按 op 从权威表复算）。
            steps = ch.get("manualSteps")
            if isinstance(steps, list) and steps:
                reason_html += '<br><span class="small">手动清单：%s</span>' % esc(
                    '；'.join('%d. %s' % (n, s) for n, s in enumerate(steps, 1)))
            why_not = ch.get("whyNotAuto")
            if why_not:
                reason_html += '<br><span class="small">不自动执行原因：%s</span>' % esc(str(why_not))
            out.append("<tr><td>%d</td><td><code>%s</code></td><td>%s</td>"
                       "<td><span class=\"%s\">%s</span></td><td>%s</td></tr>" % (
                           i, esc(ch.get("op")), esc(ref.strip(": ")),
                           cls, label, reason_html))
    out.append("</table>")
    return "\n".join(out)


# 严重级别按权威 op 能力映射，与上面的执行能力分区互为补充（不是第二套判定）：
# diff 是明文，不采信其中的 severity 字段，避免人工/模型改写降低告警级别。
_SEVERITY_LABEL = {
    "critical": ('badge bad', "严重 critical"),
    "warning": ('badge warn', "警告 warning"),
    "info": ('badge muted', "提示 info"),
}
_SEVERITY_OF = {
    "sch.setNoConnect": "info",
    "sch.replacePart": "warning",
    "pcb.importChanges": "warning",
    "deliverable.rename": "info",
    "sch.addDecap": "info",
    "sch.fixNetLabel": "warning",
    "pcb.silkAvoid": "warning",
    "pcb.edgeFit": "warning",
    "pcb.keepout": "warning",
}


def render_severity_groups(changes) -> str:
    """按 critical / warning / info 分组展示方案，并附可复制的手动步骤。

    不改动 render_changes 的执行能力分区；不承诺"跳转到 EDA 对象"深链接
    （客户端无该接口），手动项只给可复制文本步骤。
    """
    if not changes:
        return ""
    groups = {"critical": [], "warning": [], "info": []}
    for i, ch in enumerate(changes, 1):
        if isinstance(ch, dict):
            groups[_SEVERITY_OF.get(ch.get("op"), "warning")].append((i, ch))

    out = ['<h3>按严重级别分组</h3>',
           '<p class="note">级别由权威 op 能力映射推导，<b>不采信 diff 明文中的 severity 字段</b>；'
           '与上方「执行能力分区」互为补充，不改变审批门禁。客户端无对象深链接接口，'
           '手动项提供可复制文字步骤。</p>']
    for level in ("critical", "warning", "info"):
        items = groups[level]
        if not items:
            continue
        cls, label = _SEVERITY_LABEL[level]
        out.append('<h4><span class="%s">%s</span> · %d 条</h4>' % (cls, label, len(items)))
        out.append('<ul>')
        for i, ch in items:
            target = ch.get("target") or {}
            ref = "%s: %s" % (target.get("kind", ""), target.get("ref", ""))
            exec_cls, exec_label = _EXEC_LABEL[_execution_of(ch)]
            out.append('<li><code>%s</code> %s <span class="%s">%s</span>'
                       ' <span class="%s">%s</span>（方案 #%d）</li>' % (
                           esc(ch.get("op")), esc(ref.strip(": ")),
                           cls, label, exec_cls, exec_label, i))
            steps = ch.get("manualSteps")
            if isinstance(steps, list) and steps:
                text = '\n'.join('%d. %s' % (n, s) for n, s in enumerate(steps, 1))
                out.append('<p class="small">一键复制手动步骤：<br>'
                           '<pre class="copyable">%s</pre></p>' % esc(text))
        out.append('</ul>')
    return "\n".join(out)


def render_apply_summary(summary) -> str:
    """渲染 apply 落盘的实测数字；两种来源（apply-runtime / DEVLOG 转录）都标注清楚。"""
    if not summary:
        return '<p class="muted">未提供 apply-summary.json，无实测数字可展示。</p>'
    source = summary.get("sourceType") or "未提供"
    ops = summary.get("ops") or []
    # 是否至少有一个 op 真的带磁盘证据。deliverable.rename 这类 op 的
    # diskChanged 为 None（apply.py 直取未落盘字段），不能让它蹭“已复核”的措辞。
    any_disk = any(
        (op.get("diskChanged") or op.get("schematic") or op.get("pcb"))
        for op in ops
    ) if isinstance(ops, list) else False
    if source == "apply-runtime":
        origin = "由 apply.py 成功后直接落盘"
        # 只有确实带了 diskChanged 的运行时数字，才可以说“本次已按磁盘复核”。
        # 转录数字绝不能套用这句话（诚信红线）。
        reliability = ("数字取自各 op 的 diskChanged，apply 时已按磁盘 sha / size 复核。"
                       if any_disk else
                       "本轮 op 未带磁盘证据（diskChanged），无可复核的落盘数字。")
    else:
        origin = "人工转录自 %s" % (summary.get("source") or "DEVLOG")
        reliability = ("<strong>本次运行未复核</strong>：这些数字是人工从 DEVLOG 转录的，"
                       "未在本轮 apply 中重新读磁盘校验；仅作历史案例展示，不作为当前工程的实测证据。")
    out = ['<div class="note">数据来源：<strong>%s</strong>（sourceType=<code>%s</code>）。%s</div>'
           % (esc(origin), esc(source), reliability)]
    if ops:
        out.append("<table><tr><th>操作</th><th>耗时</th><th>落盘前 sha</th><th>落盘后 sha</th><th>size</th></tr>")
        for op in ops:
            if not isinstance(op, dict):
                out.append("<tr><td colspan='5'>%s</td></tr>" % esc(op))
                continue
            dc = op.get("diskChanged") or {}
            if not isinstance(dc, dict):
                dc = {}
            # 兼容两种结构：apply-runtime 的扁平 diskChanged（新版已带全套字段），
            # 与早期 DEVLOG 转录的 schematic / pcb 嵌套结构。
            # 取值顺序：显式全字段 > 嵌套 > 旧简写，避免只显示单侧绝对值。
            raw_nested = op.get("schematic") or op.get("pcb") or {}
            nested = raw_nested if isinstance(raw_nested, dict) else {}
            before = (dc.get("shaBefore") or dc.get("beforeSha") or
                      nested.get("shaBefore"))
            after = (dc.get("shaAfter") or dc.get("afterSha") or
                     nested.get("shaAfter"))
            size_before = dc.get("sizeBefore") or nested.get("sizeBefore")
            size_after = dc.get("sizeAfter") or nested.get("sizeAfter")
            if size_after is None:
                size_after = dc.get("size")  # 旧简写 size == after
            delta = dc.get("sizeDelta") or nested.get("sizeDelta")
            # 旧简写只有 size + sizeDelta 时，用 after - delta 还原 before，
            # 否则只显示单值会把 “243892 → 253483” 吞成 “253483 (+9591)”。
            if size_before is None and size_after is not None and delta:
                try:
                    size_before = size_after - delta
                except (TypeError, ValueError):
                    pass
            if size_before is not None and size_after is not None:
                size_text = "%s → %s" % (size_before, size_after)
            else:
                size_text = str(size_after if size_after is not None else
                                (("+%s" % delta) if delta else "—"))
            detail = []
            nc_before = dc.get("noConnectBefore")
            nc_after = dc.get("noConnectAfter")
            if nc_before is None:
                nc_before = nested.get("noConnectBefore")
            if nc_after is None:
                nc_after = nested.get("noConnectAfter")
            # 只在两侧都有值时才打箭头，避免渲染出 “0→None”。
            if nc_before is not None and nc_after is not None:
                detail.append("NO_CONNECT %s→%s" % (nc_before, nc_after))
            out.append("<tr><td><code>%s</code></td><td>%ss</td><td><code>%s</code></td>"
                       "<td><code>%s</code></td><td>%s%s</td></tr>" % (
                           esc(op.get("op")), esc(op.get("elapsedSec")),
                           esc(before), esc(after), esc(size_text),
                           (" · " + esc(" ".join(detail))) if detail else ""))
        out.append("</table>")
    verify = summary.get("verify") or {}
    if verify:
        # Python bool 格式化成 True/False（大写），与第四节复验段的 passed:true
        # 写法不一致；这里显式转小写，保证同一报告里 passed 的写法统一。
        passed = verify.get("passed")
        passed_label = ("true" if passed is True else
                        "false" if passed is False else "未提供")
        out.append('<p class="meta">复验：%ss · %s · %s</p>' % (
            esc(verify.get("elapsedSec")), esc(verify.get("status")),
            badge(passed, "passed:%s" % passed_label)))
    return "\n".join(out)


def _card_text(value, limit: int = 160) -> str:
    """把期望/实测值压成可读单行文本；任意类型都不抛异常（明文 diff 无类型校验）。"""
    def scalar(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if v is None:
            return "—"
        return str(v)

    if value is None:
        return "—"
    if isinstance(value, dict):
        text = "；".join("%s=%s" % (k, scalar(v))
                        for k, v in list(value.items())[:6])
    elif isinstance(value, (list, tuple)):
        text = "；".join(scalar(x) for x in list(value)[:8])
    else:
        text = scalar(value)
    return (text[:limit] + "…") if len(text) > limit else (text or "—")


# diskChanged 里已由独立列展示的字段，不再重复进"实测业务值"列。
_CARD_HASH_SIZE_KEYS = {
    'sha256', 'shaBefore', 'shaAfter', 'beforeSha', 'afterSha',
    'sizeBefore', 'sizeAfter', 'sizeDelta', 'size', 'writes',
}


def _card_size_pair(dc: dict) -> str:
    """size 展示：优先前后绝对值；旧简写 size+sizeDelta 还原 before。"""
    sb = dc.get('sizeBefore')
    sa = dc.get('sizeAfter')
    if sa is None:
        sa = dc.get('size')
    delta = dc.get('sizeDelta')
    if sb is None and sa is not None and delta:
        try:
            sb = sa - delta
        except (TypeError, ValueError):
            pass
    if sb is not None and sa is not None:
        return "%s → %s" % (sb, sa)
    if sa is not None:
        return str(sa) + ((" (+%s)" % delta) if delta else "")
    return "—"


def render_supply_demo(diff) -> str:
    """供应链最小演示数据集候选提案（只读、不可执行）。

    诚信红线：合成 DEMO- 料号，非实时、非权威、不参与任何判定、不可直接执行。
    只展示「若采集真实快照，replacePart 候选提案长什么样」的结构化格式。
    diff 里没有该字段时不渲染；字段畸形也不崩溃。
    """
    demo = (diff or {}).get('supplyDemoProposals')
    if not isinstance(demo, dict) or not demo:
        return ""
    proposals = demo.get('proposals')
    proposals = proposals if isinstance(proposals, list) else []
    out = ['<h3>供应链候选提案（演示数据集 · 只读 · 不可执行）</h3>']
    out.append('<div class="warnbox"><strong>演示数据，非实时供应链：</strong>%s '
               '<span class="badge warn">不可直接执行</span></div>'
               % esc(demo.get('disclaimer') or '合成示例，不构成备料依据。'))
    if demo.get('sourceNote'):
        out.append('<p class="meta">%s</p>' % esc(demo['sourceNote']))
    if not proposals:
        out.append('<p class="muted">演示数据集已加载，但未匹配到工程器件，无候选提案可展示。</p>')
        return "\n".join(out)
    out.append('<table><tr><th>当前器件</th><th>演示候选（DEMO- 占位）</th>'
               '<th>来源 / 理由</th><th>批准选择</th></tr>')
    for prop in proposals:
        if not isinstance(prop, dict):
            continue
        tgt = prop.get('target') if isinstance(prop.get('target'), dict) else {}
        target = "%s / %s" % (_card_text(tgt.get('value'), 40),
                              _card_text(tgt.get('package'), 40))
        cands = prop.get('candidates') if isinstance(prop.get('candidates'), list) else []
        cand_bits = []
        for c in cands:
            if not isinstance(c, dict):
                continue
            cand_bits.append("<code>%s</code> %s（%s，库存 %s，价 %s）" % (
                esc(c.get('cNumber')), esc(c.get('mpn')), esc(c.get('package')),
                esc(c.get('stock')), esc(c.get('price'))))
        reason_bits = []
        for c in cands:
            if isinstance(c, dict) and c.get('reason'):
                reason_bits.append(esc(_card_text(c.get('reason'))))
        selected = prop.get('selectedByHuman')
        selected_txt = "待人工选择" if selected is None else esc(_card_text(selected, 40))
        out.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
            esc(target), "<br>".join(cand_bits) or "—",
            "<br>".join(dict.fromkeys(reason_bits)) or "—", selected_txt))
    out.append('</table>')
    out.append('<p class="meta">以上候选为 <code>%s</code> 的合成演示数据，不含 '
               '<code>libraryUuid</code>，<strong>不可直接执行</strong>；'
               '真实写入仍须工程师人工提供 libraryUuid + name。'
               '供应链可贴片性判定仍以权威快照为准（当前未采集 → indeterminate）。</p>'
               % esc(demo.get('basis') or 'demoSnapshot'))
    return "\n".join(out)


def render_change_evidence_cards(diff, apply_summary, verify=None) -> str:
    """改版前后证据对照卡片（P1 方案 A）：按 op 对齐 diff(期望) 与 apply-summary(实测)。

    这是**结构化对照，不是前后截图、不是自动高亮视觉 diff**。只展示已有落盘证据，
    不产生新结论。任一来源缺失都如实标注，绝不编造实测值或"已复核"措辞。
    """
    raw_changes = (diff or {}).get('changes') or []
    summary = apply_summary or {}
    raw_ops = summary.get('ops') or []
    changes = raw_changes if isinstance(raw_changes, list) else []
    ops = raw_ops if isinstance(raw_ops, list) else []
    if not changes and not ops:
        return ""

    source = summary.get('sourceType') or '未提供'
    reliable = source == 'apply-runtime'
    out = ['<h3>改版前后证据对照卡片（结构化对照，非截图）</h3>']
    if not ops:
        out.append('<div class="warnbox">未提供 apply-summary.json 或本轮无实测 op：'
                   '<strong>实测侧为空</strong>（可能尚未执行 apply）。'
                   '卡片只展示计划期望，不据此编造实测数字。</div>')
    elif not reliable:
        out.append('<div class="warnbox"><strong>实测数字来源：%s（%s）</strong>——'
                   '这些数字是人工转录，<strong>本轮未复核磁盘</strong>，'
                   '仅作历史对照，不作为当前工程的实测证据。</div>' % (
                       esc(source), esc(summary.get('source') or '未注明来源')))
    else:
        out.append('<div class="note">实测数字来源：<strong>apply-runtime</strong>'
                   '（apply.py 成功后落盘，各 op 已按磁盘 sha / size 复核）；'
                   '期望侧来自 diff 方案明文，仅作对照，不代表权威判定。</div>')

    vd = ((verify or {}).get('clientDrc') or {})
    passed = vd.get('passed')
    if passed is None:
        passed = (verify or {}).get('passed')
    if passed is not None:
        out.append('<p class="meta">改后复验（详见第四节）：%s。</p>' % badge(
            passed, "passed:%s" % ("true" if passed is True else "false")))

    out.append('<table><tr><th>#</th><th>操作</th><th>目标</th>'
               '<th>期望（diff 方案）</th><th>实测（apply 落盘）</th>'
               '<th>落盘前 sha</th><th>落盘后 sha</th><th>size 变化</th></tr>')

    # 按 op 名分桶 + 游标逐个匹配：同名 op 多次出现也不错位。
    buckets = {}
    for op in ops:
        if isinstance(op, dict):
            buckets.setdefault(str(op.get('op')), []).append(op)
    cursors = {}

    def disk_of(op):
        dc = op.get('diskChanged') or op.get('schematic') or op.get('pcb') or {}
        return dc if isinstance(dc, dict) else {}

    rows = []
    for ch in changes:
        if not isinstance(ch, dict):
            continue
        opname = str(ch.get('op') or '未提供')
        idx = cursors.get(opname, 0)
        cursors[opname] = idx + 1
        matched = buckets.get(opname, [])
        m = matched[idx] if idx < len(matched) else None

        target = ch.get('target')
        if isinstance(target, dict):
            target_text = "%s: %s" % (target.get('kind', ''), target.get('ref', ''))
        else:
            target_text = str(target or '')

        expect = []
        params = ch.get('params')
        if isinstance(params, dict) and params:
            expect.append(_card_text(params))
        why = ch.get('rationale') or ch.get('note')
        if why:
            expect.append("理由：" + _card_text(why))
        expect_text = "；".join(expect) if expect else "—"

        if m is None:
            actual_text, sha_b, sha_a, size_text = "未提供实测（该 op 未执行）", None, None, "—"
        else:
            dc = disk_of(m)
            biz = ["%s=%s" % (k, _card_text(v, 60)) for k, v in dc.items()
                   if k not in _CARD_HASH_SIZE_KEYS]
            actual_text = "；".join(biz) if biz else "仅 sha / size 变化"
            sha_b = dc.get('shaBefore') or dc.get('beforeSha')
            sha_a = dc.get('shaAfter') or dc.get('afterSha')
            size_text = _card_size_pair(dc)

        rows.append((opname, target_text.strip(': '), expect_text,
                     actual_text, sha_b, sha_a, size_text))

    if not changes:
        # 只有实测、没有 diff：期望侧如实标"缺方案对照"。
        for op in ops:
            if not isinstance(op, dict):
                continue
            dc = disk_of(op)
            biz = ["%s=%s" % (k, _card_text(v, 60)) for k, v in dc.items()
                   if k not in _CARD_HASH_SIZE_KEYS]
            rows.append((str(op.get('op') or '未提供'),
                         str(op.get('target') or '—'),
                         "缺 diff 方案，无期望对照",
                         ("；".join(biz) if biz else "实测见右侧 sha / size"),
                         dc.get('shaBefore') or dc.get('beforeSha'),
                         dc.get('shaAfter') or dc.get('afterSha'),
                         _card_size_pair(dc)))

    for n, (opname, target, expect, actual, sha_b, sha_a, size) in enumerate(rows, 1):
        out.append("<tr><td>%d</td><td><code>%s</code></td><td>%s</td>"
                   "<td>%s</td><td>%s</td>"
                   "<td><code title=\"%s\">%s</code></td>"
                   "<td><code title=\"%s\">%s</code></td><td>%s</td></tr>" % (
                       n, esc(opname), esc(target), esc(expect), esc(actual),
                       esc(sha_b or ''), esc(short_hash(sha_b) or '—'),
                       esc(sha_a or ''), esc(short_hash(sha_a) or '—'),
                       esc(size)))
    out.append("</table>")
    out.append('<p class="meta">说明：本卡片是结构化证据对照（操作 / 目标 / '
               '期望 / 实测 / 落盘 sha / size），<strong>不是前后截图或自动高亮差异图</strong>。'
               '.eprj3 无可高亮的文本 diff，客户端截图导出 API 未实测，'
               '本项目不宣称自动视觉对照。如需真截图，请提供改前 / 改后图片走下一节并排展示。</p>')
    return "\n".join(out)


def render_compare(before: str | None, after: str | None) -> str:
    """前后截图并排对照；只展示用户提供的图，不生成、不标注工程内容。"""
    if not before and not after:
        return ""
    out = ["<h2>八、改版前后对照图</h2>",
           '<p class="meta">以下为用户提供的前后截图，报告只做并排展示，不对其内容做判定。</p>',
           '<table><tr><th>改前</th><th>改后</th></tr><tr>']
    for path in (before, after):
        if path and os.path.isfile(path):
            # 图片以本地相对路径引用；HTML 与图片需放在同一目录树或用相对路径。
            name = os.path.basename(path)
            if not os.path.splitext(name)[1]:
                # 无扩展名时 <img> 可能不渲染，降级为文字提示而非静默产出坏图。
                out.append('<td class="muted">%s（无图片扩展名，跳过展示）</td>' % esc(name))
            else:
                out.append('<td><img src="%s" style="max-width:100%%;border:1px solid #d8dee4" '
                           'alt="%s"></td>' % (esc(name), esc(name)))
        else:
            out.append('<td class="muted">%s</td>' % esc(path or "未提供"))
    out.append("</tr></table>")
    return "\n".join(out)


def collect_pending(inspect, diff, verify, rules_dir) -> list:
    """汇总所有 indeterminate / 缺数据的项，附补数据指引。"""
    pending = []

    cd = (inspect or {}).get("clientDrc") or {}
    if cd.get("status") != "determinate":
        pending.append({
            "item": "客户端 DRC 判定（检查阶段）",
            "why": "状态为 %s，无法给出确定结论" % (cd.get("status") or "未提供"),
            "fix": "确认 lceda-pro 已安装且客户端已登录；运行 lceda-pro doctor，"
                   "三项（ok / connected / versionMatch）全绿后重跑 inspect。",
        })

    silk = (inspect or {}).get("dfmSilk") or {}
    if silk.get("status") == "indeterminate":
        pending.append({
            "item": "丝印压焊盘判定（DFM-SLK）",
            "why": "本地丝印检测为 indeterminate：%s"
                   % (silk.get("note") or "无可判定几何（全圆弧/无适用封装/无 .epcb2）"),
            "fix": "确认工程含 .epcb2 且有同时具备丝印直线段与焊盘的封装；"
                   "圆弧段与旋转焊盘需人工复核。可用 python scripts/pcb_silk.py --json 单独查看。",
        })

    ic = (inspect or {}).get("interfaceChecks") or {}
    if ic.get("status") in ("indeterminate", "skipped"):
        for item in (ic.get("indeterminate") or [])[:10]:
            pending.append({
                "item": "接口级规则：%s" % (item.get("ruleId") or "未提供网表"),
                "why": "证据不足或数据缺失，按约定降级为待确认：%s"
                       % (item.get("reason") or ic.get("reason") or ic.get("note") or "无证据"),
                "fix": "提供含 pinRoles / value / params 的网表（--netlist），"
                       "或在 rules/interface.json 核对阈值后重跑；无证据的结论不进审批流。",
            })
        if not ic.get("indeterminate"):
            pending.append({
                "item": "接口级规则检查",
                "why": "状态 %s：%s" % (ic.get("status"), ic.get("reason") or ic.get("note") or "无网表"),
                "fix": "提供 --netlist 网表后重跑 inspect；未提供时不做接口级判定。",
            })

    dfm = (inspect or {}).get("dfmGeometry") or {}
    if dfm.get("status") == "indeterminate":
        pending.append({
            "item": "DFM 几何测量（线宽/间距/孔径/板边距）",
            "why": "本地只读测量为 indeterminate：%s"
                   % (dfm.get("reason") or dfm.get("note") or dfm.get("error") or "缺几何或阈值"),
            "fix": "确认工程含 .epcb2 且板框在 OUTLINE 层（polyType=BOARD_OUTLINE）；"
                   "阈值单位须为 mil。可用 python scripts/pcb_dfm.py --json 单独查看。",
        })

    local_drc = (inspect or {}).get("localDrc") or {}
    if local_drc.get("status") in ("collected", "determinate"):
        pending.append({
            "item": "本地 DRC 数字",
            "why": "本地 AABB 近似结果的判定口径是 %s，按规则不参与判定"
                   % (local_drc.get("decision") or local_drc.get("status") or "未提供"),
            "fix": "仅作线索使用；最终判定以客户端 pcb_Drc.check(true,false,false) 的布尔值为准。",
        })

    vd = ((verify or {}).get("clientDrc") or {})
    if vd.get("status") == "indeterminate":
        pending.append({
            "item": "客户端 DRC 判定（复验阶段）",
            "why": "复验 clientDrc.status=indeterminate，改后是否通过没有确定结论",
            "fix": "复跑 verify，确认 doctor 三项全绿且会话可达；不得把未提供判成通过。",
        })
    if vd.get("categoriesError"):
        pending.append({
            "item": "DRC 类别明细",
            "why": "类别采集失败：%s（4.1.128 上 verbose check 可能挂死），本次拿不到类别名"
                   % vd.get("categoriesError"),
            "fix": "类别名单独会话、60s 预算采集；拿不到写 null，不参与 passed 判定。"
                   "判定只认 check(true,false,false) 的布尔值。",
        })

    for ch in (diff or {}).get("changes") or []:
        op = ch.get("op") or ""
        if op == "sch.addDecap":
            pending.append({
                "item": "去耦电容放置（sch.addDecap）",
                "why": "该项是 advisory：只给安全手动清单，不调用 add、不改工程；"
                       "Unique ID 与 PCB 关联仍需人工处理",
                "fix": "按方案里的手动清单在 EDA 中放置电容并重新 Import Changes；"
                       "重跑 check / verify 后再决定是否接受。",
            })
        elif op and op not in ("sch.setNoConnect", "pcb.importChanges", "deliverable.rename"):
            pending.append({
                "item": "未实现的改版操作：%s" % op,
                "why": "该 op 在执行器里是占位，走到会抛未实现并回滚、记 aborted",
                "fix": "按能力矩阵改用已实装 op，或先在真实 EDA 会话完成 API 实测后再启用。",
            })

    if rules_dir:
        supply = load_json(os.path.join(rules_dir, "supply-chain.json")) or {}
        snap = supply.get("snapshot") or {}
        if snap.get("status") == "not-collected" or not snap.get("parts"):
            pending.append({
                "item": "供应链可贴片性",
                "why": "snapshot.status=%s、parts 为空，没有真实料号，任何结论都是猜测"
                       % snap.get("status", "未提供"),
                "fix": "按 rules/supply-chain.json 的 collectionProtocol 采集真实 C 号与库存，"
                       "写入 snapshot 并注明渠道与时间后重跑。",
            })
        stack = load_json(os.path.join(rules_dir, "stackup.json")) or {}
        if stack.get("decision") == "semi-deterministic":
            pending.append({
                "item": "叠层 / 阻抗",
                "why": "属半确定判定：工程未声明叠层参数时不可与默认目标比较",
                "fix": "在工程中声明叠层数、板材、厚度与阻抗目标，再按 rules/stackup.json 对照。",
            })

    return pending


def render_pending(pending) -> str:
    if not pending:
        return '<p class="muted">本次没有待人工确认项。</p>'
    out = ['<div class="note">这些项<strong>不是失败</strong>，而是缺少判定所需的数据或通道。'
           '按本项目约定，缺数据时如实报 "indeterminate" 而不是猜测。</div>']
    out.append("<table><tr><th>待确认项</th><th>为什么无法判定</th><th>怎么补数据</th></tr>")
    for p in pending:
        out.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            esc(p["item"]), esc(p["why"]), esc(p["fix"])))
    out.append("</table>")
    return "\n".join(out)


def render_timeline(log) -> str:
    if not log:
        return '<p class="muted">未提供 decision-log.json，无审批链可展示。</p>'
    entries = log.get("entries") or []
    if not entries:
        return '<p class="muted">审批链为空。</p>'
    out = ['<div class="timeline">']
    prev_approval_env = None  # 上一条带 environment 的 apply，用于标注相邻环境变更
    for e in entries:
        # 批准环境提示：只展示已有 environment 字段，比较相邻 apply 的 hostname/tty。
        # 不是身份认证、不改变链合法性——换机器/终端可能是预期行为（state.py env 子命令同源）。
        env = e.get("environment")
        env_bits = []
        if isinstance(env, dict) and env:
            env_bits.append("批准环境 hostname=<code>%s</code> tty=%s" % (
                esc(env.get("hostname")), "是" if env.get("tty") else "否"))
            cur_env = (env.get("hostname"), env.get("tty"))
            if prev_approval_env is not None and prev_approval_env != cur_env:
                env_bits.append('<span class="badge warn">环境变更：与上一条批准不同</span>')
            prev_approval_env = cur_env
        actor = e.get("actor") or ""
        who = badge("ok" if str(actor).startswith("human") else "muted", actor)
        out.append('<div class="event"><div class="line">'
                   '<code>#%s</code> %s &larr; %s &nbsp; %s</div>' % (
                       esc(e.get("seq")), esc(e.get("state")),
                       esc(e.get("fromState") or "—"), who))
        bits = []
        if e.get("note"):
            bits.append(esc(e["note"]))
        if e.get("approvedBy"):
            bits.append("批准人 <code>%s</code>" % esc(e["approvedBy"]))
        if e.get("diffHash"):
            bits.append("diffHash <code title=\"%s\">%s</code>" % (
                esc(e["diffHash"]), esc(short_hash(e["diffHash"]))))
        bits.append("entryHash <code title=\"%s\">%s</code>" % (
            esc(e.get("entryHash")), esc(short_hash(e.get("entryHash")))))
        bits.append("prevHash <code title=\"%s\">%s</code>" % (
            esc(e.get("prevHash")), esc(short_hash(e.get("prevHash")))))
        if e.get("contextHash"):
            bits.append("依赖上下文 <code title=\"%s\">%s</code>" % (
                esc(e["contextHash"]), esc(short_hash(e["contextHash"]))))
        if e.get("triggeredBy"):
            bits.append("根因回溯 <code>%s</code>" % esc(e["triggeredBy"]))
        bits.extend(env_bits)
        bits.append(esc(e.get("ts")))
        out.append('<div class="small">%s</div>' % " &nbsp;·&nbsp; ".join(bits))
        out.append("</div>")
    out.append("</div>")
    out.append('<p class="meta">哈希链完整性请用 <code>python scripts/state.py check --log &lt;log&gt;</code> 独立校验；'
               '上游证据变化导致的 <code>stale</code> 批准标记也由该命令输出（本报告只展示当时的依赖上下文哈希，不自行判定失效）。'
               '本报告只负责展示，不替代校验。</p>')
    return "\n".join(out)


def build_html(inspect, diff, verify, log, pending, sources, apply_summary=None,
               before=None, after=None) -> str:
    project = (inspect or {}).get("project") or (log or {}).get("project", {}).get("path") or "未提供"
    cd = (inspect or {}).get("clientDrc") or {}
    vd = ((verify or {}).get("clientDrc") or {})
    generated = datetime.now().astimezone().isoformat(timespec="seconds")

    head = [
        "<!DOCTYPE html>", '<html lang="zh-CN">', "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        "<title>硬件设计审查报告</title>", CSS, "</head>", "<body>",
        "<h1>硬件设计审查报告</h1>",
        '<div class="meta">工程：%s &nbsp;·&nbsp; 生成时间：%s</div>' % (esc(project), esc(generated)),
    ]

    overview = [
        "<h2>一、总览</h2>", "<table>",
        "<tr><th>阶段</th><th>状态</th><th>说明</th></tr>",
        "<tr><td>检查 inspect</td><td>%s</td><td>%s</td></tr>" % (
            badge((inspect or {}).get("status"), (inspect or {}).get("status") or "未提供"),
            esc((inspect or {}).get("precheckFailed") or "—")),
        "<tr><td>客户端 DRC（改前）</td><td>%s</td><td>%s</td></tr>" % (
            # 按 passed 上色而非 status：determinate 是"判定有效"，不是"通过"，
            # 绿标必须扣在 passed:true 上，否则一次失败检查会被误读为通过。
            badge(cd.get("passed"), "passed:%s" % ("true" if cd.get("passed") is True
                  else ("false" if cd.get("passed") is False else "未提供"))),
            esc(", ".join(map(str, cd.get("categories") or []))
                or cd.get("channel") or "—")),
        "<tr><td>复验 verify（改后）</td><td>%s</td><td>%s</td></tr>" % (
            badge(vd.get("passed"), "passed:true" if vd.get("passed") is True else
                  ("passed:false" if vd.get("passed") is False else "未提供")),
            esc((verify or {}).get("channel") or "—")),
        "<tr><td>方案哈希 diffHash</td><td colspan=\"2\"><code>%s</code></td></tr>" % (
            esc((diff or {}).get("diffHash") or "未提供")),
        "</table>",
    ]

    findings = [
        "<h2>二、发现的问题</h2>",
        '<p class="meta">交付物类发现：</p>',
        render_findings((inspect or {}).get("deliverables", {}).get("findings")),
        render_silk(inspect),
        render_dfm_geometry(inspect),
        '<p class="meta">客户端 DRC 类别数：%s</p>' % esc(cd.get("categoryCount")),
    ]

    changes = ["<h2>三、改版方案</h2>",
               render_changes((diff or {}).get("changes")),
               render_severity_groups((diff or {}).get("changes")),
               render_evidence_cards(diff)]

    verify_section = [
        "<h2>四、改后复验</h2>",
        '<div class="%s">%s 客户端 DRC 判定：%s。渠道：%s。</div>' % (
            "note" if vd.get("passed") is True else "warnbox",
            "改后" if vd.get("passed") is True else "复验",
            badge(vd.get("passed"), "passed:%s" % ("true" if vd.get("passed") is True
                  else ("false" if vd.get("passed") is False else "未提供"))),
            esc((verify or {}).get("channel") or "未提供")),
        '<p class="meta">成功判据：客户端 DRC 布尔值 + 目标文件 sha256 / size 实际变化；'
        'API 返回 true 不算落盘。落盘前后对照见 <code>tests/evidence/&lt;case&gt;/apply-summary.json</code>'
        '（若存在），README 与 DEVLOG 同步记录；报告本身不重算这些数字。</p>',
    ]

    pending_section = ["<h2>五、待人工确认</h2>", render_pending(pending)]

    _as = apply_summary or {}
    # 转录数据不是“实测”——标题随来源变，避免把历史案例说成本轮实测（诚信红线）。
    apply_title = ("六、实测落盘数字" if _as.get("sourceType") == "apply-runtime"
                   else "六、历史案例数字（未复核）")
    apply_section = ["<h2>%s</h2>" % apply_title,
                     render_apply_summary(apply_summary),
                     render_change_evidence_cards(diff, apply_summary, verify),
                     render_supply_demo(diff)]

    timeline = ["<h2>七、审批链时间线</h2>", render_timeline(log)]

    compare_section = [render_compare(before, after)]

    source_rows = "".join(
        "<li><code>%s</code></li>" % esc(s) for s in sources)
    foot = [
        "<h2>证据来源</h2>", "<ul>%s</ul>" % source_rows,
        "<footer>本报告由 <code>scripts/report.py</code> 从落盘证据渲染；"
        "只读、不改工程、不产生新结论。与仓库 README / DEVLOG 保持一致。</footer>",
        "</body>", "</html>",
    ]

    return "\n".join(head + overview + findings + changes + verify_section +
                     pending_section + apply_section + timeline + compare_section + foot)


def main() -> int:
    ap = argparse.ArgumentParser(description="把审查证据渲染成单页 HTML 报告", allow_abbrev=False)
    ap.add_argument("--inspect", help="inspect.json 路径")
    ap.add_argument("--diff", help="diff.json 路径")
    ap.add_argument("--verify", help="verify.json 路径")
    ap.add_argument("--log", help="decision-log.json 路径")
    ap.add_argument("--rules-dir", help="rules/ 目录，用于生成待确认区块的补数据指引")
    ap.add_argument("--apply-summary", help="apply-summary.json 路径（实测落盘数字）")
    ap.add_argument("--before", help="改前截图路径（与 --after 一起做并排对照）")
    ap.add_argument("--after", help="改后截图路径")
    ap.add_argument("--out", required=True, help="输出 HTML 路径")
    args = ap.parse_args()

    inspect = load_json(args.inspect)
    diff = load_json(args.diff)
    verify = load_json(args.verify)
    log = load_json(args.log)
    apply_summary = load_json(args.apply_summary)

    pending = collect_pending(inspect, diff, verify, args.rules_dir)
    sources = [p for p in (args.inspect, args.diff, args.verify, args.log,
                           args.apply_summary) if p]

    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    # 截图复制到报告目录，保证 HTML 用相对路径就能显示（不依赖原图位置）。
    copied = []
    for tag, src in (("before", args.before), ("after", args.after)):
        if not (src and os.path.isfile(src)):
            continue
        ext = os.path.splitext(src)[1]
        if not ext:
            print("warn: 截图 %s 无扩展名，跳过复制" % src, file=sys.stderr)
            continue
        dst = os.path.join(out_dir, "%s%s" % (tag, ext))
        try:
            shutil.copy2(src, dst)
            copied.append((tag, dst))
        except OSError as exc:
            # 权限不足 / 磁盘满 / 同名目录等不应让整个报告生成失败，降级为原路径文字。
            print("warn: 截图复制失败 %s -> %s: %s" % (src, dst, exc), file=sys.stderr)

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(build_html(inspect, diff, verify, log, pending, sources,
                           apply_summary,
                           next((p for t, p in copied if t == "before"), args.before),
                           next((p for t, p in copied if t == "after"), args.after)))

    print("report: %s" % os.path.abspath(args.out))
    print("pending: %d  item(s)" % len(pending))
    return 0


# 英文 Windows 的 cp1252 管道无法编码 ensure_ascii=False 的中文 JSON；
# 强制 UTF-8 输出，避免 CLI/CI 子进程重定向时 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')


if __name__ == "__main__":
    raise SystemExit(main())
