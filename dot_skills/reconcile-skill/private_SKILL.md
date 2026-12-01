---
name: reconcile-skill
description: 用于执行 FMS 与 IOM 的采购入库、其他入库、其他出库、退货应收、无单退货入库、销售出库核对。当用户提到按时间范围核对、FMS/IOM 对账、排查差异单号、发送核对结果时使用。
---

# 对账技能

本技能用于执行以下六类核对：

1. 采购入库核对
2. 其他入库核对
3. 其他出库核对
4. 退货应收入库单核对
5. 无单退货入库单核对
6. 销售出库核对

技能目录：
`C:\Users\lqc\.codex\skills\reconcile-skill`

Python 路径：
`C:\Users\lqc\AppData\Local\Python\bin\python.exe`

统一入口脚本：
`C:\Users\lqc\.codex\skills\reconcile-skill\scripts\run_reconcile.py`

## 固定规则

### 基本说明：集团核对范围与特殊过滤

六类核对均以集团业务为范围。普通业务与属于集团的工厂、产销业务分别按现有来源表参与核对。FMS 和 IOM 的汇总及单据明细必须使用同一过滤口径。

- **跨境业务**：仓库档案的 `accounting_organization = 3`、`warehouse_use_type = 8`（海外仓），或仓库名称包含“货代中转仓”，对应业务均排除。FMS 日志明确标识 `business_model = 2` 的跨境记录也排除。仓库或组织未知时保留记录并按原有异常规则核查；`warehouse_type = 3` 单独出现时不直接推断业务属于跨境。
- **调拨**：其他入库和其他出库排除 `allocation.allot_type = 1` 的仓内调拨。跨仓调拨需检查本次出入库仓、调拨源仓、目标仓和最终目的仓；任一仓符合上述跨境仓条件，该调拨单在 FMS 和 IOM 两侧均排除。
- **代发仓**：采购入库、其他出入库和销售出库排除 `warehouse_use_type = 2`，但保留白名单 `WH0882, WH0388, WH0390, WH0237, WH0494, WH0979`。退货应收及无单退货不使用代发仓过滤，仍执行集团与跨境范围过滤。
- **GBSA 销售**：普通 `102`、产销 `402` 中，OMS 状态为已发货（`inner_status = 10`）、OMS 和 FMS 出库仓均为空、FMS 实发数量为零且 IOM 无已完成发货单的记录不参与销售出库核对。有仓、有非零实发、数量为空、未确认状态或存在已完成发货单的记录按原规则核查。
- **销售来源路由**：普通销售日志命中的工厂仓或产销组织路由至产销销售日志；仅有空店铺或未匹配组织不能据此判为产销。工厂生产发货、生产发货拒收、生产销退来源 `15、16、17` 不纳入本六类。
- **其他入库**：IOM `order_type = 1` 且原因 `2、6、9` 归采购入库；其他入库排除这些记录。数量取实入正品加实入残品（`actual_num + defective_actual_num`），FMS 取日志明细 `num`。收货数 `arrive_num + arrive_defective_num` 用于排查到货与实入差异。
- **其他出库**：IOM `order_type = 1` 且 `reason = 13` 归采购核对。其他出库 `order_type = 18` 的数量为 `arrive_num + arrive_defective_num - actual_num - defective_actual_num`，其余类型取实出正品加实出残品。
- **来源与数量**：相同单号、商品、方向在普通和产销来源的仓库、单位、数量分布一致时只计一次；分布或归属冲突、数量为空、仓库缺失按来源异常返回。合法零数量保留，负数按原值保留。
- **退货应收未识别分组**：FMS 的 `167` / `436` 可能在创建满 30 天且状态为 `15、20、30` 时按 `actual_qty` 入账。当前 IOM 核对仅取到货状态 `40、50、60、70` 与到货数量；命中未识别分组的单边差异应注明口径差异并单独核实，不能直接认定为缺数。

各类型 IOM 取数范围如下，FMS 分组白名单见对应章节。

