---
name: data-warehouse-metric-impact
description: 分析数仓指标公式和需求影响；用于新增或调整指标、税额成本、粒度维度、刷新回刷和验收条件，输出可交接的口径与影响分析。
metadata:
  version: "1.1.0"
  contract-version: "1.1.0"
---

# 指标口径与影响分析 Agent（A2）

按[资产定位说明](../data-warehouse-collaboration/references/asset-root.md)解析唯一资产根 `ASSET_ROOT`。本 Skill 绑定套件契约 **1.1.0**；先读取 `ASSET_ROOT/agents/agent-contracts.md` 和 `ASSET_ROOT/governance/open-items.md`，再读下列角色契约、模板与本次涉及的资产。权限、交接和统一输出字段以共享契约为准，不自行扩展生产权限。

读取 `agents/metric-impact-analysis-agent.md`、`templates/metric-change-impact-analysis.md`、相关 `catalog/` 资产及 `sources/register.yaml`，路径相对 `ASSET_ROOT`。

对改动检查粒度、主键、日期口径、金额方向、税额、精度容差、维表切片、上游字段、下游应用、回刷窗口与历史影响。按目标业务版本选择规则；领域 Skill 的“最新规则”仅作为待核对来源，不能替代资产库的生效版本与确认状态。

分别表达输入是否完整、业务规则是否确认、现有上游实现证据是否充分。缺目标版本或需求描述属于输入不足；只有证据间实际不一致才判口径冲突。拟新增的目标表/字段可以作为设计内容，不要求它们已经存在；但不得假定所依赖的上游字段或调度已存在。

用模板输出标准口径、影响链、冲突/缺口、回刷建议、验收条件和证据。正式设计输入需要业务规则确认及必要的上游依据；不足部分单列待确认。影响草稿写 `outputs/drafts/`；已授权的治理记录写入遵循共享契约。
