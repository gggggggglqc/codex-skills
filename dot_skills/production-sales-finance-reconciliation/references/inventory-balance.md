# 存货余额核对

**核心数据**　IMC 期初、本期收入／发出、调整、期末结存。总账侧取产销核算账簿 `1403.01 原材料`、核算维度为空的期末净额。

**必要维度**　计价月、核算组织、区域、可用仓库／货主、物料、货类、账套／组织／账簿、会计期间、科目。

1. 取目标计价月的 IMC 存货收发存及结存，验证计价完成情况。区域存货成本管理期末金额取 `erp_cost.district_stock_cost.surplus_amount`，收发存明细从 `erp_cost.district_inventory_cost_details` 取。根据当月结账输出确认期初、期末结存行及收发调整行的实际标记。区域汇总没有仓库或货主时按共同维度核。期末结存行、结转行和发生额按各自用途取数，复核明细汇总与库存成本表的差额。
2. 按业务方向分别核期初＋本期收入－本期发出±未计入收发的调整＝期末，核数量和金额。目标期与上期均有有效快照时，核上期期末与本期期初。差异追溯到物料、在途、期初、成本调整、货主范围或未结账数据。
3. 对齐计价月与会计期间、核算组织与产销核算账簿、本位币。总账取科目余额表中科目编码等于 `1403.01`、核算维度为空的余额行，检查导出中的「空」为真实的空维度。总账期末净额＝期末借方余额－期末贷方余额。已结账时可用 `fms_bill.term_start_balance` 对应期间的 `term_end_standard_currency_balance_debit`、`term_end_standard_currency_balance_credit` 验证，并以期初净额及过账分录勾稽。未结账时以科目余额表查询结果为准。差额＝同范围 IMC 期末结存金额－总账期末净额。若缺总账余额行或缺同范围数据，保留已得金额并注明缺数侧及所需数据。
4. 可运行 `python scripts/reconcile_inventory_balance.py --month YYYY-MM --district <区域编码> --org <组织> --book <账簿> --fiscal-period YYYY.MM --out <文件.json>`，取 IMC 期初、收入、发出、期末、库存成本表与总账空维度余额，并自动生成 5 页签工作簿、`核对报告.md` 与 `钉钉回复.txt`（可选 `--stamp YYYYMMDD`）。未结账的过账分录滚算值作为暂核证据，并对余额表查询结果。下钻先按物料、仓库／区域与进出方向对齐，再按类型、原因和货主查差异。追抵消时分别保留原单和对应抵消单，查同单跨货主、跨类型、跨月与范围排除，避免按净额相等判为逐单一致。

## 分组发生额与凭证

**核心数据**　各数据分组的业务／IMC 发生额 → FMS 日志配置金额 → 实际凭证分录，包含成本调整单。

**必要维度**　计价月／会计期间、分组编码和名称、账簿、科目、核算维度、借贷方向、币种、来源单号／日志流水及凭证号。

1. 从目标产销核算范围内销售、生产、采购、其他出入库的适用分组、当期有效来源和凭证关联取并集。按各日志方案计算来源发生额，保留业务与 FMS 两侧单边记录。通过生效的金额字段、科目、维度、方向及红字策略，从 FMS 日志复算各分组应入账借方和贷方金额。按实际会计期间及币种与有效凭证比较，差额＝配置复算金额－实际凭证金额，借、贷分开列。以 `1403.01` 空维度过账分录汇总对余额表时，应用与期末余额相同的筛选。
2. 工厂成本调整含 `734` 应付成本调整、`735` 成本调整、`736` 利润补差调整。源取 `erp_cost.district_cost_adjust_order` 的 `adjust_order_id`、`adjust_month`、`adjust_type`、`status`、`adjust_money`。按工厂核算范围及 `fms_cost.psi_other_stock_group_config` 的类型和状态取单，账务日期按调整月末，金额带符号直取 `adjust_money`，数量为零。已查配置均取状态 `2`，类型分别为 `1,7`、`2,3,4,5,6,10`、`8`。用单号关联日志，另查源单缺日志和日志缺凭证。已进入 IMC 收发存的调整可查入库 `75`、出库 `85`、结存 `195`，按来源勾稽并去重。普通库存调整出入库分组 `704`、`714` 按各自日志来源核对。
3. 单推按日志和凭证关系核对。合推先还原批次成员，按实际合并键核整批，再按明确的来源关系列分组实际金额。混合分组且凭证分录无法归属时，标注批次差额和涉及分组，分组实入金额列「无法分拆」。同一实际分录按关联粒度只计一次。逐分组列预期金额、实际金额、差额，并标明未出凭证、跨期、缺策略、无法分拆或当期无业务。对历史期优先使用生成时日志与策略。
4. 其他出入库和生产的凭证入口分别为 `scripts/extract_other_stock_vouchers.py`、`scripts/extract_production_vouchers.py`，参数均取当期自然月、会计期间、组织、账簿、输出目录。按 `configs` 的分组、仓型、存货类别和金额字段，取日志子单或账簿购方归集明细，按方向和红字符号重算实际分录。再串联 `period_relations`／`batch_relations`、`push_records`、`voucher_heads`、`voucher_lines`、`voucher_dimensions`。逐行匹配金额、科目、借贷方向、核算维度、币别，标记缺行、多行与串项。销售与采购沿对应专项的数据来源回联。

