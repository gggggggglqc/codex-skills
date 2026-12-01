import fs from 'node:fs/promises';
import path from 'node:path';
import { FileBlob, SpreadsheetFile } from '@oai/artifact-tool';

const [basePath, evidencePath, outputPath, targetMonth, previewPath] = process.argv.slice(2);
if (!basePath || !evidencePath || !outputPath || !targetMonth || path.resolve(basePath) === path.resolve(outputPath)) {
  throw new Error('用法: node append_project_purchase.mjs 原工作簿.xlsx 取数.json 修订版.xlsx YYYY-MM [预览.png]');
}
const evidence = JSON.parse(await fs.readFile(evidencePath, 'utf8'));
if (evidence.month !== targetMonth) {
  throw new Error('Q21 取数账期与出表账期不一致');
}
const { documents, imc_materials: materials, vouchers } = evidence;
const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(basePath));
const getSheet = name => workbook.worksheets.getItem(name);
const mapping = getSheet('编号与来源');
if (mapping.getUsedRange().values.slice(1).some(row => row[0] === 'Q21' || String(row[1]) === '711')) {
  throw new Error('工作簿已包含 Q21，请检查现有核对结果');
}
const name = '工厂-项目组自采';
const rule = ['Q21', '711', name];
const overview = getSheet('核对总览');
const overviewTitle = String(overview.getRange('A1').values[0][0]);
const monthLabel = `${targetMonth.slice(0, 4)}年${Number(targetMonth.slice(5))}月`;
if (!overviewTitle.includes(monthLabel) && !overviewTitle.includes(targetMonth)) {
  throw new Error('原工作簿账期与 Q21 取数账期不一致');
}

function append(sheet, rows) {
  const start = sheet.getUsedRange(true).rowCount;
  const range = sheet.getRangeByIndexes(start, 0, rows.length, rows[0].length);
  range.values = rows;
  return range;
}

function sumSide(rows, side, field) {
  if (rows.some(row => row[side] && row[side][field] == null)) return null;
  return rows.reduce((sum, row) => sum + Number(row[side]?.[field] ?? 0), 0);
}

function fieldDiff(row, field, tolerance = 0.0000001) {
  return row.source?.[field] == null || row.target?.[field] == null
    || Math.abs(Number(row.source[field]) - Number(row.target[field])) > tolerance;
}

const both = documents.filter(row => row.source && row.target);
const qtyDiffs = both.filter(row => fieldDiff(row, 0)).length;
const amountDiffs = both.filter(row => !fieldDiff(row, 0) && fieldDiff(row, 1, 0.005)).length;
const units = new Set(documents.map(row => row.unit_code).filter(Boolean));
const sourceQty = units.size > 1 ? '按单位见明细' : sumSide(documents, 'source', 0);
const targetQty = units.size > 1 ? '按单位见明细' : sumSide(documents, 'target', 0);
const sourceAmount = sumSide(documents, 'source', 1);
const targetAmount = sumSide(documents, 'target', 1);
const qtyStatus = documents.length === 0 ? '当期无可比业务'
  : both.length === documents.length && qtyDiffs === 0 ? '逐键一致' : '有差异，见 Q21 明细';
const amountStatus = documents.length === 0 ? '当期无可比业务'
  : both.length === documents.length && !both.some(row => fieldDiff(row, 1, 0.005))
    ? '逐键按分一致' : '有差异，见 Q21 明细';
const comparable = materials.filter(row => !fieldDiff(row, 0) && row.source[1] != null && row.target[1] != null);
const imcCost = sumSide(comparable, 'source', 1);
const fmsCost = sumSide(comparable, 'target', 1);
const imcPending = materials.length - comparable.length;
const imcDiff = comparable.filter(row => fieldDiff(row, 1, 0.005)).length;
const unpushed = vouchers.filter(row => row.push_status_factory === 3).length;
const noStrategy = vouchers.filter(row => !row.strategy_match).length;
const linked = vouchers.filter(row => row.single_link || row.merge_link).length;
const voucherStatus = vouchers.length === 0 ? '无 FMS 日志'
  : `未推送 ${unpushed} 条，缺匹配策略 ${noStrategy} 条${linked ? '，关联凭证金额待按生效策略核对' : '，无单推或合推关联'}`;

overview.getRange('A1').values = [[overviewTitle.replace('Q01–Q20', 'Q01–Q21')]];
append(overview, [
  ['Q21 项目组自采数量', '工厂同步范围，按账务月', sourceQty, targetQty, qtyStatus],
  ['Q21 项目组自采成本', 'IOM ↔ FMS（301）', sourceAmount, targetAmount, amountStatus],
  ['Q21 IMC 计价 ↔ FMS', '各区域／工厂组织／物料', imcCost, fmsCost,
    materials.length ? `按分一致 ${comparable.length - imcDiff} 键，金额差 ${imcDiff} 键，待确认 ${imcPending} 键` : '当期无可比业务'],
  ['Q21 产销核算凭证', '账套 5', `${vouchers.length} 条日志`, `${linked} 条有推送关联`, voucherStatus],
]).format.wrapText = true;
append(mapping, [[...rule, '实入正品＋残品', '数量、金额、凭证', '其他入库原因 6；IMC 55/6']]).format.wrapText = true;
mapping.getRange('E:E').format.columnWidth = 17;
append(getSheet('数量核对'), [[...rule, documents.length, both.length,
  documents.filter(row => row.source && !row.target).length,
  documents.filter(row => !row.source && row.target).length, qtyDiffs, sourceQty, targetQty,
  typeof sourceQty === 'number' && typeof targetQty === 'number' ? targetQty - sourceQty : null]]);
