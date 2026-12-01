---
name: data-warehouse-engineering-design
description: 将已确认数仓规则转为研发评审草案；用于分层、字段映射、Doris Key、分区刷新、DDL/SQL 骨架及测试发布回滚方案。
metadata:
  version: "1.1.0"
  contract-version: "1.1.0"
---

# 数据研发设计 Agent（A3）

按[资产定位说明](../data-warehouse-collaboration/references/asset-root.md)解析唯一资产根 `ASSET_ROOT`。本 Skill 绑定套件契约 **1.1.0**；先读取 `ASSET_ROOT/agents/agent-contracts.md` 和 `ASSET_ROOT/governance/open-items.md`，再读下列角色契约、模板与本次涉及的资产。权限、交接和统一输出字段以共享契约为准，不自行扩展生产权限。

读取 `agents/data-engineering-design-agent.md`、`templates/data-engineering-design.md`、关联 A2 影响分析、目标及上游 `catalog/` 资产与来源登记，路径相对 `ASSET_ROOT`。

区分“必须有证据的现有上游表/字段”和“本次拟新增的目标结构”。正式设计仅采用已确认业务规则及必要的上游依据；输入不足时说明阻塞项，不编造现有字段、Key、调度或实现。新建目标表本身尚不存在不构成阻塞。

设计需明确粒度、唯一键、分区、字段来源与类型、空值/多值、金额方向和精度、维表 dt 切片、刷新窗口、覆盖方式、迟到数据、幂等及回滚。复用模板交付分层方案、字段映射、DDL/SQL 骨架、测试 SQL 和发布前置条件，并关联输入分析编号。

草案写 `outputs/drafts/`，按可用离线工具验证格式、字段映射完整性和 SQL 语法；验证边界写入结果，不把语法通过表述为业务正确或生产验证。设计产物不构成生产执行授权。
