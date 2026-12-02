# 存货核算明细核对（产销）

**核心数据**　区域存货成本管理（IMC）中生产类单据的「单据明细」（财务单据）↔「存货收发存明细（参与存货成本核算明细）」。核对 57 生产完工入库、166 领料出库的数量与发生额逐键一致。本专项独立于生产日志核对执行与汇报：FMS 生产日志 ↔ 财务单据明细在生产日志专项，本专项只做财务单据明细 ↔ 参与核算明细，两边结果不混计。

**必要维度**　核算月、账务时间、核算组织、区域、仓库（166 无仓库）、物料、单据类型。

1. 左侧（IMC 单据明细，即财务单据）与 IMC「存货收发存明细→单据明细」页同源：57 取 `erp_iom.finance_finish_job`，数量 `arrive_num`，金额 `arrive_num × cost_price`，账务时间 `billing_time`；166 取 `erp_iom.finance_take_material` 及子表，数量 `base_unit_apply_num`，金额 `base_unit_apply_num × cost_price`，账务时间取表头 `billing_time`。查询口径对应 `DistrictInventoryCostDetailOrdersMapper.searchDistrictFinishJobStockDetails`／`searchDistrictTakeMaterialStockDetails`：仓库限 `oms_product.warehouse` 中 `accounting_organization=2` 且 district 属核算区域的仓库，排除样品货主（`sample.owner.code`，默认 `OW018`）。

2. 右侧（参与存货成本核算明细）取 `erp_cost.district_inventory_cost_details`：`accounting_organization=2`、`calculation_month=目标月`，`order_type=57` 取 `income_num`／`income_amount`，`order_type=166` 取 `delivery_num`／`delivery_amount`。自然月与会计期间分别确认，`billing_time` 与 `calculation_month` 按同月对齐。

3. 粒度与键：57 按 区域＋仓库＋物料；166 按 区域＋物料（核算行 `warehouse_code` 为空，单据侧先按区域下仓库范围汇总到区域）。区域由仓库主数据 district 映射。数量取基本单位；发生额按分一致，差额小于 0.01 记一致并保留尾差展示。

4. 差异分类：一致／数量差／金额差／单据有核算无／核算有单据无。单据有核算无先查物料 `cost_price` 是否为空或 0（未定价未参与核算），再查区域核算覆盖；金额差查单价来源（工厂生产价／区域领用价）与舍入；核算有单据无追溯调整单、跨期或重复入账。57 完工成本未回写期间，两侧发生额同为 0，如实展示并注明。

5. 2026-11 实测基线（2026-12-02 只读）：57 一致 2,286 键／2,182 物料，数量 73,711,673.698530 两侧相等；单据有核算无 66 键（66 物料）410,011.000000，金额 0；发生额两侧 0（完工成本未回写 41,530 行）。166 一致 2,714 键／2,552 物料，数量 100,010,948.789710 两侧相等，金额 35,189,351.876947 vs 35,189,351.876951（差 0.000004）；单据有核算无 66 物料 410,011.000000（`cost_price` 为空）。两腿缺口对称，其余对到分。

6. 取数参考（只读，参数化账期）：

```sql
-- 右：参与核算明细（57 入库腿 / 166 出库腿）
SELECT district, warehouse_code, goods_code,
       SUM(income_num) income_qty, SUM(income_amount) income_amt,
       SUM(delivery_num) delivery_qty, SUM(delivery_amount) delivery_amt
FROM erp_cost.district_inventory_cost_details
WHERE accounting_organization=2 AND calculation_month=%s AND order_type IN (57,166)
GROUP BY district, warehouse_code, goods_code;

-- 左：57 财务完工（区域由仓库主数据映射）
SELECT w.district, a.warehouse_code, a.material_code,
       SUM(a.arrive_num) qty, SUM(a.arrive_num*a.cost_price) amt
FROM erp_iom.finance_finish_job a
JOIN oms_product.warehouse w ON w.warehouse_code=a.warehouse_code
 AND w.accounting_organization=2 AND w.district IN (/*核算区域*/)
WHERE a.billing_time>=%s AND a.billing_time<%s
  AND (a.owner_code IS NULL OR a.owner_code<>'OW018')
GROUP BY 1,2,3;

-- 左：166 财务领料（按区域汇总，核算行不落仓库）
SELECT w.district, d.material_code,
       SUM(d.base_unit_apply_num) qty, SUM(d.base_unit_apply_num*d.cost_price) amt
FROM erp_iom.finance_take_material h
JOIN erp_iom.finance_take_material_detail d ON d.finance_take_material_id=h.finance_take_material_id
JOIN oms_product.warehouse w ON w.warehouse_code=h.emit_warehouse_code
 AND w.accounting_organization=2 AND w.district IN (/*核算区域*/)
WHERE h.billing_time>=%s AND h.billing_time<%s
  AND (h.owner_code IS NULL OR h.owner_code<>'OW018')
GROUP BY 1,2;
```

7. 输出（独立专项）：工作簿与汇报单独成节/成页，不与生产日志核对混计；57、166 各一行汇总（单据数量、核算数量、数量差；单据发生额、核算发生额、金额差；差异键/物料数），差异明细按区域、物料（57 含仓库）列出。本专项允许列示 IMC 数字，仅限本专项结论。只读核对，使用本地 `erp-mysql` 配置（见 [工作区与运行方式](workspace.md)），先核两边总量，再按键定位差异，不修改任何数据。