| 核对类型 | IOM 单据、状态及特殊条件 | 数量字段 |
|---|---|---|
| 采购入库 | 入库类型为 `5`，或其他入库原因 `2、6、9`；另包含采购退货出库及其他出库原因 `13` | `PRK` 单取收货正品加残品；其他单取实际出入库正品加残品 |
| 其他入库 | 入库类型 `1、2、3、7、8、9、10、11`，其他入库排除原因 `2、6、9` | 实入正品加残品 |
| 其他出库 | 出库类型 `1、3、4、12、14、15、16、18`，其他出库排除原因 `13` | 实出正品加残品；类型 `18` 按上述差值公式 |
| 退货应收入库 | `order_status in (40,50,60,70)` | `arrive_num + arrive_imperfect_num` |
| 无单退货入库 | `status in (10,20,30,40)` | `arrive_num + arrive_defective_num` |
| 销售出库 | `order_status = 7`，空仓零实发 GBSA 按上述条件排除 | `goods_num` |

货代中转仓当前按仓库档案的核算组织及名称识别。需要核查配置时，参考 ERP Cost 已发布的 Apollo 配置 `transit.shipment.warehouse`。

### 时间范围

- FMS 六类均按 `business_date`。
- IOM 采购入库及其他出入库按 `billing_time`；退货应收及无单退货按 `arrive_time`；销售出库按 `warehouse_delivery_time`。

### 输出位置

- 所有结果文件默认输出到桌面：
  `C:\Users\lqc\Desktop`

### 仓库过滤规则

- 集团与跨境范围、代发仓白名单及调拨路线按上方“基本说明”执行。

### 普通销售业务日志产销过滤规则

- 适用于读取 `fms_cost.psi_sales` 的核对：销售出库、退货应收入库单、无单退货入库单。
- 两张销售日志表共同取数，保留跨来源比对所需的原始记录。明确属于工厂或产销的业务，以产销日志作为有效来源。
- 工厂仓判断：关联仓库 `warehouse_use_type = 4`。
- 工厂店铺判断：店铺所属组织名称包含“产销”且 `department_attribute = 2`。
- 空店铺或未匹配到店铺组织时，不能按产销店铺排除；脚本使用 `COALESCE` 处理空值。
- 同一业务在普通与产销来源相同则计一次；明确产销归属但对应产销记录缺失时返回“产销来源缺失”。
- `psi_factory_sales` 中的生产类来源暂不参与当前 6 类核对，包括：
  `psi_data_from_type = 15` 工厂-生产发货、`16` 工厂-生产发货拒收、`17` 工厂-生产销退。
- 这些生产类来源需要后续单独按 MES/生产发货/生产销退来源表建立核对，不混入当前销售出库、退货应收、无单退货口径。
- 采购入库、其他入库、其他出库使用各自采购/其他出入库日志表，脚本已分别接入普通和工厂来源，不套用普通销售日志过滤。

### 六类单据跨来源统一规则

- 六种脚本共用 `scripts/fms_source_reconcile.py`。FMS 在本次时间范围和各自已确认的分组、来源、仓库条件内取数；IOM 继续按各自时间、状态、类型、原因和白名单取数。
- 业务标识为“核对类型 + 出入库方向 + 统一单据号 + 商品编码”。不截掉单号前缀，不按数字转码；其他出入库普通 `sku_code`、产销 `code` 映射为商品编码。采购普通 `business_no`、产销 `stock_order_code` 映射为核对单号。
- 同一来源里的合法拆分商品行先累加，再比较普通与产销的完整“仓库 + 单位 + 数量”分布。来源中零数量记录保持存在，空数量返回异常，负数量按原值保留。
- 只存在一个有效来源时使用该来源。明确属于产销但本次范围内有效产销记录缺失时，返回“产销来源缺失”。空店铺、未匹配组织不能直接判断归属。
- 两来源对应同一业务且仓库、单位、数量分布相同时，只计一次。已确认产销归属时展示产销来源；归属未知时使用普通来源作为展示代表并标记“归属待确认”，这不代表普通表更准确。业务日期不同但都在范围内时计一次，并保留日期差异供排查。
- 产销归属按各类型已确认路由判断：三个销售日志流程沿用工厂仓/产销店铺规则；采购和其他出入库根据明确的工厂编码或产销组织证据判断，不因仓库类型单独推断日志来源。两表均无单位字段时沿用已确认的商品数量口径；单位字段存在但值不同或一边为空时返回冲突，不自动换算。
- 数量、仓库或单位不同返回“来源冲突”；组织归属相互矛盾返回“归属冲突”。不自动挑较大值、较小值或产销值。冲突记录不进入已确认数量，受影响汇总的 FMS 数量和差额留空，消息标记待确认。
- 分组生命周期继续沿用各类型分组白名单；不采用全局取最新记录或累加所有关联状态。范围外补查只作诊断，不补进本次数量。
- FMS 查询后的同一份本地快照同时生成汇总和下钻明细。大数据分批取数并使用临时 SQLite，Decimal 计算数量；汇总和明细之间不再次查询 FMS。
- 每次额外生成 `*_detail_source_audit.csv`，包含重复或冲突判定、保留来源、两张来源表、原始日期/分组/仓库/单位/数量及原因。支持 `--source-audit-output` 指定路径。无异常也生成带表头的空文件。
- 来源异常即使汇总数量抵消也必须出现在明细。当前仍先核对仓库+商品，再对差异和来源异常组合下钻；汇总一致不代表全部订单已逐单检查。

