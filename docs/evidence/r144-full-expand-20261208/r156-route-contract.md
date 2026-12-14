# R156 SaaS/DSH 路由契约与发布基线 · 验证记录（2026-12-09）

> 当前 Windows 共享工作树，不是隔离提交树。SaaS 子仓同时存在其他并行线的
> Web 源码与构建产物改动；本记录只覆盖 R156 的路由扫描器、测试入口与文档。
> 未执行 Git commit / push / tag，未改写历史或删除版本节点。

## 1. 问题与归因

额外运行 `node tests/route-coverage.mjs --strict` 时 EXIT=1，共 **17 处**
“死调用”，全部集中在 DSH 与 `dsh-web.json`。读码确认 Go 网关的
`server.go::handleAPI` 在通用 `/api/* -> /v1/*` 改写之前截获 `/api/dsh/`，
并由 `handleDshLifecycle` 分派 `session` / `sessions` / `logs` / `status`
与 POST `start` / `stop` / `sync`。因此这些不是缺少后端的按钮，而是扫描器
把 Go DSH 与原生静态资源错误归到 Python `/v1`。

修复前日志 `r156-route-coverage-strict.log`，5413 B，SHA256：

```text
C74218159FDA5B3B09C50E8D8C2E8031F8577F90618E576DCE639D58A24A3F6D
```

## 2. 实现与正负自测

新增 `tests/route_contract.mjs`，按真实处理域分类：

- `/api/dsh/<action>` 与 `api.*('/dsh/<action>')` → Go DSH；
- 普通 `/api/*` 与 `api.*('/workspaces/...')` → Python `/v1`；
- `/admin/*` → Go 管理路由；
- 原生 `fetch('/<file>')` → 静态资源；
- 绝对 URL、`mailto:`、`data:`、`blob:`、协议相对 URL 不猜成内部接口。

`route-coverage.mjs` 使用该分类器；DSH 按 action 存在性校验，静态文件查
`web/public` 与 `gateway/public`。`/dsh-web.json` 仅在
`tools/dsh-ui-start.ps1` 含明确生产者时按运行时生成文件认可。
`run-all.mjs` 对 `route-coverage.mjs` 显式传 `--strict`，其他用例参数不变。

自测 `route-coverage-contract-check.test.mjs` 共 **12/12**，包括：

1. 分类正例与普通 `/v1` 不被放宽；
2. 未知 DSH action 失败，不能整族豁免；
3. DSH 动作表与 `server.go` 只读分支比对；
4. 临时 Web 根运行真实主扫描器：未知 action、缺失静态文件均 EXIT=1；
5. 真实 `status` 正例 EXIT=0。

日志 `r156-route-contract-selftest.log`，798 B，SHA256：

```text
9C0B2C843C64155E52D75DB9409109B0AC4B405A39B20B1D920B0E258A276E2F
```

开发中间态曾剩 `/dsh-web.json` 1 处；修正生产者匹配后归零。中间态日志
`r156-route-coverage-after.log`，3925 B，SHA256：

```text
A4EBB6C725343170AF0B162FC000D3ADEC47641430F60F9E6657A2328D9AF5D7
```

## 3. 最终实测

| 命令/结果 | EXIT | 日志 | SHA256 |
|---|---:|---|---|
| `node tests/route-coverage.mjs --strict`：死调用 0 | 0 | `r156-route-coverage-green.log`（3846 B） | `B4179468730B46A7C9E448845795C715415F0999768DCBEDF1DB1E75C5620D80` |
| SaaS `node tests/run-all.mjs`：14/14 | 0 | `r156-saas-run-all-green.log`（33497 B） | `921DD5C3727A6669811E0A4134A1208D5AB8CE376ED0CFDEA8BCA9D8081818EB` |
| `vue-tsc --noEmit` | 0 | `r156-saas-typecheck.log`（57 B） | `4AD9C52841B771B07386DCC7FE99C7CFBF5A1383486553CE6B646E435BD4FDB4` |
| Go `go test ./...` | 0 | `r156-gateway-go-test.log`（337 B） | `67935B9D224E5C3A3369C4614EB6639A01F34B96FEB0C2ACD32842E20FB85A3A` |
| Go `go vet ./...` | 0 | `r156-gateway-go-vet.log`（0 B） | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` |
| 隔离 Vite build：3.17s | 0 | `r156-web-build-isolated.log`（13216 B） | `165DBF2F357248A01646A348A74D9B26C406486DA8318A6B5617B422A1A22036` |

`r156-route-coverage-green2.log` 与 `r156-route-coverage-green.log` 大小及
SHA256 相同，是同一最终结果的重复采集；`r156-saas-run-all-after.log` 是
最终全绿前的中间采集，不作为 14/14 的最终证据。

隔离构建使用 `runtime/tmp/r156-vite.config.mjs` 与
`runtime/tmp/r156-web-dist`，未覆盖 `gateway/public`，因此没有把本批验证
冒充为前端产物已发布或真实浏览器已验收。

## 4. 非死调用与未验证边界

最终报告仍列出：

- B1：8 条 CLI 在用但无 Web 直接入口；
- B2：1 条仅 demo 引用；
- B3：29 条 Web/CLI 均未调用的候选死路由；
- C：5 条网关管理路由无前端入口。

这些是“入口或外部调用待裁决”，不是“前端调用不存在后端”。本批没有删除
路由、补产品页面或改变 DSH 运行时。未做真实浏览器点击、SSE、DSH 启停、
会话导入、三平台安装包、FULL 模型组或干净提交树复验；无新增用户可见文案，
因此无 i18n key；无新增运行时依赖或 API 协议变更。
