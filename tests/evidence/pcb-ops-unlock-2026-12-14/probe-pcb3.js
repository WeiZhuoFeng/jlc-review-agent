// 第三阶段：折线/图像图元是否承载丝印层(3)与板框层(11)，modify 是否可用
const report = { probe: 'PCB polyline/image layers', stages: [] };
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
const brief = (p) => ({ id: String(p.getState_PrimitiveId()),
  layer: p.getState_Layer(), lineWidth: p.getState_LineWidth(),
  polygon: (function () { try { return p.getState_Polygon().getSource(); } catch (e) { return null; } })() });

await stage('polyline.getAll', async () => {
  const all = await eda.pcb_PrimitivePolyline.getAll();
  const dist = {};
  for (const p of (Array.isArray(all) ? all : [])) {
    const k = String(p.getState_Layer()); dist[k] = (dist[k] || 0) + 1;
  }
  return { count: Array.isArray(all) ? all.length : null, layers: dist,
    sample: (Array.isArray(all) ? all : []).slice(0, 2).map(brief) };
});
await stage('polyline.getAll(layer=3)', async () => {
  const all = await eda.pcb_PrimitivePolyline.getAll('', 3);
  return { count: Array.isArray(all) ? all.length : null,
    top2: (Array.isArray(all) ? all : []).slice(0, 2).map(brief) };
});
await stage('polyline.getAll(layer=11)', async () => {
  const all = await eda.pcb_PrimitivePolyline.getAll('', 11);
  return { count: Array.isArray(all) ? all.length : null,
    top2: (Array.isArray(all) ? all : []).slice(0, 2).map(brief) };
});
await stage('image.getAll', async () => {
  const all = await eda.pcb_PrimitiveImage.getAll();
  const dist = {};
  for (const i of (Array.isArray(all) ? all : [])) {
    const k = String(i.getState_Layer()); dist[k] = (dist[k] || 0) + 1;
  }
  return { count: Array.isArray(all) ? all.length : null, layers: dist };
});
const target = await stage('pickPolyline', async () => {
  const all = await eda.pcb_PrimitivePolyline.getAll();
  const p = (Array.isArray(all) ? all : [])[0];
  if (!p) throw new Error('NO_POLYLINE');
  return brief(p);
});
if (target) {
  await stage('polyline.modify.lineWidth(+2)', async () => {
    const p = await eda.pcb_PrimitivePolyline.modify(target.id,
      { lineWidth: target.lineWidth + 2 });
    return p ? { returned: true, lineWidth: p.getState_LineWidth() } : { returned: false };
  });
  await stage('polyline.get.afterModify', async () => {
    const p = await eda.pcb_PrimitivePolyline.get(target.id);
    if (!p) throw new Error('POLYLINE_GET_NULL');
    return brief(p);
  });
  await stage('polyline.modify.restore', async () => {
    await eda.pcb_PrimitivePolyline.modify(target.id,
      { lineWidth: target.lineWidth });
    return { restored: true };
  });
}
await stage('pcb_Document.save', async () => {
  return { saved: await eda.pcb_Document.save() };
});
return report;
