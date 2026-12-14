# R175 history_db 生命周期与 ASGI 完整关停 · 验证记录（2026-12-12）

> 当前 Windows 共享工作树，非锁定提交树。修改
> `storage/history_db.py`、`server/app.py`、`server/asgi.py`、
> `tests/wal_checkpoint_test.py`、`tests/server_asgi_test.py`、
> `tests/_tmpclean.py`。未提交/push/tag。

## 1. 问题

`history_db` 使用独立 `_CONN/_CONN_PATH`，不在通用 `sqlite_conn` 池，
此前没有公开 `close()`。R172 只在测试 `_tmpclean` 中直接清理其全局连接；
生产 `_serve_shutdown` 关闭通用池、events.db、user_model，却未关闭
history_db。ASGI `serve()` 的 finally 更只停回合和 worker，遗漏全部存储
关闭与 superagent 宿主收尾。

## 2. RED

`wal_checkpoint_test.py` 新增 history 写入、WAL、close、数据完整、重开与
app 源码接线检查。首次运行 **17/22、5 红**：

```text
ok history_db 写入成功
ok history_db 写入后产生独立 -wal
X  history_db 提供幂等 close() 并清空全局连接
X  关闭 history_db 后 -wal 消失 ... close() 尚不存在
X  关闭后 history_db 主库数据完整 ... 未执行
X  close 后 _conn() 会建立新连接 ... 未执行
X  app.py 关停路径也关闭 history_db
```

日志 `r175-wal-red.log`，1507 B，SHA256：

```text
5939817149B7FE456EE8DB95D0275B0FBBDE7B43AEB503B08FA6A6FF8799DF28
```

ASGI 另加“finally 复用 `_app._serve_shutdown()`”契约断言，修改前单独
运行 `server_asgi_test.py` 仅该项失败、其余通过，rc=1。日志
`r175-asgi-red.log`，4509 B，SHA256
`FF38AA9D90EB69B38997132449D0FCBA4855EF57E992DE88E863B1B29B9C97FE`。

## 3. 修复

- `history_db.close()`：在 `_LOCK` 内取出连接、清空 `_CONN/_CONN_PATH`，
  再关闭；重复调用安全，之后 `_conn()` 可按当前路径重建。
- `_serve_shutdown()`：在 events.db 后、user_model 前调用
  `history_db.close()`，单项异常仍由 quiet 记录且不阻断后续关停。
- `_tmpclean.close_quiet()` 改用公开 `history_db.close()`，不再操作私有
  全局变量。
- ASGI `serve()` finally 改为复用 `_app._serve_shutdown()`，外层保留
  异常兜底；不再只停回合/worker。

未改 messages 表结构、读写 SQL、JSON 冗余策略或 API。

## 4. GREEN 与行为证据

WAL 最终 **23/23 checks passed**，覆盖：

- 关闭后 `history.db-wal` 消失；
- 新 SQLite 连接能读到 `history-wal-probe`；
- 重复 close 不抛；
- close 后 save 触发新连接；
- app 源码接线存在；
- 真实 `_serve_shutdown()` 后 `_CONN is None`，重复执行不抛。

真实 shutdown 行为测试只 mock `_stop_turns_on_shutdown`、
`_stop_background_workers` 与 `routes_superagent.shutdown`，通用 SQLite、
events、history、user_model 关闭均真实执行。独立探针日志
`r175-shutdown-behavior.log`，45 B，SHA256
`09CC63DB90FBBDED7BCAFC65635DA401E9375D105284379EDACAAA4B868AE340`。

`server_asgi_test.py` 修改后通过，日志 `r175-asgi-green.log`，4547 B，
SHA256
`34B389E48D9FBFD93F3D43C0524B98CA9836AA97A57EE0A7605FBCFCD31B555B`。
本机 C 段按既有规则为 ENV-MISSING（`httpx2|httpx` 后端不可用），因此
不宣称 TestClient 在线分支已验证。

以下 12 个套件单独执行均 EXIT=0：redaction、p0_regression、
storage_consistency、cli_history、agents_lang_handoff、arch_cli、
session_manager、test_session_manager、server_concurrency、server_security、
routes_smoke、audit_tmp_cleanup。

py_compile（history/app/asgi/wal/asgi_test/_tmpclean）与 CRLF 感知
`git diff --check` 均 EXIT=0。

## 5. 边界

- ASGI 验证是“源码调用契约 + 复用已真实执行的 shutdown 函数”，没有启动
  uvicorn 做进程级 Ctrl+C；不能冒充完整 ASGI 生命周期 E2E。
- 未验证真实进程 kill、崩溃恢复、三平台真机/安装包、FULL、干净树。
- `cot/store.py` 等其他独立连接未在本批处理；T823 临时目录家族未完成。
- 无 UI 文案、i18n key、第三方依赖或数据库 schema 变化。

## 6. 完整 QUICK：577/577

R175 最终字节状态完整 QUICK **577/577 rc=0**：`ok=true / total=577 /
unique=577 / bad=0`，控制台 577 行与 JSON 顺序一致。日志
`r175-quick577.log`，181483 B，SHA256：

```text
3E0F492FCF09264DA8A4D1B4EF3763D10F5887B7A8893B0ED148BF3CA018942B
```

重点读数：WAL 0.7s、ASGI 0.4s（含既有 skip 标记）、清理 64.5s、
superagent 8.9s、static 112.1s、audit_cli 57.2s，均 rc=0。
