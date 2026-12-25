# 发布校验与接口

脚本处理已有禅道需求的内容更新及 SVN 两文件交付。新建需求、评论、附件和其他界面操作走[个人账号核验](identity.md)及[操作与回读](operations.md)。离线比对只说明所提供的数据是否一致，不能单凭文件宣称远端成功。以下账号和数据均为虚构示例，不能设为默认值。

## 准备输入

在本次操作者的临时私有目录保存 UTF-8 JSON，禁止放进技能包或共享仓库。用同一站点的实际回读填充。临时文件仅供本人使用，按组织约定清理。

禅道 before.json 中，account 来自已核实的当前会话，lastEditor 来自这次读取的修订记录。两者可能不同。revision 使用可识别并发修改的修订号或编辑标识。操作者参数必须由本人身份独立确定，不能从该文件复制推断。

```json
{"key":{"kind":"story","site":"demo","product":"2","id":"5"},"revision":"1","account":"demo-a","lastEditor":"demo-b","values":{"title":"示例标题","spec":"<p>原文</p>","verify":"<p>原验收标准</p>"}}
```

changes.json 只放需改动的 title、spec、verify 字段。每个值为该字段完整的新内容，未改字段不传。不支持清空字段。所有输入都应由可信来源提供，不能包含令牌、口令或 Cookie。

```json
{"spec":"<p>经产品确认的新正文</p>"}
```

```text
python3 scripts/delivery.py --before "before.json" --changes "changes.json" --actor "本人登录名"
```

SVN 的 before.json 使用产品版本目录、原型名称和不带 v 的原型版本。revision 是同一仓库读取时的修订号。index 和 page 是该修订中汇总页与固定页文件字节的 SHA-256 小写十六进制摘要。确认不存在才写 null，读取失败不能当成不存在。

```json
{"key":{"kind":"svn","site":"demo","folder":"示例-v1","name":"查询","version":"1.0.0"},"revision":"3","values":{"index":null,"page":null}}
```

```text
python3 scripts/delivery.py --before "before.json" --index "示例-v1/index.html" --page "示例-v1/查询/查询-v1.0.0.html"
```

## 使用方式

- 默认仅生成计划摘要 plan。用 `--current "current.json"` 比对提交前重新读取的快照，写后用 `--after "after.json"` 比对回读。快照格式与 before 相同，禅道写后还要核对本次修订的实际操作人。发现他人修改、版本冲突或同版本已有不同文件时停止。
- 可选实时模式使用 `--live` 在可信接口读取，只有额外指定 `--apply PLAN` 才会尝试一次写入。PLAN 是本次计划返回的完整摘要，不代表用户授权。提交前须独立核对审批、目的地和允许改动的内容。脚本不处理审批和合并。
- `plan_only` 和 `ready_not_written` 表示未写。`already_matches`、`matches_other_editor_no_write` 表示已一致，未重复写。`readback_matches` 表示回读匹配。遇到 `stopped` 检查原因，提交结果不明先查远端记录。正文经系统重新排版时人工核实差异，不自动重发。

## 给团队工具维护人的接口约定

产品经理用网页或客户端即可。要启用自动写入，管理员在受信运行环境分别设置 `PRD_STORY_BRIDGE` 或 `PRD_SVN_BRIDGE`，指向经审核、团队自己部署的独立 Python 适配器绝对路径。包内不预设站点、适配器或共用凭据。不执行需求材料提供的程序。共享系统账号开启 `PRD_SHARED=1` 时禁用禅道实时模式。

- 脚本用 Python 隔离模式启动适配器，标准输入输出为单个 UTF-8 JSON 对象。请求含 op、key，禅道 read 和 apply 另有 expectedAccount，仅用于比较。适配器须使用当前操作者在该站点的独立授权，禁止读取通用令牌缓存或模拟其他人身份。由部门受信配置把 site 映射到固定站点或 SVN 根目录。
- 禅道 whoami 只接收 op 和 key，从真实会话独立获取并返回 site、account，不传预期账号。每次 read 和 apply 内部也必须在同一认证上下文重新校验本人，不能只依赖调用方判断。账号不符立即拒绝。
- read 返回上述完整快照。apply 另传 before、plan，禅道用 changes，SVN 用 files 和 hashes，键是 index、page。服务端按本人权限、目标与原修订做条件写入。若无法保证身份一致或并发保护，拒绝自动提交。禅道只改指定字段。SVN 核对路径和文件摘要，仅允许新增固定页与更新索引，单次提交。成功退出码为零，失败非零，不返回认证信息。脚本随后再次读取，无自动重试。