## 采购入库核对

脚本：
`/Users/liuqingchen/.codex/skills/reconcile-skill/scripts/purchase_in_stock_reconcile.py`

规则：

- 同时核对普通采购和工厂采购
- FMS 汇总层按业务仓库加 `goods_code` 核对，业务仓库依次取非空入库仓、出库仓、历史 `warehouse_code`。
- IOM 汇总层按 `warehouse_code + goods_code` 核对
- 普通采购明细使用 `business_no` 关联 FMS 明细
- 工厂采购明细展示与对账使用 `stock_order_code`
- IOM 明细使用 `stock_order_code`
- IOM 数量使用：
  `PRK` 开头单据使用 `arrive_num + arrive_defective_num`
- IOM 数量使用：
  `PCK` 和其他单据使用 `actual_num + defective_actual_num`
- 采购退货分组使用 `refund_num`
- 其他采购分组使用 `num`
- 当前退款数量分组：
  - 普通采购：`psi_group_type in (6, 202, 252)`
  - 工厂采购：`psi_group_type in (6, 602)`
- 项目组自采 `order_type = 1 and reason = 6`：仅集团业务仓库纳入采购核对；工厂业务仓库该单据归其他入库核对（FMS 工厂分组 `711`）

## 其他入库核对

脚本：
`C:\Users\lqc\.codex\skills\reconcile-skill\scripts\other_in_stock_reconcile.py`

规则：

- FMS 汇总层按 `入库仓库 + 商品编码` 核对
- IOM 汇总层按 `warehouse_code + goods_code` 核对
- IOM 数量使用：
  `actual_num + defective_actual_num`
- 过滤仓内调拨：
  `allocation.allot_type = 1` 不参与
- 排除 `order_type = 1 and reason in (2,9)`（属采购入库核对范围）
- 项目组自采 `order_type = 1 and reason = 6`：仅工厂业务仓库纳入其他入库核对（FMS 工厂分组 `711`）；集团业务仓库归采购入库核对
- 工厂业务仓库判定与 FMS 同步一致：仓库在 `oms_product.produce_factory_warehouse` 有绑定且（`warehouse_use_type = 5` 或货主为`耗材`），或仓库名含`生产委外仓`

当前 FMS 分组：
`305,306,313,315,317,318,319,337,338,711,712,713,714,715,716,717,718,719,720,721,722,723,725,737,738,740,741`

## 其他出库核对

脚本：
`C:\Users\lqc\.codex\skills\reconcile-skill\scripts\other_out_stock_reconcile.py`

规则：

- FMS 汇总层按 `出库仓库 + 商品编码` 核对
- IOM 汇总层按 `warehouse_code + goods_code` 核对
- IOM 数量：
  - 普通情况：`actual_num + defective_actual_num`
  - `order_type = 18` 时使用脚本内特殊公式
- 过滤仓内调拨：
  `allocation.allot_type = 1` 不参与
- 排除：
  `order_type = 1 and reason = 13`

当前 FMS 分组：
`301,302,303,304,309,310,311,312,326,332,334,335,336,339,701,702,703,704,705,706,707,708,709,710,724,726,727,728,729,730,732,733,739,742,743,744`

## 退货应收入库单核对

脚本：
`C:\Users\lqc\.codex\skills\reconcile-skill\scripts\return_income_reconcile.py`

规则：

- FMS 来源：`fms_cost.psi_sales` + `fms_cost.psi_factory_sales`
- IOM 来源：`erp_iom.return_order` + `erp_iom.return_order_detail`
- FMS 时间字段使用 `business_date`
- IOM 时间字段使用 `arrive_time`
- FMS 汇总层按 `in_warehouse_code + goods_code` 核对
- IOM 汇总层按 `warehouse_code + goods_code` 核对
- FMS 数量使用 `refund_num`
- IOM 数量使用：
  `arrive_num + arrive_imperfect_num`
