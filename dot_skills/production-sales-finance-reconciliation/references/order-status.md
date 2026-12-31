# 月底订单状态核对

用本包的 [query_supply_chain_status.py](../scripts/query_supply_chain_status.py) 查询 ERP 和 WMS。连接及依赖见[运行说明](workspace.md)。从技能包根目录执行，`--output` 指向一个新目录。运行后同时生成工作簿、`核对报告.md` 与 `钉钉回复.txt`，可用 `--stamp YYYYMMDD` 固定日期戳。

```bash
python scripts/query_supply_chain_status.py --month 2026-11 --output ./results/orders-2026-11
python scripts/query_supply_chain_status.py --month 2026-11 --sql-only --output ./results/orders-2026-11-sql
```

`--explain` 记录查询计划。`--no-excel` 只保留 CSV、SQL 和汇总。每次运行根据 ERP 仓库及工厂档案核验范围。默认范围如下，需要调整时可重复传 `--warehouse 编码` 和 `--factory 编码`，分别覆盖该项的默认范围。

| 物料仓 | 仓库编码 | 对应工厂 | 工厂编码 |
|---|---|---|---|
| 兴平佳赏物料仓 | WH0468 | 兴平佳一工厂 | GC0114 |
| 兴平佳二物料仓 | WH0469 | 兴平佳二工厂 | GC0115 |
| 兴平佳三物料仓 | WH0470 | 兴平佳三工厂 | GC0116 |
| 兴平佳四物料仓 | WH0495 | 兴平佳四工厂 | GC0117 |

## 查询条件

第 1–9 项按运行时数据库状态取数，第 10 项按发货月份取数。历史月末的状态以当时快照或可重建状态的流水为准。

| 项 | 数据范围 |
|---|---|
| 1 其他入库 | `erp_iom.stock_order` 按仓库，`in_out_type = 1`，`order_type IN (1,2,3,7,8,9,10,11,19,20)`，`status <> 3`。 |
| 2 其他出库 | 同表按仓库，`in_out_type = 2`，`order_type IN (1,3,12,13,14,15,16,17)`，`status <> 3`。 |
| 3 调拨 | `erp_iom.allocation` 分源仓、目标仓查询，审核页状态范围 `(1,2,3,4,5,6,7,8,10,11,12,13)` 中取 `status <> 8`。整项汇总按调拨单号去重。 |
| 4 采购入库 | `wms_stock.inbound_order` 按收货仓，`order_status <> 30`。 |
| 5 采购退货 | `srm_ops.refund_order` 按仓库，`refund_status IN (20,30)`。 |
| 6 报损 | `wms_work.loss_report_order` 取 `order_status = 10`，关联报损明细在指定仓且 `loss_report_status IN (20,30)`。 |
| 7 报残 | `wms_work.stock_report_disability` 按仓库，`order_status <> 20`。 |
| 8 倒冲领料 | `mes_aps.take_material_order` 按工厂，`take_status <> 20 AND push_status <> 30`。另外在汇总中列 OR 条件参考记录数。 |
| 9 物料仓成品库存 | `wms_work.stock` 按仓库，`status = 1`，商品编码包含 `1000-`。列正、零、负库存及可用数量。 |
| 10 线下销售代客收货时间 | `mes_order.delivery_order` 按工厂和 `delivery_time` 所在自然月取数，导出 `receive_date` 和发货单状态供复核。 |

每项独立统计命中数、状态分布和代表单号。调拨源仓与目标仓分别出表，同单可能重复。库存按库位批次记录计数。非完成条件可能覆盖取消或撤销，结合状态判定。SQL 状态空值按数据库三值逻辑过滤，空值和未知状态另列为 `NEEDS_REVIEW`。

结果包括 `summary.json`、`核查汇总.md`、各项 CSV、状态分组验证 JSON 和可选 Excel。Markdown 汇总和 Excel 首页标明技能版本。
