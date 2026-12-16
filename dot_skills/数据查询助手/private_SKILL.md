---
name: 数据查询助手
description: "只读查询 ERP MySQL 或 Doris 的凭证审核与重复、收付款推送、CI 账单、EP 金额、分摊统计或两库汇总差异。T+1 逐层对账交科目费用专项。"
---

# 数据查询助手

从本技能目录用已安装 PyMySQL 的 Python 3 运行下列只读查询。Windows 命中商店占位程序时使用实际解释器路径。先明确时间和统计维度，当前示例日期和编码仅用于说明参数。

凭证、推送和单库统计只查对应来源。需要按月追溯 FMS → ODS → 凭证中表 → 科目分摊成功与失败表时，使用 `t1-subject-cost-reconciliation`。只问计算口径时按相应规则文档回答。

## 脚本用法速查

### 1. ERP MySQL 查询 (query_erp.py)

```bash
# 凭证审核状态
python3 scripts/query_erp.py voucher_status 2026-05

# 付款单推送状态
python3 scripts/query_erp.py payment_push 2026-05

# 收款单推送状态
python3 scripts/query_erp.py receipt_push 2026-05

# 费用账单汇总（全部科目）
python3 scripts/query_erp.py expense_summary 2026-05

# 费用账单汇总（单科目）
python3 scripts/query_erp.py expense_summary 2026-05 CI168

# 重复凭证检查（单日）
python3 scripts/query_erp.py duplicate_check 2026-05-15

# 付款单差异明细（按来源）
python3 scripts/query_erp.py payment_detail 2026-05 8
```

### 2. Doris 数仓查询 (query_doris.py)

```bash
# 科目费用分摊汇总（全部科目）
python3 scripts/query_doris.py cost_summary 2026-05

# 科目费用分摊汇总（单科目）
python3 scripts/query_doris.py cost_summary 2026-05 CI168

# EP 费用编码汇总
python3 scripts/query_doris.py ep_summary 2026-05

# EP 费用编码汇总（单编码）
python3 scripts/query_doris.py ep_summary 2026-05 EP004

# 科目费用逐日明细
python3 scripts/query_doris.py cost_daily 2026-05 CI168

# 分摊失败统计
python3 scripts/query_doris.py cost_failure 2026-05
```

### 3. 跨库比对 (query_compare.py)

```bash
# 全量比对（MySQL 费用账单 vs Doris 科目分摊）
python3 scripts/query_compare.py full_compare 2026-05

# 单科目逐日差异
python3 scripts/query_compare.py code_diff 2026-05 CI168
```

## 数据库连接配置

本 skill 禁止保存真实数据库账号密码。统一通过本地 profile 读取：

- ERP MySQL：默认使用 `DB_PROFILE=erp-mysql`
- Doris 数仓：默认使用 `DB_PROFILE=doris`
- profile 文件位置：`~/.config/db-profiles/<profile>.env`

可先用下面的命令检查 profile 是否存在且字段完整：

```bash
python3 ~/.codex/skills/database-config/scripts/load_db_profile.py --profile erp-mysql
python3 ~/.codex/skills/database-config/scripts/load_db_profile.py --profile doris
```

如果要临时覆盖 profile，可在执行前设置环境变量 `DB_HOST`、`DB_PORT`、`DB_USER`、`DB_PASSWORD`、`DB_NAME`。

> **注意**: profile 文件只允许保存在本机，不得写回 skill、GitHub 或日志。

## 常用科目编码速查

| 编码 | 名称 | 关注点 |
|---|---|---|
| CI165 | 结算入账 | 重复检查重点 |
| CI168 | 销售回款 | 跨库比对差异最大，需关注 |
| CI044 | 售后返款 | 正负号可能与 Doris 相反 |
| CI046 | 平台佣金 | 常规比对 |
| CI170 | 提现 | — |
| CI184 | 卖家运费 | 检查上传人 |
| CI265 | 不取数 | 不参与分摊 |

## 自定义查询

如果脚本不满足需求，可以直接写 Python 代码查询。关键注意事项：

1. **大表必须逐日查询**：expense_detail（~1亿行）和 finance_cost_sbjct（~10亿行）直接按月查会超时，必须按天循环
2. **费用明细字段**：MySQL expense_detail 用 `income_cost`（收入）和 `expend_cost`（支出），不是 `amount`
3. **account_no 不是账套**：expense_detail.account_no 是邮箱/店铺ID，不是账套编号，不要过滤 `account_no = '4'`
4. **Doris 分摊金额字段**：finance_cost_sbjct 用 `share`（分摊金额）和 `no_tax_amount`（不含税金额）
5. **EP 费用编码**：net_profit_check_report_v2 用 `expense_code` 和 `expense_amount`

## 回答规范

1. 运行脚本后，将结果整理为简洁的中文总结回复
2. 金额超过 1 万的用"万元"表示，保留两位小数
3. 差异率超过 1% 的要特别提醒
4. 如果查询失败，告知用户具体错误信息并建议排查方向
