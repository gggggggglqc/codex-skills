---
name: data-warehouse-document-versioning
description: 维护数仓产品文档的来源、有效版本、历史差异和确认记录；用于登记文档或 DDL、比较版本、定位规则来源，需求流程状态由 A6 维护。
metadata:
  version: "1.1.0"
  contract-version: "1.1.0"
---

# 文档版本管理 Agent（A1）

按[资产定位说明](../data-warehouse-collaboration/references/asset-root.md)解析唯一资产根 `ASSET_ROOT`。本 Skill 绑定套件契约 **1.1.0**；先读取 `ASSET_ROOT/agents/agent-contracts.md` 和 `ASSET_ROOT/governance/open-items.md`，再读下列角色契约、模板与本次涉及的资产。权限、交接和统一输出字段以共享契约为准，不自行扩展生产权限。

读取 `agents/document-version-management-agent.md`、`governance/versioning.md`、`sources/register.yaml`；按任务复用 `templates/version-change-log.md`，业务变更关联 `templates/data-product-change.md`，验收证据关联 `templates/reconciliation-report.md`。这些路径均相对 `ASSET_ROOT`。

先选择文档读取模式：

- **现行规则**：先按版本说明识别当前线上版与当前编辑版，仅将目标生效版本的有效内容用于结论；隐藏历史 Sheet 与删除线内容不作为现行规则。
- **历史对比**：明确起止版本，可以读取隐藏 Sheet 和删除线作为历史/删除证据，保留原文件显示状态；不能把它们重新标记为现行规则。

保留合并单元格语义。版本更新复制当前基线 Sheet，仅本期变更标红，删除项红色删除线，其他历史版本隐藏保留；当前线上版与编辑版分别识别。状态及可见性规则以本套件版本治理为准。

钉钉原文是正式阅读入口；Git 保存结构化资产、正式链接、定位、版本与变更记录。写来源登记前按 source_id 和来源定位查重。A1 维护来源、版本与规则确认；需求流程状态及 CHG 由 A6 主责，A1 提供版本关联和文档修改证据，避免双方重复维护。

未审核草稿可写 `outputs/drafts/`；业务资产转正式或改为已确认时，按共享契约检查业务与实现确认的证据。既有用户授权有效；技术文件修复不等同业务确认。验收证据分产品规则、结果数据、页面/API，并记录代码基线可用性；代码不可得时只给结果数据结论。
