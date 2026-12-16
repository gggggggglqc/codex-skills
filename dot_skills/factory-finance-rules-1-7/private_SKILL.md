---
name: factory-finance-rules-1-7
description: "本机按月执行工厂财务 1–7 项或单条核对，涵盖完工与报工、成本还原、委外和倒冲领料。指定产销核算或新生产日志时用产销包。"
version: 1.0.0
---

# 工厂财务1-7数据核对

按月执行本机工厂财务核对。先确定月份和规则范围，按[核对规则](references/check-rules.md)确认日期、数量、单位和金额。用户要求云端沙箱执行时使用 `factory-finance-rules-1-7-cloud`。如涉及产销核算、新生产日志、财务展开中间品或 `finance_finish_job`，先核对 `production-sales-finance-reconciliation` 的 `references/factory-rules-1-7.md` 中规则 2、3 的实际生效日期与来源，不混用不同版本的结果。

## 选择执行入口

命令以本技能目录为基准，使用装有对应数据库驱动的 Python 3。显式传入本次起止日期、规则 2–6 的成本月份（该月首日）、本机只读配置文件及结果路径，避免脚本中的示例日期和 Windows 路径。默认在当前用户的桌面目录按下文命名。

- 只核对或生成文件时，按所选范围运行 `scripts/check_ruleN_db.py`。全量按规则 1–7 逐一执行，按原文件名汇总各项状态、汇总差异和差异行数。核实脚本成功取数并生成当期文件后再判定业务差异；缺输出、异常退出或报错单列，继续其他独立规则。
- `scripts/run_rules_1_7_and_notify.py` 运行全部规则后会直接调用 `scripts/send_robot_message.py`。仅在用户要求全量核对并已授权向该机器人发送、且总入口的参数符合目标口径时使用。该入口对规则 1 有额外的表和日期参数，执行前与单条脚本及有效规则核对。只发部分规则时按授权范围单独汇总。回执不明时先核查送达情况。

以下为单条示例，替换账期和路径后使用。

```bash
python3 scripts/check_rule2_db.py --start-date 2026-03-01 --end-date 2026-03-31 --calc-month 2026-03-01 --env-file "/path/to/erp-mysql.env" --output "/path/to/规则2-完工入库单数量等于实际成本还原的完工入库数量-2026_03.csv"
```

## 单条规则入口

需要单独排查某条规则时，直接运行对应脚本。

- 规则 1：`check_rule1_db.py`
- 规则 2：`check_rule2_db.py`
- 规则 3：`check_rule3_db.py`
- 规则 4：`check_rule4_db.py`
- 规则 5：`check_rule5_db.py`
- 规则 6：`check_rule6_db.py`
- 规则 7：`check_rule7_db.py`

常用参数：

- `--start-date`：业务起始日期
- `--end-date`：业务结束日期
- `--calc-month`：成本月份，规则 2-6 使用
- `--env-file`：数据库和机器人配置文件
- `--output`：结果文件路径

## 默认规则

详细表、字段、过滤条件和单位口径见 `references/check-rules.md`。

1. 完工入库单数量 = 报工入库数量
2. 完工入库单数量 = 实际成本还原的完工入库数量
3. 完工入库单数量 = 生产成本管理的生产入库数量
4. 完工入库单成本单价 * 数量 = 实际成本还原的生产成本总金额
5. 完工入库单成本单价 * 数量 = 生产成本管理的实际生产入库总金额
6. 实际成本还原的实际委外加工总费用 = 财务-委外加工明细金额
7. 领料出库单数量 = 生产收发-倒冲领料单数量

## 结果核验

检查本次运行日志、两侧数据覆盖和新生成的 CSV。单项脚本正常结束时，退出码 1 表示存在差异；报错也可能返回 1，须结合汇总和文件区分。退出码 0 且无有效样本时标明无数据。两侧记录数或关联完整性无法确认时说明范围。

