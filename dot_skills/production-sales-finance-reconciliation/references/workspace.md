# 独立运行方式

从仓库复制完整的 `production-sales-finance-reconciliation` 目录。保留 `SKILL.md`、`VERSION`、`references/`、`scripts/`、`requirements.txt` 及包内辅助资源。下列命令均从技能根目录运行，输出目录可用相对或绝对路径。

## 连接和运行环境

1. 先按[安装与自检](../README.md)准备 Python 3.10 及以上环境。所有专项示例中的 `python scripts/...` 在 macOS 用 `python3 run.py scripts/...`，Windows PowerShell 用 `py -3 run.py scripts/...`。已自行安装 requirements.txt 的环境可直接运行 `python -X utf8 scripts/...`。
2. 正式取数需有对应 ERP/FMS 或 WMS 的只读账号及网络访问。按实际用到的系统，在自行选择的目录放置 `erp-mysql.env`、`wms-mysql.env`，将环境变量 `RECONCILIATION_PROFILE_DIR` 指向该目录。默认也识别用户目录下的 `.config/db-profiles`。每个文件按下列键填写实际值。

   ```dotenv
   DB_HOST=
   DB_PORT=3306
   DB_USER=
   DB_PASSWORD=
   DB_NAME=
   DB_CHARSET=utf8mb4
   DB_READONLY=1
   ```

   也可用环境变量，例如 ERP 的 `ERP_MYSQL_DB_HOST`、`ERP_MYSQL_DB_USER`、`ERP_MYSQL_DB_PASSWORD`，WMS 使用 `WMS_MYSQL_` 前缀。账号及业务导出保存在技能包外。分析已提供的 JSON、CSV 或系统导出时走专项的导出流程。
3. 运行专项前按账期确认组织、账簿及仓库范围。自然月按月初（含）到下月月初（不含）；会计期间按账期表核实。跨期只对关联源单查相邻期。每批结果写入新的本地输出目录，记录来源、期间、行数、取数状态和技能版本。

## 核对和输出

- 按同一业务键和计量单位配对，保留双方独有、空值和重复关联。区分零金额、无业务样本、缺数据、取数失败与尚未过账。历史状态查询要有历史快照或状态流水支撑。
- 取数都通过包内脚本、专项附带 SQL 或当期系统导出。明细证据涉及合推时保留完整批次。在旧凭证策略缺失时，注明复算使用的策略版本与未验证环节。
- 专项提取和分析直接生成 JSON、CSV 或工作簿，并自动生成标准交付物：`YYYY年M月_产销核算_<专项>_<YYYYMMDD>.xlsx`（既有命名保留）、`核对报告.md`、`钉钉回复.txt`。不要另写临时脚本排版或手写回复。多规则联查时报告与回复合并为一份、工作簿分别保留。日期戳可用可选参数 `--stamp YYYYMMDD` 固定，便于跨机器复现。用 JSON、CSV 或系统导出制表时，按[结果说明](results.md)汇总。没有可比较的输入时，输出具体缺项及已完成结果。
