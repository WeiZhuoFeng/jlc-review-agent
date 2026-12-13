// 只读证据复测：pcb_PrimitiveString.create / modify（beta 写 API）
// 在临时副本工程上运行；每阶段独立记录，不吞异常。
const report = {
  probe: 'pcb_PrimitiveString.create/modify retest',
  bridgeCallPath: 'pcb_PrimitiveString',
  stages: []
};
const stage = async (name, fn) => {
  try {
    const v = await fn();
    report.stages.push({ name: name, ok: true, value: v });
    return v;
  } catch (e) {
    report.stages.push({ name: name, ok: false,
      error: String((e && (e.stack || e.message)) || e) });
    throw e;
  }
};

await stage('waitForReady', async () => {
  await eda.dmt_Project.waitForReady(undefined, 60000);
  return 'ready';
});

await stage('openPcbDocument', async () => {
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
  return { pcbUuid: pcbs[0].uuid, tabId: String(tabId) };
});

const before = await stage('getAll.before', async () => {
  const all = await eda.pcb_PrimitiveString.getAll();
  return { count: Array.isArray(all) ? all.length : null };
});

const created = await stage('create', async () => {
  const x = 2000 + Math.floor(Math.random() * 100000);
  const y = 2000 + Math.floor(Math.random() * 100000);
  const t = await eda.pcb_PrimitiveString.create(
    3, x, y, 'JLC_BETA_RETEST_PROBE', 'default', 45, 6, 3,
    0, false, 0, false, false);
  if (!t) throw new Error('CREATE_RETURNED_NULL');
  return { x: x, y: y,
    primitiveId: String(t.getState_PrimitiveId()),
    primitiveType: String(t.getState_PrimitiveType()),
    layer: t.getState_Layer(), text: t.getState_Text(),
    fontSize: t.getState_FontSize() };
});

await stage('get.afterCreate', async () => {
  const t = await eda.pcb_PrimitiveString.get(created.primitiveId);
  if (!t) throw new Error('GET_AFTER_CREATE_RETURNED_NULL');
  return { text: t.getState_Text(), fontSize: t.getState_FontSize() };
});

await stage('modify', async () => {
  const t = await eda.pcb_PrimitiveString.modify(created.primitiveId,
    { text: 'JLC_BETA_RETEST_UPDATED', fontSize: 60 });
  return t ? { returned: true, text: t.getState_Text(),
               fontSize: t.getState_FontSize() } : { returned: false };
});

const refreshed = await stage('get.afterModify', async () => {
  const t = await eda.pcb_PrimitiveString.get(created.primitiveId);
  if (!t) throw new Error('GET_AFTER_MODIFY_RETURNED_NULL');
  return { text: t.getState_Text(), fontSize: t.getState_FontSize() };
});

const after = await stage('getAll.after', async () => {
  const all = await eda.pcb_PrimitiveString.getAll();
  return { count: Array.isArray(all) ? all.length : null };
});

report.verdict = {
  modifyTextApplied: refreshed.text === 'JLC_BETA_RETEST_UPDATED',
  modifyFontSizeApplied: refreshed.fontSize === 60,
  countDelta: (after.count === null || before.count === null)
    ? null : (after.count - before.count)
};
return report;
