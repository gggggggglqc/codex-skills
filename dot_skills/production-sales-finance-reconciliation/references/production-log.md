# 生产日志核对

**核心数据**　完工及领料的财务明细、FMS 日志和凭证。核对范围只做进销存财务单据（FMS 生产日志）↔ 财务单据明细（完工 `finance_finish_job`、领料 `finance_take_material_detail`）；完工入库单/领料出库单（`finish_job_stock_order`、`take_material_stock_order`）属于 FMS 上游业务单据，IMC 区域核算 57/166 与财务单据覆盖范围不同、不能逐键比对，均不纳入核对、不取数。单独核 FMS 委外加工费与财务委外加工明细。另核完工减领料及人工、制造、委外费用。

**必要维度**　账务日期、工厂／仓库、原单号、来源明细 ID、物料、单位、日志分组。

1. P01 取 801 普通完工及 804 委外完工，P02 取 802 倒冲。2026-12-01 起 FMS 生产日志改由财务单生成：801／804 取自 `finance_finish_job`（按单内 `produce_type` 10→801、20→804），802 取自 `finance_take_material` 及子表。实现上全部领料统一写 802（TAKE_MATERIAL_STOCK）、`take_material_order_type` 强制 BACK_FLUSH，已删除按 `take_material_stock_order.order_type` 5／1 拆分 802／803 的旧分支，切换后不再产生 803（2026-11-25～30 实测 801=872、802=9333、804=6、803=0）。切换前的期间仍按业务单来源核对，先验证目标期实际来源再执行。
2. 财务完工用 `finance_finish_job.arrive_num × cost_price`，按财务完工 ID。财务领料金额按子行 `base_unit_apply_num × cost_price`（与 FMS `production_tax_cost` 同式），按行 ID 去重，账务时间取财务领料头。明细匹配只允许唯一键，不得按模糊组合归并。新来源下 FMS 802 的 `business_code` 为 `finance_take_material_id`，`source_order_id` 为 `take_material_order_id`；子行 `num` 取申请数量（基本单位，等于财务 `base_unit_apply_num`），单价取财务子行 `cost_price`。与财务对数时两边同取申请数量（基本单位）：FMS `num` ↔ 财务 `base_unit_apply_num`。2026-12-02 重建后实测 FMS 802 与财务领料子行逐键一致（39,635 单／142,819 行，2,616 个物料全部相符，数量合计 100,420,959.789710）；金额 FMS `production_tax_cost` 合计 35,189,351.877571，与财务 `base_unit_apply_num × cost_price` 一致。生产单位字段（`pro_unit_apply_num`／`pro_unit_real_num`，合计 104,471,998.437750）不参与本核对，且工作簿与汇报不得以对比行、换算行、换算页、备注等任何形式输出生产单位口径（不得出现 104,471,998.437750、4,051,038.65 或“基本↔生产单位换算”字样）；基本单位≠生产单位的有 16 个物料（差 4,051,038.648040），再按生产单位对比只会形成虚假差异。物料档案按工厂＋物料关联并验证有效行。共同业务对齐单据和物料，再追溯财务展开半成品的收发量及工厂生产价／区域领用价。
3. 完工侧按切换版源码核对字段：`business_code` 取有效入库单号 `COALESCE(NULLIF(stock_order_id,''), main_stock_order_id)`（副产品无完工单号回退主单），`source_order_id` 为报工单号，`billing_time` 取单内最早值；`num = arrive_num`（`defective_arrive_num` 硬编码 0），单位取财务明细 `base_unit_code`；仅工厂仓同步（仓库名含“委外”或工厂仓且已绑定工厂），非工厂仓完工不进日志；金额 `production_tax_cost = num × cost_price`，未税 `production_cost` 按购方集采公司税率、`company_*` 按销方集采公司税率各以 HALF_EVEN 拆分；同一财务单按 `stock_type`（工厂物料存货类别／OEM 前缀）拆成多条 header（同 `business_code` 多个 `record_id`），对账按 business_code＋仓库＋物料聚合。明细表不落财务行 ID（`finance_finish_job_id`／`detail_id` 不存储），明细级只能按 `record_id`＋物料＋数量单价核。
4. 明细级检查正数量但零价、漏回写、公司单价为空。公司单价缺失按已确认分组规则判定。核对应有效凭证字段、合并流水和科目。804 委外完工执行下方加工费核对；切换后 804 的 807／808／810／811 仍由 FMS 按 `finance_finish_job_id` 关联 `outsourcing_order_detail.detail_id` 生成（2026-11-25～30 804 含税含运合计 21,701.50）。投入和完工差异按对应费用期间核算。
5. IMC 区域核算 57／166 与财务明细不在本专项比对：该类核对按[单据明细与核算明细](inventory-balance.md#单据明细与核算明细)（产销核算存货核算明细核对）执行，结果单独汇报，不纳入生产日志核对、不与 FMS／财务差异混计。生产日志核对的汇报输出不得列示任何 IMC 数字或对比行；同样不得列示生产单位口径的对比或换算行。
6. 财务单来源用 `python scripts/reconcile_production_logs.py --fetch --month YYYY-MM --out <目录>`，同时生成工作簿、`核对报告.md` 与 `钉钉回复.txt`（可选 `--stamp YYYYMMDD`）。查单日或区间用 `--start YYYY-MM-DD --end YYYY-MM-DD`，结束日不含。分析同期间已提供的 `fms.json`、`finance_in.json`、`finance_out.json` 时省略 `--fetch`；输入结构见该脚本的查询别名。凭证用 `python scripts/extract_production_vouchers.py --month YYYY-MM --fiscal-period YYYY.MM --org <组织> --book <账簿> --out <目录>`，按策略、合推批次和实际凭证行复核，详见[分组发生额与凭证](inventory-balance.md#分组发生额与凭证)。历史业务单来源按完工单号／领料出库单号、仓库、物料分别关联 IOM 表头和子表，账期取头表账务日期，完工取实际正残数量，领料取基本单位实发数量，各自按同步当时的字段和来源范围与 FMS 比较。

新日志生效后，P01 按财务单有效入库单号＋物料汇总 `arrive_num` 与 FMS 完工日志核对，再复用[财务完工数量核对](factory-rules-1-7.md#新生产日志上线后的完工数量)，同月分别对实际成本还原和生产成本管理。月度成本结果与单日 FMS 明细使用各自可比期间。上线生效以前按当期日志来源执行。

## 委外加工费核对

**核心数据**　FMS 工厂生产业务分组 804 的子单加工费 ↔ ERP 财务外部委外加工明细金额。

**必要维度**　账务期间、完工入库单、财务完工明细 ID、委托方、受委托方、工厂／仓库、物料、基本单位。

| FMS 金额字段 | 财务委外加工明细金额 |
|---|---|
| 807 未税含运 `outsourcing_not_tax_freight_price` | `outsourcing_not_tax_freight_cost` |
| 808 含税含运 `outsourcing_tax_freight_price` | `outsourcing_tax_freight_cost` |
| 810、811 公司未税／含税含运 | 销方集采公司作为委托方时，对该委托方的对应未税／含税总额 |

1. 财务侧联 `erp_cost.outsourcing_order` 和 `outsourcing_order_detail`，取外部往来类型 2。按完工入库单号、委托方和财务完工明细 ID 配对，复核受委托方、物料、数量和单位。807、808 的委托方取 FMS 购方集采公司。财务报价子行的 `detail_id` 对应 `finance_finish_job_id`。FMS 未落来源明细 ID 时，经 IOM 桥接到可比组合，保留同组行数和两侧各自独有的记录。
2. 分别比较 807、808 的明细金额。差异用财务未税／含税含运单价各乘数量定位，再检查委托方匹配、同步时点、计价状态、舍入和重复计费。公司维度在适用时核 810、811。无对应报价、应计价但为零以及没有可比业务分别记录。明细齐全且两种金额各自对齐到分才记为一致。
3. 用 `python scripts/extract_outsourcing.py --month YYYY-MM --out <目录> --fee-only` 取 FMS、财务加工报价与财务完工桥接数据，再用 `python scripts/reconcile_outsourcing.py --month YYYY-MM --extract-dir <目录> --out <新目录> --fee-only` 离线生成 7 页签工作簿、`核对报告.md` 和 `钉钉回复.txt`。由财务完工行追同一委托方报价并按上表核对。若继续核凭证，另用有效策略复算，并保留凭证端差额。