append(getSheet('成本核对'), [[...rule, documents.filter(row => row.source).length,
  documents.filter(row => row.target).length, both.length, sourceAmount, targetAmount,
  sourceAmount != null && targetAmount != null ? targetAmount - sourceAmount : null, amountDiffs]]);
append(getSheet('IMC成本核对'), [[...rule,
  comparable.filter(row => (Number(row.source[1]) || Number(row.target[1])) && !fieldDiff(row, 1, 0.005)).length,
  comparable.filter(row => !Number(row.source[1]) && !Number(row.target[1])).length,
  fmsCost, imcCost, imcCost - fmsCost,
  sumSide(materials.filter(row => !comparable.includes(row)), 'target', 1), null]]);

const detail = workbook.worksheets.add('Q21明细');
detail.getRange('A:I').format.columnWidth = 16;
detail.getRange('A:A').format.columnWidth = 25;
detail.getRange('B:B').format.columnWidth = 29;
detail.getRange('D:D').format.columnWidth = 31;
detail.getRange('I:I').format.columnWidth = 29;
detail.getRange('J:J').format.columnWidth = 25;
detail.getRange('K:K').format.columnWidth = 25;
detail.getRange('L:L').format.columnWidth = 13;
detail.getRange('A1').values = [['Q21 工厂-项目组自采（711）']];

function section(row, title, headers, rows) {
  detail.getRangeByIndexes(row - 1, 0, 1, 1).values = [[title]];
  const header = detail.getRangeByIndexes(row, 0, 1, headers.length);
  header.values = [headers];
  header.format = { fill: '#DCE6F1', font: { bold: true }, wrapText: true, rowHeight: 32 };
  if (rows.length) detail.getRangeByIndexes(row + 1, 0, rows.length, headers.length).values = rows;
  else detail.getRangeByIndexes(row + 1, 0, 1, 1).values = [['当期无记录']];
  return row + Math.max(rows.length, 1) + 3;
}
const n = value => value == null ? null : Number(value);
let next = section(3, 'IOM 与 FMS 按单据、仓库、货主、物料和单位',
  ['区域 / 仓库', '入库单号', '物料', '单位编码', 'IOM数量', 'FMS数量', 'IOM成本（301）', 'FMS成本（301）', '核对结果', 'IOM公司成本（305）', 'FMS公司成本（305）', '货主'],
  documents.map(r => [`${r.district ?? ''} / ${r.warehouse ?? ''}`, r.order_code, r.goods_code, r.unit_code,
    n(r.source?.[0]), n(r.target?.[0]), n(r.source?.[1]), n(r.target?.[1]),
    !r.source ? '仅 FMS' : !r.target ? '仅 IOM' : [0,1,2].some(i => fieldDiff(r, i, i ? 0.005 : 0.0000001)) ? '有差异' : '一致',
    n(r.source?.[2]), n(r.target?.[2]), r.owner_code]));
if (documents.length) {
  const last = 4 + documents.length;
  detail.getRange(`E5:F${last}`).setNumberFormat('#,##0.######');
  detail.getRange(`G5:H${last}`).setNumberFormat('#,##0.00');
  detail.getRange(`J5:K${last}`).setNumberFormat('#,##0.00');
}
next = section(next, 'IMC 区域计价与 FMS 按区域、物料',
  ['区域', '物料', 'IMC数量', 'FMS数量', 'IMC金额', 'FMS金额', '核对结果'],
  materials.map(r => [r.district, r.goods_code, n(r.source?.[0]), n(r.target?.[0]),
    n(r.source?.[1]), n(r.target?.[1]), fieldDiff(r, 0) ? '数量待核' : fieldDiff(r, 1, 0.005) ? '金额待核' : '一致']));
section(next, '产销核算账套 5 凭证关联及策略',
  ['FMS日志ID', '入库单号', '存货类别', '仓型（入 / 出）', '推送状态', '策略匹配', '单推 / 合推关联'],
  vouchers.map(r => [String(r.log_id), r.order_code, r.stock_type, `${r.psi_in_warehouse_type} / ${r.psi_out_warehouse_type}`,
    r.push_status_factory === 3 ? '未推送' : r.push_status_factory, r.strategy_match ? '有' : '缺匹配策略',
    `${r.single_link ? '有' : '无'} / ${r.merge_link ? '有' : '无'}`]));
detail.freezePanes.freezeRows(4);

for (const sheetName of ['核对总览', '编号与来源', '数量核对', '成本核对', 'IMC成本核对']) {
  if (!getSheet(sheetName).getUsedRange().values.some(row => String(row[0]).startsWith('Q21'))) {
    throw new Error(`出表遗漏 Q21：${sheetName}`);
  }
}
const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);
if (previewPath) {
  const preview = await workbook.render({ sheetName: detail.name, range: 'A1:I17', scale: 1 });
  await fs.writeFile(previewPath, new Uint8Array(await preview.arrayBuffer()));
}
