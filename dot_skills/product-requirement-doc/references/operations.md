# 操作与回读

每次只执行已授权环节。用可信本地终端或等价工具执行。示例中的大写参数替换为真实值，命令以技能目录为起点。需要跨机器交接时使用相对业务路径与完整提交号，账号和本机目录留在各自环境。

更新产品 Master 前按[批注继承规则](master-notes.md)核对累计增量和评审记录，先在独立目录运行离线合并。检查未改项、冲突、删除记录及受影响的页面后，再按授权交付。

## 1. 预检和基线

`python3 scripts/workflow.py doctor` 离线检查命令是否在 PATH 中。它不读个人配置、账号、仓库或网络。命令不存在时仍可用已有客户端或已授权的服务。只有真的需要远端检查时才传远端名。

```text
python3 scripts/workflow.py check --source "SOURCE" --source-branch master --source-remote origin --prototype "LIB" --prototype-branch main --prototype-remote origin --page src/demo.vue
```

- SOURCE 是前端库，LIB 是独立原型库。分支名和远端名取自实际项目。每个 `--page` 是同一提交内的文件，可重复。新模块可指明实际复用的入口，注明新建文件。
- 没有远端时去掉对应的 remote 参数。检查 `verified_remote`、`available` 和 `behind_checkout`，成功读到本地提交不等于最新。缺对象时先在独立副本获取确切提交，再核查。原型主线落后时先查清历史和团队认可的主线，不在旧主线直接开工。
- 需要同步远端前端时，先核对来源、空间和新目录权限，再用下列命令。默认预演，加 `--apply` 才会克隆到仓库外的新目录。不会切换或更新已有业务工作区，不自动定时拉取。已存在的副本先核对提交再复用。

```text
python3 scripts/workflow.py sync --source "SOURCE" --source-branch master --source-remote origin --source-sha FRONT_SHA --to "NEW_COPY"
```

## 2. 创建独立工作树

团队已有库就使用可信副本，包含完整历史和固定标签。仅需新建空原型库时，使用 `python3 scripts/workflow.py init --to "NEW_LIBRARY"`，加 `--apply` 才会初始化并本地提交。先确认本机 Git 已配置本人身份。正式团队库由团队指定，禁止各人各建一个代替共享主线。

产品已确认后，沿用 check 的参数并增加两个核实过的提交和需求编号。远端不可核实只做明确标注的本地草稿。

```text
python3 scripts/workflow.py branch --source "SOURCE" --source-branch master --source-remote origin --prototype "LIB" --prototype-branch main --prototype-remote origin --page src/demo.vue --source-sha FRONT_SHA --prototype-sha PROTO_SHA --requirement REQ-1 --to "NEW_TREE"
```

加 `--apply` 才创建本地 `req/REQ-1` 分支和新工作树。已有分支先核对归属再续用，不能重复建、强制重置或推送。同步和合并按[多人协作规则](prototype.md)办理。只存在普通 Git 库时按项目工具完成等价动作，不在业务仓库初始化原型台账。

## 3. 登记和冻结

优先使用项目已核实兼容的版本工具。包内 `scripts/prototype_manager.py` 可独立管理同格式的库（registry 版本 1），不依赖作者的工具目录。先用 `--help` 查看实际参数。指定 NEW_TREE 或本人独立工作区，不直接改共享主线。登记、冻结和记录事件会写入本地库，通常产生本地提交，冻结还会创建固定标签。不要手改生成的台账、提交个人配置或推送未审批版本。

```text
python3 scripts/prototype_manager.py --root "NEW_TREE" source-bind frontend --path "SOURCE"
python3 scripts/prototype_manager.py --root "NEW_TREE" requirement-add REQ-1 --title "示例需求"
python3 scripts/prototype_manager.py --root "NEW_TREE" project-add demo --name "示例原型" --domain DEMO --source frontend --commit FRONT_SHA --page src/demo.vue --requirement REQ-1 --include src --include index.html
python3 scripts/prototype_manager.py --root "NEW_TREE" freeze demo 0.1.0 --summary "本版已核实的变更"
python3 scripts/prototype_manager.py --root "NEW_TREE" verify
```

- 已有来源用 source-bind，新库首次登记来源改用 `source-add frontend --name "示例前端" --path "SOURCE"`。frontend 为示例来源 ID，需换成真实登记 ID。新机器需要重新绑定实际使用的仓库，完整 verify 需要所有已登记来源。绑定仅保存在被 Git 忽略的 local.config.json，不能复制别人的配置。
- 已有需求或项目跳过相应新增命令。修改区为 `prototypes/demo/workspace/`，应在 freeze 前完成文件、交互检查和模拟数据审查。冻结至少包含一个 Vue 单文件组件。旧稿用 `restore demo 0.1.0 --to "NEW_DRAFT"` 恢复到新目录。用 `diff demo 0.1.0 0.2.0 --details` 查看差异。
- 新版本默认继承父版本的需求和来源。必要时显式指定 `--parent`、`--source`、`--commit`、全部 `--page`、全部 `--requirement`。核对新版本标签、快照与登记。已有真实证据时才用 event 记录评审、实现或上线。通过评审后按团队权限合并并保留标签，跟进合并冲突和双方改动回归。

## 4. 禅道与 SVN

1. 按[个人账号核验](identity.md)确认本人登录，检查目标站点、产品、编号、最新修订、权限与已确认稿。指定同步时仅提交已授权变更。创建默认 Story，产品、计划、模块、级别、优先级和评审选项按当前站点核对，不能套用历史示例 ID。正文按[禅道模板](zentao.md)转 HTML，保留未改字段、链接、验收标准和附件。写后回读编号、修订、操作者和变更内容。
2. 需要发布原型时，先核对固定评审版、两条主线和发布范围。原型未上传时保留旧链接，注明待发布。无原型的需求不强行创建目录。用本人有权限的 SVN 客户端先同步并核对最新目录与冲突。
3. 目录采用 `产品-v版本/原型名称/原型名称-v原型版本.html`，产品版本目录的 index.html 使用相对链接，保留其他需求和旧版文件。仅提交已核实的当前文件和索引，禁止整目录夹带。提交后从仓库取回同一修订的两个文件，比对内容、链接和可打开性。
4. 仅在回填也已授权时，再核对本人账号和禅道最新修订，回填固定链接和 SVN 修订号，回读核验。若某一步失败，记录前面实际成功的部分。超时、空响应、会话中断先查变更记录，禁止重复创建或再次上传。提交到 SVN 不表示生产已上线。

有网页、连接器或客户端时可直接按上述步骤执行。需要机器校验或调用已部署的接口时，使用[发布校验与接口](delivery.md)。无适配器仍可离线核验。没有可用写入通道则交付草稿、指定文件和剩余步骤。
