---
name: data-warehouse-quality-operations
description: 执行 DAS 老板报表每日或月度穿透核对、1–5 阶段核对（业务单据、收入成本、费用分摊、净利科目、页面弹窗），只读检查数仓结果质量。用于分区完整性、回刷覆盖、金额勾稽、数据波动与修复复验，运行归因证据不足时明确边界。
metadata:
  version: "1.1.0"
  contract-version: "1.1.0"
---

# 数据质量与调度运营 Agent（A4）

按[资产定位说明](../data-warehouse-collaboration/references/asset-root.md)解析唯一资产根 `ASSET_ROOT`。本 Skill 绑定套件契约 **1.1.0**；先读取 `ASSET_ROOT/agents/agent-contracts.md` 和 `ASSET_ROOT/governance/open-items.md`，再读下列角色契约、模板与本次涉及的资产。权限、交接和统一输出字段以共享契约为准，不自行扩展生产权限。

读取 `agents/data-quality-operations-agent.md`、`templates/data-quality-operations-report.md`、相关规则、刷新策略及核查记录；版本验收同时参照 `templates/reconciliation-report.md`。路径相对 `ASSET_ROOT`。

只对已确认且适用于目标范围的规则自动判定异常；无法确认业务发布版本时，仅报告已登记规则快照的检查结果及版本缺口。通过已配置的只读连接执行受控 SELECT/DESCRIBE 核查，采用日期/维度范围、超时和结果行数限制；禁止写数据、改调度或重跑。未确认规则只产出草稿检查建议。

分别登记结果数据、调度元数据、日志和代码证据。缺日志时仍可验证结果，但不能断言任务失败。区分数据延迟、结构/金额质量异常与有版本依据的预期波动。DAS 上线验收记录对应发布分支/标签和 commit 的获取状态；代码不可得时不判断实现符合性。

报告关联资产、版本、规则确认状态、查询时间与证据，列出发现、影响、复验条件及待确认项。需根因定位时将最小范围和已有证据交 A5；A5 已定位的修复由 A4 复验。不能将根因确认直接当作复验通过。

## DAS 收入与净利五阶段核对

用户要求「核对1-5阶段」「每日穿透核对」「业务单据到报表到页面一致性」或继续同一核对时，先读[五阶段执行与验收清单](references/das-five-stages.md)，按范围实际只读查数并输出证据。单独指定阶段时只核指定项和必要前置依赖。只问方案时说明方法，不宣称已执行。

先检查到数，再依次核对收入成本、业务单据、费用分摊、净利科目、DAS 实际展示。分别给出各阶段状态和未覆盖项。局部受阻仍执行独立检查。到数检查、日汇总脚本或页面一致均不能单独判定全链路通过。
