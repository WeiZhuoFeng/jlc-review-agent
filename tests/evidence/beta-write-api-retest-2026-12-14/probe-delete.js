// 第三阶段：delete + save，验证写 API 全链路可逆且落盘。
const report = { probe: 'pcb_PrimitiveString.delete + save', stages: [] };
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
const id = 'abed12bd6e131289';
await stage('getAll.beforeDelete', async () => {
  const all = await eda.pcb_PrimitiveString.getAll();
  return { count: Array.isArray(all) ? all.length : null };
});
await stage('delete', async () => {
  const v = await eda.pcb_PrimitiveString.delete([id]);
  return { deleted: v };
});
await stage('getAll.afterDelete', async () => {
  const all = await eda.pcb_PrimitiveString.getAll();
  return { count: Array.isArray(all) ? all.length : null };
});
await stage('pcb_Document.save', async () => {
  const v = await eda.pcb_Document.save();
  return { saved: v };
});
return report;
