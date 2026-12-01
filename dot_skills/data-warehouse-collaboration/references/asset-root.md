# 资产根定位与套件依赖

七个 Skill 与仓库内的 Agent 契约、模板一起发布，套件标识是 `config/agent-suite.json`，`suite_id` 必须为 `data-warehouse-agent`，契约版本为 `1.1.0`。安装器使用符号链接，不能仅复制一份 SKILL.md 后假定它包含业务资产。

利用本次实际加载的 `SKILL.md` 绝对路径，通过 Python `Path(...).resolve(strict=True)` 解析符号链接，向上找到包含套件标识的包根；其 `scripts/resolve_asset_root.py` 是定位器。不要从固定的 `~/data-warehouse-agent` 或任意同名克隆目录猜测资产根。

调用定位器，`--workspace` 使用当前任务的真实工作目录，`--skill-path` 使用本次加载的 Skill 路径；用户给出明确资产根时同时传 `--root`：

```bash
python3 "/实际包根/scripts/resolve_asset_root.py" \
  --workspace "/当前任务工作目录" \
  --skill-path "/已安装技能目录/SKILL.md" --json
```

定位顺序：

1. 用户明确提供的 `--root`。
2. 当前工作目录及其祖先的套件标识。
3. 用户已配置的 `DATA_WAREHOUSE_ROOT`。
4. 已安装 Skill 符号链接所指向的真实包根；直接运行包内定位器时使用脚本所在包根。

优先级不同的候选按此顺序处理；同一祖先链存在两个套件根时返回 `ambiguous_root`，要求明确选择。显式根、已选配置或标识失效时返回错误，不悄悄回退旧库。根缺失或契约不兼容时说明实际错误和候选路径，不凭记忆补全业务资产。

成功后采用结果 `root` 作为 `ASSET_ROOT`，读取该根内的共享契约、角色契约和模板；所有业务文件路径都相对该根，不相对安装目录。定位输出的 `version` 是套件版本，不能用作业务口径版本。

本套件的 `agents/agent-contracts.md` 统一规定权限、草稿与正式资产门禁、交接字段和输出状态。角色 Skill 只补充职责。调用其他领域 Skill 时，将其内容作为带来源的规则候选，对照目标业务版本和确认状态后使用；冲突保留证据并交 A1/A2，不静默覆盖。