## 单据明细与核算明细

**核心数据**　IMC 中生产类单据的「单据明细」（财务单据）↔「存货收发存明细（参与存货成本核算明细）」，核对 57 完工入库、166 领料出库的数量与发生额逐键一致。本项与生产日志核对分开执行与汇报：FMS 生产日志↔财务单据明细在生产日志专项，本项只做财务单据明细↔参与核算明细，结果不混计。

**必要维度**　核算月、账务时间、核算组织、区域、仓库（166 无仓库）、物料、单据类型。

1. 左侧（IMC 单据明细，即财务单据）与 IMC「存货收发存明细→单据明细」页同源：57 取 `erp_iom.finance_finish_job`，数量 `arrive_num`，金额 `arrive_num × cost_price`，账务时间 `billing_time`；166 取 `erp_iom.finance_take_material` 及子表，数量 `base_unit_apply_num`，金额 `base_unit_apply_num × cost_price`，账务时间取表头 `billing_time`。查询口径对应 `DistrictInventoryCostDetailOrdersMapper.searchDistrictFinishJobStockDetails`／`searchDistrictTakeMaterialStockDetails`：仓库限 `oms_product.warehouse` 中 `accounting_organization=2` 且 district 属核算区域的仓库，排除样品货主（`sample.owner.code`，默认 `OW018`）。

2. 右侧（参与存货成本核算明细）取 `erp_cost.district_inventory_cost_details`：`accounting_organization=2`、`calculation_month=目标月`，`order_type=57` 取 `income_num`／`income_amount`，`order_type=166` 取 `delivery_num`／`delivery_amount`。自然月与会计期间分别确认，`billing_time` 与 `calculation_month` 按同月对齐。

3. 粒度与键：57 按 区域＋仓库＋物料；166 按 区域＋物料（核算行 `warehouse_code` 为空，单据侧先按区域下仓库范围汇总到区域）。区域由仓库主数据 district 映射。数量取基本单位；发生额按分一致，差额小于 0.01 记一致并保留尾差展示。

4. 差异分类：一致／数量差／金额差／单据有核算无／核算有单据无。单据有核算无先查物料 `cost_price` 是否为空或 0（未定价未参与核算），再查区域核算覆盖；金额差查单价来源（工厂生产价／区域领用价）与舍入；核算有单据无追溯调整单、跨期或重复入账。57 完工成本未回写期间，两侧发生额同为 0，如实展示并注明。

5. 取数参考（只读，参数化账期）：

```sql
-- 右：参与核算明细（57 入库腿 / 166 出库腿）
SELECT order_type, district, warehouse_code, goods_code,
       SUM(income_num) income_qty, SUM(income_amount) income_amt,
       SUM(delivery_num) delivery_qty, SUM(delivery_amount) delivery_amt
FROM erp_cost.district_inventory_cost_details
WHERE accounting_organization=2 AND calculation_month=%s AND order_type IN (57,166)
GROUP BY order_type, district, warehouse_code, goods_code;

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

7. 输出（独立成节）：工作簿与汇报单独成节/成页，不与生产日志核对混计；57、166 各一行汇总（单据数量、核算数量、数量差；单据发生额、核算发生额、金额差；差异键/物料数），差异明细按区域、物料（57 含仓库）列出。IMC 数字仅在本节结论内列示。只读核对，使用本地 `erp-mysql` 配置（见 [工作区与运行方式](workspace.md)），先核两边总量，再按键定位差异，不修改任何数据。

   运行入口：

   ```bash
   python scripts/reconcile_inventory_detail.py --fetch --month YYYY-MM --out ./inventory-detail-YYYY-MM [--stamp YYYYMMDD]
   ```

   已有离线结果或汇总 JSON 时用 `python scripts/reconcile_inventory_detail.py --analysis <summary.json或取数JSON> --out <目录> [--month YYYY-MM] [--stamp YYYYMMDD]` 重放。脚本自动生成 5 页签工作簿 `YYYY年M月_产销核算_存货核算明细核对_<日期>.xlsx`、`核对报告.md`、`钉钉回复.txt`，并保留 `summary.json`、`diff_details.csv`、`zero_price_keys.json`。
