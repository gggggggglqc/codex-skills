---
name: 老板报表T1净利
description: "追溯老板报表与 T+1 的跨表字段、das-core 实现、Java 税费、Mapper、Apollo、MQ、EP037、部门人力与跨境收入的版本差异。"
version: 1.0.0
---

# 老板报表 & T+1 净利 综合 Skill

用于追溯大屏与 T+1 的字段关系、EP037、部门人力日期、跨境收入和 das-core 实现。Java 税费、产销分支、MQ 与 Apollo 查代码实现，MyBatis 过滤和 EP 映射查 SQL。涉及线上行为时核对适用版本和实现证据。

## 页面口径

回答老板报表指标前，先读[全局页面规则](references/global-rules.md)并结合所问页面确定时间、业态、实时与历史、筛选及汇总方式。同一任务中已核对过相同版本时直接复用。

部门人力成本的取值月份查[部门排行](references/department-rank.md)“人力成本取值月份”。按对应版本核对每个部门的日期上界，字段总览中的“最大日期”缺少这项条件。

## 模块速查路由

按用户问的对象/页面读取对应文档：

| 用户问到 | 读取的文档 |
|---|---|
| **每个页面字段逻辑 / 老板报表和 T+1 净利字段总览 / 指标速查** | [references/boss-report-t1-field-logic.md](./references/boss-report-t1-field-logic.md) |
| 整体页面规则 / 时间口径 / 业态规则 | [references/global-rules.md](./references/global-rules.md) |
| 清仓品大屏 | [references/clearance.md](./references/clearance.md) |
| 货品 / 自研 / 品类 / 外采 / SKU 汇总排行榜 | [references/sku-rank.md](./references/sku-rank.md) |
| 店铺 / 达人 / 天猫京东 / 抖音快手 / 拼多多 店铺排行 | [references/shop-rank.md](./references/shop-rank.md) |
| 部门排行榜（货主合并 / 人力 / 清仓 / SKU） | [references/department-rank.md](./references/department-rank.md) |
| 公司大屏（库存 / 收入 / 预测 / 自研占比） | [references/company-dashboard.md](./references/company-dashboard.md) |
| 供应商大屏（含税含运成本 / 产值 / 采购额） | [references/supplier-dashboard.md](./references/supplier-dashboard.md) |
| 渠道排行榜 / 渠道与店铺平台映射 | [references/channel-rank.md](./references/channel-rank.md) |
| 平台链接（支付 / 退款 / 毛利率 / 推广费） | [references/platform-link.md](./references/platform-link.md) |
| 售后补发商品 / 原子 SKU | [references/after-sales-and-atomic.md](./references/after-sales-and-atomic.md) |
| 旧版含税净利（2026-04 之前） | [references/net-profit-old.md](./references/net-profit-old.md) |
| 新版税后净利（价税分离 2026-04 起） | [references/net-profit-new.md](./references/net-profit-new.md) |
| **T+1 净利核算**（凭证科目 / 费用分摊 / V2 汇总 / EP 编码 / 业务上传 / 跨境分摊 / 差异排查） | [references/t1-net-profit-rules.md](./references/t1-net-profit-rules.md) |
| **das-core 代码实现**（Java 净利引擎公式 / 税费计算 / 科目层级 / Apollo 配置 / 调度流程 / 产销处理） | [references/das-core-implementation.md](./references/das-core-implementation.md) |
| **das-core SQL 查询**（Mapper XML 结构 / SQL 片段 / EP 编码 SQL 映射 / 过滤条件 / 新旧版本对比） | [references/das-core-sql-queries.md](./references/das-core-sql-queries.md) |

---

需要速查时按问题读[核心表与字段](references/table-fields.md)或[公式](references/formulas.md)。查 EP001–EP037 用[费用编码字典](references/expense-codes.md)。T+1 差异排查按[差异排查清单](references/difference-checks.md)逐条核实。口径以对应页面、适用版本和限制条件为准。

## 使用约定

1. 回答指标问题前，**先指明该指标所在的页面**（清仓品 / 排行榜 / 部门 / 公司大屏 / 供应商 / 渠道 / 平台链接 / 净利 / T+1 净利），不同页面下同名指标的库表与限定逻辑可能不同。
2. 引用公式时**带上库表名 + 限定逻辑**（如"限制销售货品""排除班牛平台""仓库功能 in (1,2)"），避免给出残缺答案。
3. 若用户问"实时 / 历史 哪个口径"，直接按 [references/global-rules.md](./references/global-rules.md) 第 4 条与各页面文档区分。
4. 净利相关指标默认走**新版税后净利**逻辑（[net-profit-new.md](./references/net-profit-new.md)），仅当明确询问"老版含税净利"或时间在 2026-04 之前才走 [net-profit-old.md](./references/net-profit-old.md)。
5. T+1 净利的费用分摊细节（分摊层级、兜底逻辑、跨境差异等）统一查 [t1-net-profit-rules.md](./references/t1-net-profit-rules.md)。
6. 涉及具体 SQL 时，必须遵守各页面文档中的费用 / 科目排除清单（subject_code、cost_code 黑名单）。
7. 排查结论区分已证实差异、待核实原因与尚未执行的核查。
8. 涉及 das-core 代码实现细节（如"系统怎么算净利的""SQL 怎么查的""Apollo 配置了什么"）时，先读 [das-core-implementation.md](./references/das-core-implementation.md) 和 [das-core-sql-queries.md](./references/das-core-sql-queries.md)。
9. 产销相关问题需区分三种模式（NeTProfitCalcTaxTypeEnum）：全是产销(PRODUCTION_AND_SALES)、包含产销(PRODUCTION_AND_SALES_EXISTS)、不含产销(IGNORE)，不同模式下税费和所得税计算逻辑不同。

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
