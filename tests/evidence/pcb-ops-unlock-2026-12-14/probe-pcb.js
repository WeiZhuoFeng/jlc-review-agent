// 解锁前实测：pcb_PrimitiveLine / pcb_PrimitiveRegion / pcb_MathPolygon beta API
// 在临时副本上运行；每阶段独立记录，失败不中断后续阶段。
const report = { probe: 'PCB line/region beta API', stages: [] };
const stage = async (name, fn) => {
  try {
    const v = await fn();
    report.stages.push({ name: name, ok: true, value: v });
    return v;
  } catch (e) {
    report.stages.push({ name: name, ok: false,
      error: String((e && (e.stack || e.message)) || e) });
    return null;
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
  if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000)))
    throw new Error('PCB_DOC_NOT_READY');
  return { pcbUuid: pcbs[0].uuid };
});

const linesBefore = await stage('line.getAll.before', async () => {
  const all = await eda.pcb_PrimitiveLine.getAll();
  return { count: Array.isArray(all) ? all.length : null };
});
const lx = 2000 + Math.floor(Math.random() * 100000);
const ly = 2000 + Math.floor(Math.random() * 100000);
const line = await stage('line.create(layer=3 silkscreen)', async () => {
  const l = await eda.pcb_PrimitiveLine.create('', 3, lx, ly, lx + 600, ly, 10, false);
  if (!l) throw new Error('LINE_CREATE_NULL');
  return { id: String(l.getState_PrimitiveId()), layer: l.getState_Layer(),
    startX: l.getState_StartX(), endX: l.getState_EndX(),
    lineWidth: l.getState_LineWidth() };
});
if (line) {
  await stage('line.modify', async () => {
    const l = await eda.pcb_PrimitiveLine.modify(line.id,
      { lineWidth: 24, endX: lx + 1000 });
    return l ? { returned: true, lineWidth: l.getState_LineWidth(),
                 endX: l.getState_EndX() } : { returned: false };
  });
  await stage('line.get.afterModify', async () => {
    const l = await eda.pcb_PrimitiveLine.get(line.id);
    if (!l) throw new Error('LINE_GET_NULL');
    return { lineWidth: l.getState_LineWidth(), endX: l.getState_EndX() };
  });
}
await stage('line.getAll.after', async () => {
  const all = await eda.pcb_PrimitiveLine.getAll();
  return { count: Array.isArray(all) ? all.length : null };
});

await stage('region.getAll.before', async () => {
  const all = await eda.pcb_PrimitiveRegion.getAll();
  return { count: Array.isArray(all) ? all.length : null };
});
const rx = 2000 + Math.floor(Math.random() * 100000);
const ry = 2000 + Math.floor(Math.random() * 100000);
const region = await stage('region.create', async () => {
  const poly = eda.pcb_MathPolygon.createPolygon(['R', rx, ry, 500, 300, 0, 0]);
  const r = await eda.pcb_PrimitiveRegion.create(1, poly, [2, 5],
    'JLC_UNLOCK_PROBE', 10, false);
  if (!r) throw new Error('REGION_CREATE_NULL');
  return { id: String(r.getState_PrimitiveId()), layer: r.getState_Layer(),
    ruleType: r.getState_RuleType(), regionName: r.getState_RegionName() };
});
if (region) {
  await stage('region.modify', async () => {
    const r = await eda.pcb_PrimitiveRegion.modify(region.id,
      { layer: 2, ruleType: [2, 5], regionName: 'JLC_UNLOCK_UPDATED' });
    return r ? { returned: true } : { returned: false };
  });
  await stage('region.get.afterModify', async () => {
    const r = await eda.pcb_PrimitiveRegion.get(region.id);
    if (!r) throw new Error('REGION_GET_NULL');
    return { layer: r.getState_Layer(), ruleType: r.getState_RuleType(),
      regionName: r.getState_RegionName() };
  });
}
await stage('region.getAll.after', async () => {
  const all = await eda.pcb_PrimitiveRegion.getAll();
  return { count: Array.isArray(all) ? all.length : null };
});

await stage('pcb_Document.save', async () => {
  const v = await eda.pcb_Document.save();
  return { saved: v };
});
await stage('waitForAllDocsConsistent', async () => {
  return { value: await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 }) };
});
return report;
