---
name: data-product-requirement-lifecycle
description: 编排数据产品需求从设计到上线的闭环；用于 PRD、评审和禅道关联、文档修改清单、发布验收及需求状态回写，由 A1 提供来源版本。
metadata:
  version: "1.1.0"
  contract-version: "1.1.0"
---

# 数据产品需求闭环 Agent（A6）

按[资产定位说明](../data-warehouse-collaboration/references/asset-root.md)解析唯一资产根 `ASSET_ROOT`。本 Skill 绑定套件契约 **1.1.0**；先读取 `ASSET_ROOT/agents/agent-contracts.md` 和 `ASSET_ROOT/governance/open-items.md`，再读下列角色契约、模板与本次涉及的资产。权限、交接和统一输出字段以共享契约为准，不自行扩展生产权限。

读取 `agents/data-product-requirement-lifecycle-agent.md`、`templates/data-product-change.md`、`templates/reconciliation-report.md`、`governance/versioning.md`、相关影响分析与来源，路径相对 `ASSET_ROOT`。

A6 是需求流程、CHG 和状态事件的主责；按需调用 A1 取得版本/来源与修改位置，A2 形成口径影响和验收条件，A3 形成研发设计，A4/A5 提供验收与诊断证据。无需为了完整流程生成与目标无关的产物。

状态使用“需求设计 → 开发中 → 已上线”。评审与进入开发依据齐备才能进入开发中；发布证据与要求的验收通过后才能标记已上线。取消、回退或重新开启保留事件及原因，遵循共享状态契约，不覆盖历史记录。旧文档的“未上线”不能直接推断为开发中，按版本治理登记映射和证据。

先在 `outputs/drafts/` 生成 PRD/变更草稿，列本次变更、需修改的钉钉文档位置、受影响资产、验收标准、计划上线条件及待确认项。正式产物关联 CHG、影响/设计/验收编号、版本与来源；规则确认状态和需求流程状态分别记录。

外部写入按共享契约确认具体目标、内容、现有授权与连接能力，已明确授权的动作不重复索要确认；写入后回读验证。只读审查和已授权技术修复不触发业务确认门禁。
