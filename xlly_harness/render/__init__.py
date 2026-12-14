"""渲染层。

目前只有一条支线：``graphics``（终端字符图形，A 路线 = 矢量/数据 → 盲文点阵）。
本包不做启动期导入，调用方按需 ``from .render.graphics import ...``，
避免 TUI 冷启动就驮上 SVG 解析器。
"""
