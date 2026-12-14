# R146 WebUI full 消费验证（2026-12-08）

工作目录：`e:\xlly-portable\xlly-saas` 与 `...\xlly-saas\web`。

## 1. 事件映射 RED

命令：`node tests/chat-tool-full.test.mjs`（SaaS 根）

```text
ok  preview 仍保存摘要  截断预览
X   full 保存到工具 item（当前实现应 RED）
ok  结果完成且按 preview 判定成败
X   旧事件缺 full 时为空串，展示层可回退 preview

2 项失败
WEB_FULL_RED_EXIT=1
```

## 2. 事件映射 GREEN

```text
ok  preview 仍保存摘要  截断预览
ok  full 保存到工具 item  "完整结果\n第二行"
ok  结果完成且按 preview 判定成败
ok  旧事件缺 full 时为空串，展示层可回退 preview

全部通过
WEB_FULL_EXIT=0
```

## 3. 类型检查

在 `xlly-saas/web`：`npm run typecheck` → `vue-tsc --noEmit`，EXIT=0。

## 4. 生产构建（临时 outDir，不覆盖 gateway/public）

使用临时 Vite 配置（绝对导入本机 `web/node_modules/vite` 与 plugin-vue，
alias `@` 指向 `web/src`），输出：

```text
C:\Users\<user>\AppData\Local\Temp\xlly-web-fullbuild-ec13c8fb5c614d7da611b8af081847f8\dist
✓ 241 modules transformed.
✓ built in 4.57s
WEB_BUILD_EXIT=0
```

第一次临时配置因从系统临时目录解析不到 `vite` 而 ERR_MODULE_NOT_FOUND；
改为绝对导入后成功。该失败是配置路径问题，不是源码编译错误。

## 5. 全量前端测试

`node tests/run-all.mjs`：11/12 个测试文件通过，唯一失败
`web-alignment.test.mjs` 的两项：

- `XLLY 有 /v1/workspaces/files（dirs-first + 越界拒绝）`
- `后端二进制文件拒绝预览（有回归）`

这两项检查 Python 后端路由/源码与 `tests/workspace_files_test.py`，
与本次 chat 组件无关。未修改它们，也未据此宣称前端全绿。

## 6. 未验证

- 未做真实浏览器点击、真实网关 SSE、移动端视觉/触控验证。
- 未重建 `gateway/public`，避免覆盖该子仓已有的大量未提交 hash 产物。
- 未运行 Go 网关测试或跨平台安装包构建。