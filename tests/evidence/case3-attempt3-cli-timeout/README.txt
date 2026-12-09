# case3-attempt3-cli-timeout

本目录保存 2026-12-09 第四轮 inspect **失败**的现场，不是一条完整审批链。

- check_project 已切到 lceda-pro CLI 通道，但公共模块 eda_cli 的 DRC_JS 里
  同时调用了 pcb_Drc.check(true,false,true)（verbose）。
- verbose 分支在客户端 4.1.128 上挂死，invoke 300s 超时，inspect 返回 indeterminate。
- 目录内仅有 3 个文件：client-drc.raw.json（超时错误原文）、inspect.json、local-drc.txt。

## 记录一次事故：本目录归档时曾被覆盖

归档时"先 Remove-Item 再复制"的做法，误删了**第三轮**（5 文件：decision-log / diff /
inspect / local-drc / proposal）的归档内容，第三轮证据已不可恢复。

已固化纪律：归档一律使用唯一目录名 case3-attempt<N>-<原因>；禁止先删再复制；
目标目录已存在就换新名字，绝不覆盖（见 skills/review/SKILL.md「归档纪律」）。