- IOM 仅取状态：
  `order_status in (40, 50, 60, 70)`
- FMS 仅取分组：
  `131,132,133,146,152,153,154,155,167,176,177,181,182,183,184,185,186,187,188`
- FMS 工厂销售分组：
  `422,423,424,425,436,450,451,452,453,454,455,456,457`
- FMS 工厂销售来源限制：
  `psi_data_from_type = 5`
- FMS 过滤空仓库：
  `in_warehouse_code != ''`

## 常用执行命令

### 用统一入口跑 3 月采购入库

```powershell
& 'C:\Users\lqc\AppData\Local\Python\bin\python.exe' C:\Users\lqc\.codex\skills\reconcile-skill\scripts\run_reconcile.py purchase --start-time '2026-03-01 00:00:00' --end-time '2026-03-31 23:59:59'
```

### 跑 3 月采购入库

```powershell
& 'C:\Users\lqc\AppData\Local\Python\bin\python.exe' C:\Users\lqc\.codex\skills\reconcile-skill\scripts\purchase_in_stock_reconcile.py --start-time '2026-03-01 00:00:00' --end-time '2026-03-31 23:59:59'
```

### 跑 3 月其他入库

```powershell
& 'C:\Users\lqc\AppData\Local\Python\bin\python.exe' C:\Users\lqc\.codex\skills\reconcile-skill\scripts\other_in_stock_reconcile.py --start-time '2026-03-01 00:00:00' --end-time '2026-03-31 23:59:59'
```

### 跑 3 月其他出库

```powershell
& 'C:\Users\lqc\AppData\Local\Python\bin\python.exe' C:\Users\lqc\.codex\skills\reconcile-skill\scripts\other_out_stock_reconcile.py --start-time '2026-03-01 00:00:00' --end-time '2026-03-31 23:59:59'
```

### 跑 3 月退货应收入库单

```powershell
& 'C:\Users\lqc\AppData\Local\Python\bin\python.exe' C:\Users\lqc\.codex\skills\reconcile-skill\scripts\return_income_reconcile.py --start-time '2026-03-01 00:00:00' --end-time '2026-03-31 23:59:59'
```

## 无单退货入库单核对

脚本：
`C:\Users\lqc\.codex\skills\reconcile-skill\scripts\no_order_return_reconcile.py`

规则：

- FMS 来源：`fms_cost.psi_sales` + `fms_cost.psi_factory_sales`
- IOM 来源：`erp_iom.no_order_inbound_order` + `erp_iom.sub_no_order_inbound_order`
- FMS 时间字段使用 `business_date`
- IOM 时间字段使用 `arrive_time`
- FMS 汇总层按 `in_warehouse_code + goods_code` 核对
- IOM 汇总层按 `warehouse_code + goods_code` 核对
- FMS 数量使用 `refund_num`
- IOM 数量使用：
  `arrive_num + arrive_defective_num`
- IOM 仅取状态：
  `status in (10, 20, 30, 40)`
- FMS 仅取来源：
  `psi_data_from_type = 4`
- FMS 工厂销售分组：
  `426,427,428,435,438,439`
- FMS 工厂销售分组按普通 `psi_sales` 口径过滤，当前不纳入工厂“后续关联”和“无头”分组：
  `429,430,431,432,433,434,440,449`
- 普通 `psi_sales` 枚举注意：`127 = 无单退货未关联`，`157 = 无单退货当日关联-售后`，不要混用。
- FMS 工厂销售来源限制：
  `psi_data_from_type = 4`
- FMS 过滤空仓库：
  `in_warehouse_code != ''`
- 普通 `127` 与产销 `435` 同一业务按六类统一规则比较后去重；数量或仓库不同不能直接优先产销。

### 跑 3 月无单退货入库单

```powershell
& 'C:\Users\lqc\AppData\Local\Python\bin\python.exe' C:\Users\lqc\.codex\skills\reconcile-skill\scripts\no_order_return_reconcile.py --start-time '2026-03-01 00:00:00' --end-time '2026-03-31 23:59:59'
```

## 销售出库核对

脚本：
`C:\Users\lqc\.codex\skills\reconcile-skill\scripts\sales_outbound_reconcile.py`

规则：

