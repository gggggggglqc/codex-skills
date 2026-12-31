# 产销核算财务核对 · 安装与自检

将完整 ZIP 解压到本机。若作为 AI 技能安装，将含 SKILL.md 的整个 production-sales-finance-reconciliation 文件夹放入客户端的技能目录，刷新技能列表。也可以直接在终端中使用。无需原作者电脑、其他技能、Excel 客户端或管理员权限。

准备带 pip 和 venv 的 Python 3.10 或更新版本，建议 3.12。进入解压后含 run.py 的目录，再按操作系统执行。首次安装需能访问 Python 依赖源。setup 只安装本包 requirements.txt 中的依赖及其依赖项。check 只做离线测试，不连接业务库、不发消息。

## macOS 终端

```sh
python3 --version
python3 run.py setup
python3 run.py check
python3 run.py scripts/check_cost_rules.py --help
```

如果 python3 低于 3.10，改用已安装的 python3.12 执行上面和后续命令。

## Windows PowerShell

```powershell
py -3 --version
py -3 run.py setup
py -3 run.py check
py -3 run.py scripts/check_cost_rules.py --help
```

未安装 py 启动器时，先用 `python --version` 核实版本，再把 `py -3` 换成 `python`。不要直接在压缩包中运行。建议解压到较短的路径。无需执行 Activate.ps1 或修改脚本执行策略。

## 配置和核对

- 启动器按本机系统选择用户目录下的 .venvs/production-sales-finance-reconciliation 环境。可在 setup 前用 RECONCILIATION_VENV 指定专用空目录，以后保持同一设置。不要将虚拟环境复制给其他人。已有 Python 环境的使用方式见[独立运行方式](references/workspace.md)。
- 只读取数时，把 [db-profile.example](db-profile.example) 复制到个人配置目录，按需要命名为 erp-mysql.env、wms-mysql.env。用本人只读权限填写，保存为 UTF-8，注意 Windows 避免多出 .txt。默认目录在 macOS 为 `$HOME/.config/db-profiles`，Windows 为 `$HOME\.config\db-profiles`。自定义目录在 macOS 用 `export RECONCILIATION_PROFILE_DIR="$HOME/核对配置"`，PowerShell 用 `$env:RECONCILIATION_PROFILE_DIR = "$HOME\核对配置"`。配置信息与报表均留在包外。
- [专项列表](SKILL.md)中各方案的示例以 python 开头。用上方对应系统的启动器代替该单词，保留后面的 scripts/... 和参数。按本次任务替换月份、组织、仓库等示例值。路径有空格时用双引号。输出使用新的可写目录，相对路径从当前工作目录计算。
- 可先离线演练。以下命令仅生成 SQL，不会执行核对。第二次使用请换一个新目录。

macOS

```sh
python3 run.py scripts/check_factory_rules.py --month 2026-11 --rule 2 --sql-only --output "$HOME/核对演练/规则 2"
```

Windows PowerShell

```powershell
py -3 run.py scripts/check_factory_rules.py --month 2026-11 --rule 2 --sql-only --output "$HOME\核对演练\规则 2"
```

正式核对可在技能对话里输入「产销核算规则9 2026-11」。本地生成 Excel 和文案不要求钉钉。需要[钉钉回传](references/dingtalk.md)时，接收人自行配置本机 dws、机器人权限和任务来源。本包不包含常驻群监听服务。分享时使用干净安装包，勿发送配置、凭据、运行目录或财务结果。

## 交付物与跨端复现

每个专项脚本结束都会在输出目录自动生成全部交付物，无需额外脚本：

- Excel 工作簿：`YYYY年M月_产销核算_<专项>_<YYYYMMDD>.xlsx`（规则 9 等原有命名保留），首页为「核对总览」。
- 完整归纳文案：`核对报告.md`。
- 钉钉回复草稿：`钉钉回复.txt`（3–8 行，含技能版本与落款）。

多规则联查（规则 8+9，或规则 9/10/11 组合）时各工作簿分别生成，报告与回复合并为一份。日期戳默认取本次取数时间，可用 `--stamp YYYYMMDD` 固定。相同取数文件与同一 `--stamp` 在 macOS、Windows 上重复运行应得到同名同内容的交付物。各专项的离线入口见[运行说明](references/workspace.md)与对应方案。
