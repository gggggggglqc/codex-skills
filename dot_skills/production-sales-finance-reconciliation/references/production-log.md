# 生产日志核对

**核心数据**　完工及领料的业务／财务明细与 IMC、FMS 日志和凭证。单独核 FMS 委外加工费与财务委外加工明细。另核完工减领料及人工、制造、委外费用。

**必要维度**　账务日期、工厂／仓库、原单号、来源明细 ID、物料、单位、日志分组。IMC 领料按可比的区域物料粒度复核。

1. P01 取 801 普通完工及 804 委外完工，P02 取 802 倒冲。803、805 按实际范围及有效策略判断。先验证目标期 FMS 使用业务单还是财务单，依据实际期间来源执行。
2. 财务完工用 `finance_finish_job.arrive_num × cost_price`，按财务完工 ID。财务领料用子行 `base_unit_apply_num × cost_price`，按行 ID 去重，账务时间取财务领料头。只允许按财务行唯一关联。物料档案按工厂＋物料关联并验证有效行。共同业务对齐单据和物料，再追溯财务展开半成品的收发量及工厂生产价／区域领用价。
3. 明细级检查正数量但零价、漏回写、公司单价为空。公司单价缺失按已确认分组规则判定。核对应有效凭证字段、合并流水和科目。804 委外完工执行下方加工费核对。投入和完工差异按对应费用期间核算。
4. 可复用 `scripts/reconcile_oct2026_fms_imc_documents.py`、`outputs/factory_month_end_202610/production_voucher/`。已知切换需求与单日实测在 `docs/工厂生产日志切换财务单据_需求评审稿.md` 和 `outputs/production_source_prd_20261119/2026-10-12_生产日志财务切换试算.md`。按试算结果验证异常覆盖。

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
3. 复用 `outputs/factory_month_end_202610/purchase_outsource/` 的取数与 CG04 配对结果。旧提取只覆盖含税含运，核 807 时追加财务明细的 `outsourcing_not_tax_freight_price`、`outsourcing_not_tax_freight_cost` 和 FMS 子单的 `outsourcing_not_tax_freight_price`，沿同一配对核对。若继续核凭证，另用有效策略复算，并保留凭证端自身差额。
