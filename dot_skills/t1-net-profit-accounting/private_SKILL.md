---
name: t1-net-profit-accounting
description: "解释或设计 T+1 净利 V2 核算、EP001–EP036、凭证中表、科目与跨境分摊、供应商兜底、业务上传及 SQL 口径。"
version: 1.0.0
---

# T+1 净利核算

## 规则定位

按目标账期和已确认的生效版本选用[核算规则](references/t1-net-profit-rules.md)的相关章节。未指定历史版时，科目分摊参考“2026科目费用分摊优化”，V2 汇总参考“2025-08跨境收入成本费用分摊”。编码查“费用编码字典”，人工、研发、集团管理、分摊费用的金额和费比查“业务上传临时表”。下方需求动态保留原状态，仅作版本核实线索。

查页面与 T+1 字段对应关系时读[字段逻辑](references/boss-report-t1-field-logic.md)。EP037 或 das-core 具体实现查 `老板报表T1净利` 的对应参考。按月逐层核实科目金额时用 `t1-subject-cost-reconciliation`。

## Workflow

1. Identify the target output.
   - 口径解释: summarize dimensions, source tables, filters, and calculation rules.
   - SQL/ETL implementation: produce source table joins, filters, allocation grain, success/failure handling, and sign rules.
   - 差异排查: check refresh window, date grain, source flag, allocation basis, supplier allocation fallback, upload month fallback, and failure-table reasons.

2. Choose the rule family.
   - 凭证科目: use `doris_dws_voucher_subject_mid`; voucher, voucher_detail, accounting_dimension, cost_gather_strategy, and subject are core.
   - 科目费用分摊: use `dp_dws.doris_dws_finance_cost_sbjct` and `dp_dws.doris_dws_finance_cost_sbjct_failure`.
   - 净利汇总: use `doris_app_net_profit_check_report_v2`.
   - 业务上传: use the temporary upload table rules; blank uploads become 0 in the net profit table.
   - 字段逻辑总览: use `references/boss-report-t1-field-logic.md` for 老板报表页面字段、T+1 净利字段、EP 编码、税后净利、上传规则和排查清单.

3. Apply the common allocation hierarchy.
   - SKU income/cost/volume is allocated to suppliers by `dp_dws.doris_dws_srm_purchase_num_percentage_mid`.
   - If supplier purchase percentage is missing, fall back to the supplier from the order/index source, defaulting to the first supplier; skip defective supplier `G100197` when choosing the first supplier.
   - For account-subject expenses, use `cost_share_method`: `0` income, `1` cost, `2` shipped volume.
   - Treat income-side expense ownership as positive and cost/expense-side ownership as negative when building net profit amount rows.

4. Apply date and refresh rules.
   - Voucher subject middle table refreshes the recent 45 days.
   - Non-amortized account-subject expenses follow the recent 45-day update/delete window.
   - Amortized or monthly backfill data is processed separately for the prior month, historically on the 8th; later versions mention the 5th and 7th for some backfills.
   - Net profit V2 normally backfills the prior month on the 8th unless a specific version states otherwise.

5. Validate edge cases before concluding.
   - Domestic vs cross-border filters.
   - `佳帮手分销旗舰店XX【业务公共】`, `班牛`, and `产销事业群` exclusions.
   - Tmall Supermarket special handling.
   - Upload amount vs fee-ratio priority.
   - Negative income sign handling.
   - Failure-table path when no allocation basis can be found.

## Source Notes

This skill was created from `C:\Users\lqc\Downloads\T+1净利核算表.xlsx`, excluding only a literal `sheet1` if present.

If a future workbook version is provided, update the reference file first, then keep this `SKILL.md` focused on routing and workflow rather than copying every row into the main skill body.

## T+1 需求快照（2026-06）

来源：[T+1需求登记表](https://alidocs.dingtalk.com/i/nodes/QOG9lyrgJP3PAm3kubkrwd0nVzN67Mw4)

| 日期 | 提出人 | 需求 | 状态 |
|---|---|---|---|
| 2026-06-18 | 冯小锋 | 所得税计算逻辑修改 | 已沟通 |
| 2026-04-24 | 吴泽祥 | T+1达人增加7日环比和月完成率，导入业务目标 | 待定 |
| 2026-04-20 | 冯小锋 | 凭证状态已审核+已过账都要取数 | 待定 |
| 2026-04-16 | 吴泽祥 | 补发订单成本归属达人 | 待定 |
| 2026-04-13 | 财务和业务 | 财年净利包含3.31数据 | 开发中 |
| 2026-04-10 | 内控组 | 部门增加可发天数，一元人力改成人力成本占比 | 需求梳理中 |
| 2026-04-01 | 老板 | 净利换成税后净利（不含税收入/成本/费用） | 开发中 |
| 2026-02-27 | 老板 | 收入用产值，成本用最新存货价/报价 | 待定 |
| 2026-01-21 | 吴泽祥 | 平台链接增加发货量字段 | 开发中 |
| 2025-10-16 | 郭元迎 | 完成口径T+1（收入/成本/科目分摊/净利） | 需求梳理中 |

---

## 版本管理（遵循数仓文档管理规范v1.0）

> 来源：[数仓文档管理规范v1.0](https://alidocs.dingtalk.com/i/nodes/QOG9lyrgJP3PAm3kuvy0z6E3VzN67Mw4)

### 版本说明

| 版本号 | 版本内容 | 上线状态 | 上线时间 | 维护人 | 备注 |
|--------|----------|----------|----------|--------|------|
| V1.0.0 | 初始版本，录入核心规则与核对流程 | 已上线 | 2026-07-06 | QoderWork | 按数仓文档管理规范v1.0补充版本管理章节 |

### 版本更新规则

1. **版本号**：与禅道版本号保持一致（如 V1.0.0、V1.1.0、V2.0.0）
2. **Sheet 命名**：指标说明按"版本号 + 简述"格式（如 `V1.1.0 口径调整`）
3. **变更标识**：本期新增或修改内容使用**红色字体**标识；删除内容使用~~画线~~处理
4. **历史版本**：只隐藏不删除，便于追溯
5. **额外说明**：绑定版本号，格式为 `【V1.x.0 额外说明】`
6. **更新流程**：复制上一版本 → 修改本期内容（标红）→ 更新版本说明 → 检查额外说明 → 隐藏历史版本 → 上线后更新状态
