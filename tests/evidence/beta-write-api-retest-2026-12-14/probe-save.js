// 第二阶段：显式 save 后核对落盘。复用 apply.py 的既有口径。
const report = { probe: 'pcb_PrimitiveString + pcb_Document.save', stages: [] };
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

await stage('getProject', async () => {
  let proj = null;
  for (let i = 0; i < 120; i++) {
    proj = await eda.dmt_Project.getCurrentProjectInfo();
    if (proj && proj.uuid) break;
    await new Promise(function (r) { setTimeout(r, 500); });
  }
  if (!proj || !proj.uuid) throw new Error('PROJECT_NOT_READY_AFTER_POLL');
  report.projectUuid = proj.uuid;
  return { uuid: proj.uuid };
});

await stage('getAll.beforeSave', async () => {
  const all = await eda.pcb_PrimitiveString.getAll();
  return { count: Array.isArray(all) ? all.length : null,
    texts: (Array.isArray(all) ? all : []).map(t => t.getState_Text()).slice(0, 5) };
});

await stage('pcb_Document.save', async () => {
  const v = await eda.pcb_Document.save();
  return { saved: v };
});

await stage('waitForAllDocsConsistent', async () => {
  const v = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
  return { value: v };
});

await stage('waitForPersistReady', async () => {
  const v = await eda.sch_SourceDocument.waitForPersistReady(
    { projectId: report.projectUuid, timeoutMs: 120000 });
  return { value: v };
});

return report;
