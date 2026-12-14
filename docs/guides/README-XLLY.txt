XLLY 项目备份（2026-10-01）
============================

交接文档请读：xlly-backup-20261001/HANDOFF-OTG.md

目录：
  xlly-backup-20261001/
    ├── xlly-harness/     Agent 本体（Python）
    ├── xlly-saas/      Web 前端 + Go 网关
    ├── xlly-runtime/   运行时数据（配置/记忆/技能/会话）
    ├── boot/           可移动启动层（设备识别/适配器，入口 entry/run_*.bat|sh|command）
    ├── data/           启动层配置与缓存（config/*.toml）
    ├── runtime/        便携依赖（py-libs，PYTHONPATH 隔离）
    ├── docs/           调研文档（RESEARCH.md）
    └── HANDOFF-OTG.md  交接文档（先读这个）

注意：U 盘是 FAT32，不支持符号链接。
      xlly-saas/web/node_modules/.bin 下 7 个命令入口缺失，
      用前先在该目录执行一次 npm install。
