---
name: data-warehouse-collaboration
description: 数仓与数据应用协作入口；识别文档治理、指标评审、研发设计、质量核查、数据排查或需求闭环任务，选择主责角色并形成可追溯交付。
metadata:
  version: "1.1.0"
  contract-version: "1.1.0"
---

# 数仓 Agent 协作入口

按[资产定位说明](../data-warehouse-collaboration/references/asset-root.md)解析唯一资产根 `ASSET_ROOT`。本 Skill 绑定套件契约 **1.1.0**；先读取 `ASSET_ROOT/agents/agent-contracts.md` 和 `ASSET_ROOT/governance/open-items.md`，再读下列角色契约、模板与本次涉及的资产。权限、交接和统一输出字段以共享契约为准，不自行扩展生产权限。

读取 `ASSET_ROOT/agents/product-design.md` 的角色边界，按用户目标指定一个主责 Agent，仅调用完成该目标所需的依赖。复合需求由主责整合产物；无需每个请求都先经过 A2，同一资产不并行写入。

| 用户目标 | 主责 Skill | 按需依赖 |
|---|---|---|
| 登记来源、版本差异、文档解析与规则版本 | `data-warehouse-document-versioning`（A1） | 口径争议交 A2 |
| 指标公式、变更影响、验收口径 | `data-warehouse-metric-impact`（A2） | 来源补齐交 A1 |
| 已确认规则的分层、DDL/SQL 草案、刷新设计 | `data-warehouse-engineering-design`（A3） | 缺业务确认交 A2 |
| 巡检、分区、勾稽、回刷结果与复验 | `data-warehouse-quality-operations`（A4） | 异常归因交 A5 |
| 报表差异、缺数、零成本、血缘定位 | `data-warehouse-diagnosis`（A5） | 口径问题交 A2；修复复验交 A4 |
| PRD、需求评审、禅道关联、发布验收与状态闭环 | `data-product-requirement-lifecycle`（A6） | 版本来源交 A1；指标评审交 A2；验收交 A4/A5 |

调用后读取该角色契约及对应模板。技术审计、技能修复或工具维护由本入口直接组织，只引入相关角色；用户已授权的技术修复可执行，不把它误当业务规则确认或重复请求授权。

旧“数据核对 Agent”是兼容入口：常规核查适配 A4，差异归因适配 A5，沿用共享规则和证据，不新建一套独立业务状态。完成时给出主责、已用依赖、结论证据与待确认项；输出遵循共享契约。
