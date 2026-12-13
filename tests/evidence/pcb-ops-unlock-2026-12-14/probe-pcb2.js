// 第二阶段：改「已有线段」的坐标（silkAvoid/edgeFit 的核心路径）+ create 复测
const report = { probe: 'PCB line modify existing', stages: [] };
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
const brief = (l) => ({ id: String(l.getState_PrimitiveId()),
  layer: l.getState_Layer(), startX: l.getState_StartX(),
  startY: l.getState_StartY(), endX: l.getState_EndX(),
  endY: l.getState_EndY(), lineWidth: l.getState_LineWidth() });

await stage('line.getAll.layerDistribution', async () => {
  const all = await eda.pcb_PrimitiveLine.getAll();
  const dist = {};
  for (const l of (Array.isArray(all) ? all : [])) {
    const k = String(l.getState_Layer()); dist[k] = (dist[k] || 0) + 1;
  }
  return { count: Array.isArray(all) ? all.length : null, layers: dist,
    sample: (Array.isArray(all) ? all : []).slice(0, 3).map(brief) };
});
await stage('line.getAll(layer=3)', async () => {
  const all = await eda.pcb_PrimitiveLine.getAll('', 3);
  return { count: Array.isArray(all) ? all.length : null,
    top3: (Array.isArray(all) ? all : []).slice(0, 3).map(brief) };
});

const target = await stage('pickSilkLine', async () => {
  const all = await eda.pcb_PrimitiveLine.getAll('', 3);
  const l = (Array.isArray(all) ? all : [])[0];
  if (!l) throw new Error('NO_SILK_LINE');
  return brief(l);
});
if (target) {
  await stage('line.modify.endX(+10)', async () => {
    const l = await eda.pcb_PrimitiveLine.modify(target.id,
      { endX: target.endX + 10, lineWidth: target.lineWidth + 2 });
    return l ? { returned: true, endX: l.getState_EndX(),
                 lineWidth: l.getState_LineWidth() } : { returned: false };
  });
  await stage('line.get.afterModify', async () => {
    const l = await eda.pcb_PrimitiveLine.get(target.id);
    if (!l) throw new Error('LINE_GET_NULL');
    return brief(l);
  });
  await stage('line.modify.restore', async () => {
    const l = await eda.pcb_PrimitiveLine.modify(target.id,
      { endX: target.endX, lineWidth: target.lineWidth });
    return l ? { restored: true } : { restored: false };
  });
}

await stage('line.create(official layer=1)', async () => {
  const x = 2000 + Math.floor(Math.random() * 100000);
  const y = 2000 + Math.floor(Math.random() * 100000);
  const l = await eda.pcb_PrimitiveLine.create('', 1, x, y, x + 600, y, 10, false);
  if (!l) throw new Error('LINE_CREATE_NULL');
  const id = String(l.getState_PrimitiveId());
  report.createdLineId = id;
  return brief(l);
});
await stage('region.get.regionName', async () => {
  const all = await eda.pcb_PrimitiveRegion.getAll();
  const r = (Array.isArray(all) ? all : [])[0];
  if (!r) throw new Error('NO_REGION');
  return { id: String(r.getState_PrimitiveId()),
    regionName: r.getState_RegionName(), layer: r.getState_Layer(),
    ruleType: r.getState_RuleType() };
});
await stage('pcb_Document.save', async () => {
  return { saved: await eda.pcb_Document.save() };
});
return report;
