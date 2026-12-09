# 砾港客运·失物公告增量台

砾港客运 12 名问询和值班人员每天按站点导入乘客遗失物。过去在共享表登记，已领回的通勤袋晚一班才撤下，普通查询还可能看到用于验明物主的特殊标记。站务需要按公告日龄查找可认领物品，并在交还取消时及时补发。

交接结果为仅含公开线索的失物检索及随实物交还即时撤发的领回凭证。

## 本地运行

使用 Python 3.11.2。应用只依赖标准库，SQLite 以 WAL 模式保存状态。
在新数据文件上运行演示。命令接受 JSON 文件，也可使用 `-` 从标准输入读取。

```sh
export CATALOG_DB=data/example.sqlite3
python3 -m app seed
python3 -m app demo
python3 -m app --actor demo-viewer --role viewer search examples/query.json
python3 -m app --actor demo-viewer --role viewer search examples/dirty-query.json
python3 -m app operate examples/operation.json --key sample-operation
python3 -m app --actor demo-viewer --role viewer search examples/after-query.json
python3 -m app deltas --limit 4
python3 -m unittest
```

正常样例首条结果为 `BP-104`。异常样例结果为空或需澄清。
可在已配置 pytest 的测试环境中运行 `pytest -q`。

## 两万条规模与中文整句检索

三站公告累积到两万条后，乘客用一整句描述公开的包型、颜色和破损位置（例如“北门站捡到一只雾蓝色菱格双肩包，侧袋有一处撕裂”）也能命中目标公告并排在前十二项；只输入“背包”或“雨伞”时，结果按类别线索硬过滤，不会混入其他类别。

- 中文检索与 `app/postings.py` 的版本化倒排词项共用同一套分词（NFKC、小写化、CJK 邻接二元组 + 拉丁词），整句中的颜色/包型/破损二元组与公告公开字段重叠即获得排序证据；物主凭据 `proof` 等私有字段永远不进索引、不进响应。
- `app/domain/categories.py` 维护包型/雨具等中英类别线索；查询无歧义命中单一类别时自动施加类别过滤，显式 `category` 参数优先。
- 检索请求固定读取当前 `live` 代次：SQLite 读事务快照、该代次倒排表与快照正文同属一个发布版本；`app/index_cache.py` 为每个已发布代次维护有界 LRU 的编译索引（词项整数化、字段权重预计算、单飞构建），发布成功后在同一事务内预热，发布失败整体回滚、旧代次继续可用。
- 用确定性夹具本地核验（构建 20,000 条噪声公告 + 1 条唯一线索目标，并内建句子/背包/雨伞三项自检）：

```sh
python3 -m app --db /tmp/catalog-scale.sqlite3 scale --records 20000
python3 -m pytest tests/test_scale_search.py -q
```

在本机（10 核容器）实测：进程内稳态检索 p95 约 25ms，HTTP 顺序检索 p95 约 18ms，16 并发突发 p95 低于 300ms；两万条目录的服务进程峰值 RSS 约 100–190MiB，均满足 p95 ≤ 300ms、峰值内存 ≤ 400MiB。

## 业务流程

- 07:40 向站务公布北门与总站的公开线索和接收分钟。
- 08:05 乘客搜索 navy bag，按站点和遗落时段验证候选。
- 08:10 乘客提交两项仅物主知晓的凭据，由问询员核对回执。
- 08:40 柜台复核现场交还，核销 RK-132 后不再返回 BP-104。
- 09:00 对签领被误录的公告填写复核记录，由值班主管重开。
- 09:15 索引增量更新后重跑检索，查看同站其他公告是否仍可见。

## HTTP 服务

通过环境变量传入三枚不同、长度至少 24 位的 ASCII 令牌。
`viewer` 可查询和反馈，`editor` 可导入和预演，`publisher` 可发布、回滚和审计。
`CATALOG_DB` 指定本地 SQLite 文件。`CATALOG_PORT` 可覆盖 Compose 的宿主机端口。

```sh
export CATALOG_VIEWER_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export CATALOG_EDITOR_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export CATALOG_PUBLISHER_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
docker compose up --build -d
```

默认 Compose 端口为 19811，健康检查为 `/healthz`。本地可运行 `python3 -m app serve --seed`。
可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)。

## 目录结构

```text
app/                  Python 应用入口、命令和 HTTP 服务
  access.py           三角色授权与请求身份
  cli*.py             JSON 子命令、输入解析和错误退出
  http_api.py         ThreadingHTTPServer 与请求并发上限
  protocol.py         版本化 HTTP 路由及 JSON 请求边界
  db.py / schema.py   SQLite WAL 初始化、事务和表约束
  inventory.py        有序输入、软撤回与草稿快照
  postings.py         版本化倒排词项及增量更新
  index_cache.py      按发布代次有界缓存的编译检索索引与单飞构建
  releases.py         发布代次、校验与回滚
  release_checks.py   样例预演及校验签名
  search.py           请求读取固定代次并分发给领域引擎
  mutations.py        在同一事务内执行领域操作和重新发布
  feedback.py        曝光与反馈登记
  journal.py         幂等回执和审计事件
  domain/            本业务查询、写入规则与演示数据
    contracts.py    项目约定、演示数据和可用操作
    categories.py   中英公开类别线索与类别纯度过滤
    scale_data.py   两万条三站中文规模夹具与加载器
    engine.py       在线检索、相关性门槛与答案选择
    workflow.py     业务变更校验及生成记录变更
    bulletin.py      查询和写入共用的业务规则
tests/               unittest 业务规则、并发、发布与端到端测试
  test_scale_search.py 两万条正确性、p95、并发版本隔离与发布失败回滚
examples/            正常查询、异常查询和上线操作 JSON
docs/                HTTP 合约和发布运行说明
Dockerfile           固定到 Python 3.11.2 的基础镜像
compose.yaml         API 服务和 SQLite 命名卷
requirements.txt     空依赖清单
pyproject.toml       工程元数据和可选 pytest 发现配置
```
