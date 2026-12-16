---
name: jls-task-dingtalk-reminder
description: "用户要求立即向钉钉产品组群发送家里事今日到期任务提醒并 @ 相关成员时使用。仅查询或预览时用 jls-task-reminder。"
---

# 家里事任务钉钉群聊提醒

仅在用户明确要求群发或已授权的定时任务到期时执行。只问谁到期、查看清单或预览文案时用 `jls-task-reminder`。核对目标群和业务日期，复用同范围的查询结果。发送结果用回执确认；回执不明时先核查是否已送达，避免重复 @。

## 数据库连接

本 skill 不保存任何真实数据库凭据。脚本统一从本地 profile 读取：

- 默认 profile：`DB_PROFILE=wms-mysql`
- profile 文件：`~/.config/db-profiles/wms-mysql.env`
- 默认数据库：`jls_core`
- charset：`utf8mb4`

执行前可先检查 profile：

```bash
python3 ~/.codex/skills/database-config/scripts/load_db_profile.py --profile wms-mysql
```

如需临时切换连接信息，只允许通过本地环境变量覆盖，不得把账号密码写回 skill。

产品组 dept_id 为 `393819645`（信息中心 > 信息一部 > 产品组）。

## 核心查询 SQL

查询今日结束日期且状态为「进行中」或「逾期进行中」的任务：

```sql
SELECT t.executor, he.employee_name, he.dingding_user_id,
       t.task_content, t.current_status
FROM task t
JOIN hris_ads.hris_employee he ON he.job_number = t.executor
WHERE he.dept_id = '393819645'
  AND he.deleted = 0
  AND he.status = 1
  AND DATE(t.end_date) = CURDATE()
  AND t.current_status IN (5, 10)
ORDER BY t.executor
```

任务状态码：5=进行中，10=逾期进行中。

## 执行流程

### Step 1：执行查询

使用脚本查询并生成消息：

```bash
python3 scripts/remind.py
```

输出 JSON 字段：
- `has_tasks`: true/false
- `message`: 格式化后的提醒文本
- `mentions`: 需要 @ 的成员列表（含 `dingding_user_id`）

### Step 2：搜索钉钉群聊

获取「产品组」群的 openConversationId：

```bash
dws chat search --query "产品组" --format json
```

从返回中提取 `openConversationId`。

### Step 2b：获取成员 openDingTalkId

`dingding_user_id`（来自数据库）实际是 userId，发消息 @ 需要用 openDingTalkId。对每位成员查询：

```bash
dws contact user search --query "姓名" --format json
```

从返回中提取 `openDingTalkId`。

### Step 3：发送群消息

**无任务时**（`has_tasks=false`）：

```bash
dws chat message send \
  --group <openConversationId> \
  --title "家里事提醒" \
  --text "今日产品组无结束日期在进行中/逾期进行中的家里事任务" \
  --format json
```

**有任务时**（`has_tasks=true`）：

```bash
dws chat message send \
  --group <openConversationId> \
  --title "家里事提醒" \
  --text $'消息内容，含 <@openDingTalkId> 占位符' \
  --at-open-dingtalk-ids <openDingTalkId1>,<openDingTalkId2> \
  --format json
```

**关键要求**：
- 发送前需通过 `dws contact user search` 将 `dingding_user_id`（userId）转换为 `openDingTalkId`
- `--text` 中必须包含 `<@openDingTalkId>` 占位符，否则 @ 不生效
- `--at-open-dingtalk-ids` 传 openDingTalkId 列表，逗号分隔
- `--title` 必填
- 多行文本使用真实换行符（`$'...\n...'`），Markdown 段落间需空行

### 消息格式示例

```
【家里事提醒】今日结束日期任务：

工号：15281  姓名：朱琳 <@D6wiiKQiSPVWIOoeRq4CvAiPta3fWSX6vCyiS>
  - WMS V3.9.2 PDA新增返厂登记、已打印取消单登记等需求输出完成（进行中）
```

## 完整示例

假设脚本输出：
- `message`: 格式化提醒文本
- `mentions`: `[{"name":"朱琳","dingding_user_id":"154190878"}]`

执行：

```bash
# 1. 查群 ID
dws chat search --query "产品组" --format json
# -> openConversationId: cidt3+nZ0dN6aGfYPlVanJhSA==

# 2. 查询 openDingTalkId（dingding_user_id 154190878 是 userId，需转换）
dws contact user search --query "朱琳" --format json
# -> openDingTalkId: D6wiiKQiSPVWIOoeRq4CvAiPta3fWSX6vCyiS

# 3. 发送消息（有任务时）
dws chat message send \
  --group "cidt3+nZ0dN6aGfYPlVanJhSA==" \
  --title "家里事提醒" \
  --text $'【家里事提醒】今日结束日期任务：\n\n工号：15281  姓名：朱琳 <@D6wiiKQiSPVWIOoeRq4CvAiPta3fWSX6vCyiS>\n  - WMS V3.9.2 PDA新增返厂登记、已打印取消单登记等需求输出完成（进行中）' \
  --at-open-dingtalk-ids D6wiiKQiSPVWIOoeRq4CvAiPta3fWSX6vCyiS \
  --format json
```

## 定时任务

如需每日自动执行，用当前平台的定时任务工具检查已有计划并按授权配置。以下为参考设置。
- 执行上述「Step 1 查询」+「Step 2-3 发送」流程
- 推荐时间：每天早上 9:00
- 时区：Asia/Shanghai