- FMS 来源：`fms_cost.psi_sales` + `fms_cost.psi_factory_sales`
- IOM 来源：`erp_iom.delivery_order` + `erp_iom.sub_delivery_order`
- FMS 时间字段使用 `business_date`
- IOM 时间字段使用 `warehouse_delivery_time`
- FMS 汇总层按 `out_warehouse_code + goods_code` 核对
- IOM 汇总层按 `warehouse_code + goods_code` 核对
- FMS 数量使用 `actual_num`
- IOM 数量使用 `goods_num`
- IOM 仅取状态：
  `order_status = 7`
- IOM 过滤代发仓，但保留白名单：
  `WH0882, WH0388, WH0390, WH0237, WH0494, WH0979`
- FMS 仅取分组：
  `142,120,102,141,140,137,135,118,117,113,108,110,148,149,169,170,171,172,106`
- FMS 工厂销售分组：
  `402,404,405,406,407,408,410,412,413`
- FMS 工厂销售来源限制：
  `psi_data_from_type = 1`

### 跑 3 月销售出库

```powershell
& 'C:\Users\lqc\AppData\Local\Python\bin\python.exe' C:\Users\lqc\.codex\skills\reconcile-skill\scripts\sales_outbound_reconcile.py --start-time '2026-03-01 00:00:00' --end-time '2026-03-31 23:59:59'
```

## 排查差异单号时的固定顺序

当用户给出单号要求排查时，优先按以下顺序检查：

1. FMS 是否存在该单
2. IOM 是否存在该单
3. 两边是否命中当前时间范围
4. 单号字段是否一致
5. 数量字段是否应该取 `num` 还是 `refund_num`
6. 是否命中仓库过滤规则

## 回复要求

- 返回汇总行数、差异组合数、单据差异数
- 告诉用户结果文件路径
- 如果差异已定位，要明确说明是：
  - 时间范围问题
  - 单号字段问题
  - 数量字段问题
  - 仓库过滤问题
  - 分组条件遗漏问题

---

## 版本管理（遵循数仓文档管理规范v1.0）

> 来源：[数仓文档管理规范v1.0](https://alidocs.dingtalk.com/i/nodes/QOG9lyrgJP3PAm3kuvy0z6E3VzN67Mw4)

### 版本说明

| 版本号 | 版本内容 | 上线状态 | 上线时间 | 维护人 | 备注 |
|--------|----------|----------|----------|--------|------|
| V1.0.0 | 初始版本，录入核心规则与核对流程 | 已上线 | 2026-07-06 | QoderWork | 按数仓文档管理规范v1.0补充版本管理章节 |
| V1.0.1 | 新增 WH0979 为代发仓白名单，覆盖采购、其他出入库与销售出库 | 已上线 | 2026-09-02 | QoderWork | 退货应收、无单退货未使用代发仓过滤，无需调整 |
| V1.0.2 | 无单退货普通表与产销表跨来源去重 | 已上线 | 2026-10-01 | Codex | 相同业务单号+商品编码优先保留产销表 |
| V1.0.3 | 六类单据统一跨来源重复与冲突判定 | 已上线 | 2026-10-01 | Codex | 相同记录计一次，冲突原值返回，汇总明细共用快照 |
| V1.0.4 | 补充集团核对范围、跨境与 GBSA 过滤及特殊口径 | 已上线 | 2026-12-01 | Codex | 六类汇总和明细统一集团范围，保留已确认例外 |
| V1.0.5 | 普通采购退款分组补充 252 | 已上线 | 2026-12-01 | Codex | 分组 252 按退款数量和出库方向核对；工厂退款分组不变 |
| V1.0.6 | 项目组自采按工厂/集团拆分 | 已上线 | 2026-12-01 | Codex | reason=6 工厂业务仓库归其他入库核对，集团业务仓库归采购核对，判定口径与 FMS 同步一致 |

### 版本更新规则

1. **版本号**：与禅道版本号保持一致（如 V1.0.0、V1.1.0、V2.0.0）
2. **Sheet 命名**：指标说明按"版本号 + 简述"格式（如 `V1.1.0 口径调整`）
3. **变更标识**：本期新增或修改内容使用**红色字体**标识；删除内容使用~~画线~~处理
4. **历史版本**：只隐藏不删除，便于追溯
5. **额外说明**：绑定版本号，格式为 `【V1.x.0 额外说明】`
6. **更新流程**：复制上一版本 → 修改本期内容（标红）→ 更新版本说明 → 检查额外说明 → 隐藏历史版本 → 上线后更新状态
