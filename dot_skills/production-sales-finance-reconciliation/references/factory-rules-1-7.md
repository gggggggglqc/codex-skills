# 工厂财务 1–7 项核对

**必要维度**　业务日期、成本月、工厂、关联单据／明细、物料、基本单位。

| 规则 | 核对数据 |
|---|---|
| 1 | IOM 完工入库数量 ↔ MES 报工对应入库数量 |
| 2 | 完工数量 ↔ 实际成本还原主表 `produce_cost_detail.finish_num` |
| 3 | 完工数量 ↔ 生产成本管理 `produce_cost.produce_num` |
| 4 | 完工数量×成本价 ↔ 实际成本还原主表 `produce_cost_detail.total_cost` |
| 5 | 完工数量×成本价 ↔ 生产成本管理 `produce_cost.actual_produce_amount` |
| 6 | 实际成本还原的委外费 ↔ 财务外部委外未税含运加工费 |
| 7 | IOM 领料出库实发数量 ↔ MES 倒冲领料基本单位申请数量 |

复用已安装的 `factory-finance-rules-1-7` 技能的 `references/check-rules.md` 和规则 1、3、5、6、7 的适用脚本。按规则传当期日期、核算月、只读配置路径和新输出路径。规则 1 按关联明细调整报工量。规则 6 取实际成本还原根节点 `outside_cost` 和外部往来（类型 2）有效加工费。规则 7 按基本单位比较。

## 规则 2、4 取数

实际成本还原页面调用 `produceCostDetail/searchRootProduceCostDetailPage`，对应 `erp_cost.produce_cost_detail` 中 `parent_id = 'root'` 的主表行。规则 2 汇总 `finish_num`，规则 4 汇总 `total_cost`。按 `calc_month` 和目标工厂、仓库、物料范围取数，保留业务范围内主产品和副产品根行。检查根行唯一键 `cost_detail_id` 和计算状态。已计算样本按共同维度汇总，非成功行列计算状态及影响范围。生产总成本直接取 `total_cost`，显示单价乘数量用于解释舍入。

旧 `check_rule2_db.py`、`check_rule4_db.py` 的完工业务侧取数可用于历史期。实际成本还原侧按下列查询模板重取。按工厂／仓库／物料先汇总，按双方可比维度匹配，保留两侧行数及单边缺行。数量按基本单位核，金额保留原精度和分位结果。

```sql
SELECT factory_code, warehouse_code, material_code, status,
       COUNT(*) AS root_rows, SUM(finish_num) AS finish_qty, SUM(total_cost) AS total_cost
FROM erp_cost.produce_cost_detail
WHERE calc_month = %s AND parent_id = 'root'
GROUP BY factory_code, warehouse_code, material_code, status;
```

## 新生产日志上线后的完工数量

依据已确认的上线生效日及目标账期日志来源切换规则 2、3 的完工数量侧。按财务完工账务时间取 `erp_iom.finance_finish_job.billing_time`，按 `finance_finish_job_id` 唯一归集 `arrive_num`，覆盖对应的主产品、副产品及财务展开中间品。分别与实际成本还原根行 `finish_num`、生产成本管理 `produce_num` 核对。复用规则 3 脚本时取其中的生产成本管理数据，完工数量侧按新口径取数。在工厂、仓库、物料、基本单位的共同范围内比较，按来源映射区分财务展开行和归集遗漏。切换月按生效日前后核实源行归属，月度成本结果仅在双方覆盖相同成本月时比较。历史账期按当时来源复核。
