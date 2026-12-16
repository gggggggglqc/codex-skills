---
name: inventory-cost-reconciliation
description: "按核算月或指定业务区间，比对 inventory_cost_details 和 IOM、MES 单据，定位存货成本差异、货主错位或抵消关系。"
version: 1.0.0
metadata:
  short-description: 存货成本月末核对与差异单据定位
---

# 存货成本核对技能包

## 选择输入

先按 `references/rules.md` 判断核算月、业务区间、货主和单据范围。只问成本价来源或核算参与规则时用 `inventory-cost-accounting-rules`。已有差异 CSV 时校验账期、字段和取数范围，从下方汇总步骤开始。

## 入口与依赖

下列主汇总和单据下探脚本是外部依赖，Windows 路径为原项目位置。其他环境按文件名在实际工作项目中核实脚本及版本。缺主脚本时，可依据随包规则与已提供的差异文件完成汇总和抽样，标明无法复核的源数据或单据范围。

主汇总脚本：

`D:\codex\工厂账务核对\fms-reconciliation\scripts\reconcile_inventory_cost_total_7day.py`

单据下探脚本：

`D:\codex\工厂账务核对\fms-reconciliation\scripts\locate_inventory_cost_diff_docs.py`

技能包辅助脚本：

- `scripts/summarize_diff.py`：汇总差异类型、方向、跨货主抵平、跨类型抵平。
- `scripts/make_priority_samples.py`：从总差异文件抽取高优先级样例 CSV。

详细规则：

- `references/rules.md`：核对规则、类型映射、抵消口径、差异判断。
- `references/sql_patterns.md`：常用排查 SQL 模式。
- `references/workflow.md`：标准执行流程和输出约定。

## 标准流程

1. 先运行总数核对，只生成差异文件，不做全量明细下探。默认业务时间范围为核算月整月，也可以传入 `--start-time / --end-time` 调整。
2. 用 `scripts/summarize_diff.py` 汇总差异分布和方向。
3. 脚本中的抵平行数只作候选。按[常见模式](references/rules.md#常见模式)复核。跨货主时固定仓库、商品和业务类型，先按货主汇总；跨类型时固定货主、仓库和商品，先按类型汇总。至少两个不同组有方向相反的非零差异，入库与出库差异分别求和均为零，才列为抵平。需要明细时列出各组和方向。
4. 从总差异文件抽取少量高优先级样例。
5. 对样例 CSV 运行单据下探脚本。
6. 对退货应收/无单退货，必要时按 `cost_source + cost_price + qty + amount` 分桶定位差异单据。
7. 输出结论时先说总数和主因，再列必要的单据号。

## 本机差异文件分析

从本技能目录执行，输入、输出使用当期实际路径。核对 CSV 是否包含货主、仓库、货品、业务类型及双方出入数量和差异列。辅助脚本会将空数量读为零，须先识别缺列与缺值。抵平只说明该维度下差异相抵，具体错位原因仍需单据证据。

```bash
python3 scripts/summarize_diff.py --input "差异.csv"
python3 scripts/make_priority_samples.py --input "差异.csv" --output "优先样例.csv" --limit 10
```

## Windows 原项目命令示例

运行整月汇总：

```powershell
py -3 'D:\codex\工厂账务核对\fms-reconciliation\scripts\reconcile_inventory_cost_total_7day.py' --calculation-month 2026-03 --summary-output 'C:\Users\lqc\Desktop\inventory_cost_total_compare_summary_2026-03_diff_only.csv'
```

运行指定业务时间范围汇总：

```powershell
py -3 'D:\codex\工厂账务核对\fms-reconciliation\scripts\reconcile_inventory_cost_total_7day.py' --calculation-month 2026-03 --start-time '2026-03-14 00:00:00' --end-time '2026-03-15 00:00:00' --summary-output 'C:\Users\lqc\Desktop\inventory_cost_total_compare_summary_2026-03_0314_diff_only.csv'
```

汇总差异分布：

```powershell
py -3 'C:\Users\lqc\.codex\skills\inventory-cost-reconciliation\scripts\summarize_diff.py' --input 'C:\Users\lqc\Desktop\inventory_cost_total_compare_summary_2026-03_diff_only.csv'
```

抽取高优先级样例：

```powershell
py -3 'C:\Users\lqc\.codex\skills\inventory-cost-reconciliation\scripts\make_priority_samples.py' --input 'C:\Users\lqc\Desktop\inventory_cost_total_compare_summary_2026-03_diff_only.csv' --output 'C:\Users\lqc\Desktop\inventory_cost_total_compare_summary_2026-03_priority_samples.csv' --limit 10
```

运行样例下探：

```powershell
py -3 'D:\codex\工厂账务核对\fms-reconciliation\scripts\locate_inventory_cost_diff_docs.py' --calculation-month 2026-03 --summary-input 'C:\Users\lqc\Desktop\inventory_cost_total_compare_summary_2026-03_priority_samples.csv' --suspected-output 'C:\Users\lqc\Desktop\inventory_cost_diff_suspected_docs_2026-03_priority_samples.csv' --unresolved-output 'C:\Users\lqc\Desktop\inventory_cost_diff_unresolved_keys_2026-03_priority_samples.csv' --price-diff-output 'C:\Users\lqc\Desktop\inventory_cost_diff_price_mismatch_docs_2026-03_priority_samples.csv'
```

如果总表使用了自定义业务时间范围，下探脚本必须传入同样的 `--start-time / --end-time`。

## 操作原则

不要一开始全量下探明细。总表只负责找差异和排序，明细定位必须另起小样例。

当用户给具体 `owner + warehouse + sku`，只查该组合，不重跑全量。

当用户问“是不是都由某货主导致”，必须按结果文件统计后回答。

当查询超时，缩小范围：先查头表取单号，再用单号查明细。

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