规则 1 以报工明细关联，单条脚本最终按物料比较。调整后的报工侧按报工日期筛选，关联的完工子查询未另限完工日期。遇到跨月差异核实两侧日期和关联明细，仅凭物料汇总无法证明每条明细一致。规则 2/3 和 4/5 各自共用成本字段，说明证据重合。

## 关键口径提醒

- 规则 1：报工数量按关联完工入库明细调整，不直接取原始 `report_work_num`。
- 规则 2 和规则 3：成本侧均取 `erp_cost.produce_cost.produce_num`。
- 规则 4 和规则 5：金额侧取 `erp_cost.produce_cost.actual_produce_amount`，不设容差，差异照常展示。
- 规则 6：这是金额核对；实际成本还原侧取 `produce_cost_detail.outside_cost`，并限定 `parent_id='root'`；财务侧取 `outsourcing_not_tax_freight_cost`，委外加工类型取外部往来 `outsourcing_order_type=2`。
- 规则 7：必须按基本单位核对；IOM 取 `actual_num`，MES 倒冲领料取 `base_unit_apply_num`。

## 机器人配置

机器人配置保存在本机 `.env` 中。用 `--env-file` 指定实际位置，下面是原 Windows 环境的默认路径。

```powershell
D:\codex\codex-file-organizer\.env
```

支持两种发送方式。

第一种：复用现有命令。

```env
RECONCILE_NOTIFY_COMMAND=python D:\path\to\send_robot.py --title "{title}" --content-file "{content_file}"
```

第二种：使用 webhook。

```env
RECONCILE_NOTIFY_TYPE=dingtalk
RECONCILE_NOTIFY_WEBHOOK=https://oapi.dingtalk.com/robot/send?access_token=xxx
RECONCILE_NOTIFY_SECRET=SECxxx
RECONCILE_NOTIFY_KEYWORD=数据核对
```

`RECONCILE_NOTIFY_TYPE` 支持：

- `dingtalk`
- `wecom`
- `feishu`

钉钉加签机器人必须配置 `RECONCILE_NOTIFY_SECRET`。如果有关键字校验，配置 `RECONCILE_NOTIFY_KEYWORD`，脚本会自动把关键字放入消息正文。

## 输出文件命名

默认脚本输出类似：

- `规则1-完工入库单数量等于报工入库数量-2026_03.csv`
- `规则2-完工入库单数量等于实际成本还原的完工入库数量-2026_03.csv`
- `规则3-完工入库单数量等于生产成本管理的生产入库数量-2026_03.csv`
- `规则4-完工入库单成本单价乘数量等于实际成本还原的生产成本总金额-2026_03.csv`
- `规则5-完工入库单成本单价乘数量等于生产成本管理的实际生产入库总金额-2026_03.csv`
- `规则6-实际成本还原的实际委外加工总费用等于财务委外加工明细金额-2026_03.csv`
- `规则7-领料出库单数量等于生产收发倒冲领料单数量-2026_03.csv`
- `规则1到7汇总结果-2026_03.md`

单条脚本用 `--output` 指定文件，总入口用 `--output-dir` 指定目录。

## 差异排查

优先按最小粒度下钻：

- 物料编码
- 单据号
- 明细行号
- 账务时间
- 成本月份
- 单位口径

常见判断：

- 数量相等、金额差异很小时，优先看成本单价精度和系统金额字段是否由更细颗粒成本还原得出。
- 规则 4、规则 5 中，`cost_price * quantity` 与 `actual_produce_amount` 可能出现小额差异，原因通常是金额来源和展示单价精度不同。
- 规则 7 差异优先检查是否误用了生产单位字段 `pro_unit_real_num`。

## 资源说明

- 详细规则：`references/check-rules.md`
- CSV 配置示例：`references/config-example.json`
- 规则 1 旧配置参考：`references/rule-1-finished-vs-reporting.json`
- 数据库核对脚本：`scripts/check_rule*_db.py`
- 汇总和通知：`scripts/run_rules_1_7_and_notify.py`
- 机器人发送：`scripts/send_robot_message.py`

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
