// 客户端 DRC 探测脚本（由 easyeda.js run --pcb 执行）
// 返回值经 eda.js 的标准信封返回：{ ok, value: { passed, categoryCount, categories } }
const passed = await eda.pcb_Drc.check(true, false, false);
const details = await eda.pcb_Drc.check(true, false, true);

const cats = [];
for (const node of (Array.isArray(details) ? details : [])) {
  const title = Array.isArray(node.title) ? node.title.join(' ') : String(node.title || '');
  if (title) cats.push(title);
}

return {
  passed: passed === true,
  categoryCount: cats.length,
  categories: cats.slice(0, 20),
};
