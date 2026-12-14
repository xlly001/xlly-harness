# web 包：**已退役**，仅保留为路径锚点。
#
# [2026-10-04 变更] 本项目决定只保留 xlly-saas 一套 Web 界面
# （Vue 3 + Go 网关，默认 8780）。因此删除：
#   · static/        自带的 stdlib Web 页面（13 个文件，含 app.js / manage.html /
#                    events.html / workflows.html / schedule.html / logs.html …）
#   · sw.js          PWA Service Worker
#   · server.py      更早一代的独立 Web 服务（早已弃用）
# 能力去向：
#   · 对话 / 会话 / 设置 / 技能 / 工具 / 任务 / 记忆 / 规则 / 轨迹 / 用量
#     —— 原本 saas 就有；
#   · 工作流 / 定时任务 / 日志 —— 本轮新增三个 saas 页面
#     （web/src/views/{WorkflowsView,ScheduleView,LogsView}.vue）。
#
# 为什么这个空包还留着：server/__init__.py 的 static_dir() 会拼出
# xlly_harness/web/static 这个路径。目录不存在时 server/app.py 的
# _resolve_static() 返回 None，访问 / 会得到 _web_moved() 的迁移说明页
# （而不是裸 404）。保留 __init__.py 是为了让这条路径仍然良构、也便于
# 将来若再需要放静态资源时有落点。
#
# 旧页面的留档：U 盘根的 archive/retired-web/xlly_harness-web-static/
# （其中 app.js / index.html / style.css 在删除前还有未提交的本地改动，
#  git 里没有，只存在于这份归档里）。
