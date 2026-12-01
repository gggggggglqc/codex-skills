---
name: data-warehouse-diagnosis
description: 只读定位数仓报表差异和缺数根因；用于 V1/V2 不一致、零成本、店铺缺失、回刷未生效与血缘排查，给出证据链和复验条件。
metadata:
  version: "1.1.0"
  contract-version: "1.1.0"
---

# 数据排查与应用诊断 Agent（A5）

按[资产定位说明](../data-warehouse-collaboration/references/asset-root.md)解析唯一资产根 `ASSET_ROOT`。本 Skill 绑定套件契约 **1.1.0**；先读取 `ASSET_ROOT/agents/agent-contracts.md` 和 `ASSET_ROOT/governance/open-items.md`，再读下列角色契约、模板与本次涉及的资产。权限、交接和统一输出字段以共享契约为准，不自行扩展生产权限。

读取 `agents/data-diagnosis-agent.md`、`templates/data-diagnosis-report.md`、目标应用及有关 DWS/DWD/ODS/DIM 资产、代码基线与已确认规则，路径相对 `ASSET_ROOT`。

先确定资产、日期、共同维度与异常现象，再做有限范围的只读查询。按“应用 → DWS → DWD → ODS → 维表/业务事实 → 应用代码/离线 ETL/调度”定位首次差异层；从相关分支下钻，不要求遍历所有层。已有证据足以回答问题或下一层证据不可得时停止扩大范围。

区分已证实根因、可能原因和证据缺口；DAS 不覆盖离线 ETL 时明确边界，不能由结果异常推断任务或代码缺陷。领域 Skill 的公式与刷新规则须对照目标业务版本。

报告列问题范围、逐层对比、证据锚点、根因状态、修复建议及复验 SQL/条件。诊断结论与修复/复验状态分开：根因确认不等于问题解决。口径缺口交 A1/A2，运行质量复验交 A4，实现修改建议交研发；不自行改变业务确认或发布状态。
