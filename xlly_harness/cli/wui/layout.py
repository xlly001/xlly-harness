"""layout.py：分区布局与 resize 重排。

分区（对应用户给的参考图：上主画面 / 下输入框 / 左 agent 输出 / 右任务面板）：

    ┌──────────────────────────┬────────────┐
    │  main（agent 输出，左）  │  plan      │
    │                          ├────────────┤
    │                          │  todos     │
    │                          ├────────────┤
    │                          │  tasks     │
    ├──────────────────────────┴────────────┤
    │  input（Composer，下）                 │
    ├───────────────────────────────────────┤
    │  status（底部状态栏）                  │
    └───────────────────────────────────────┘

三档宽度（延续规格）：
    cols >= 80  右侧任务栏显示（宽度按比例，24..40 列）
    60 <= cols < 80  不显示右侧栏，main 占满
    cols < 60   紧凑：无右侧栏 + composer 去边框（状态栏紧贴输入框上方）

区域坐标一律为 (row, col, height, width)，**1 基**，与 ANSI CUP 一致。
"""
from __future__ import annotations

RIGHT_MIN_COLS = 80
NARROW_MIN_COLS = 60
RIGHT_MIN_W = 24
RIGHT_MAX_W = 40
INPUT_ROWS = 3          # Composer 高度
STATUS_ROWS = 1


class Layout:
    def __init__(self, cols: int = 80, rows: int = 24):
        self.resize(cols, rows)

    def resize(self, cols: int, rows: int) -> None:
        self.cols = max(20, int(cols))
        self.rows = max(8, int(rows))
        self.compact = self.cols < NARROW_MIN_COLS
        self.has_right = self.cols >= RIGHT_MIN_COLS

        ui = STATUS_ROWS + INPUT_ROWS
        # UI 区最多占一半，避免小窗口把主区挤没
        if self.rows - ui < 4:
            ui = max(2, self.rows // 2)
            self.input_h = max(1, ui - STATUS_ROWS)
            self.status_h = ui - self.input_h
        else:
            self.status_h = STATUS_ROWS
            self.input_h = INPUT_ROWS
        self.ui_h = self.status_h + self.input_h
        self.body_rows = max(1, self.rows - self.ui_h)

        if self.has_right:
            w = int(round(self.cols * 0.30))
            self.right_w = max(RIGHT_MIN_W, min(RIGHT_MAX_W, w))
            # 别把主区挤到 30 列以下
            if self.cols - self.right_w < 30:
                self.right_w = max(16, self.cols - 30)
            self.main_w = self.cols - self.right_w
        else:
            self.right_w = 0
            self.main_w = self.cols

        self._zones = self._build()

    # -- 分区计算 --
    def _build(self) -> dict:
        z = {}
        r0 = 1
        z["main"] = (r0, 1, self.body_rows, self.main_w)

        if self.has_right:
            c1 = self.main_w + 1
            h1, h2, h3 = self._split_right(self.body_rows)
            z["plan"] = (r0, c1, h1, self.right_w)
            z["todos"] = (r0 + h1, c1, h2, self.right_w)
            z["tasks"] = (r0 + h1 + h2, c1, h3, self.right_w)
        else:
            z["plan"] = None
            z["todos"] = None
            z["tasks"] = None

        row = r0 + self.body_rows
        if self.status_h > 0:
            z["status"] = (row, 1, self.status_h, self.cols)
            row += self.status_h
        else:
            z["status"] = None
        z["input"] = (row, 1, self.input_h, self.cols)
        return z

    @staticmethod
    def _split_right(body_rows: int) -> tuple:
        """右侧三块的高度，保证合计正好等于 body_rows，且每块 >= 1。

        参考图里 Plan 最矮、Todos/Tasks 稍高，这里按 1:2:1 左右的分配靠拢。
        """
        n = max(1, body_rows)
        if n < 6:
            base = n // 3
            h = [base, base, base]
            for i in (2, 1, 0):
                if h[0] + h[1] + h[2] < n:
                    h[i] += 1
            return tuple(max(1, x) for x in h)
        h1 = max(3, n // 4)
        h2 = max(3, (n - h1) // 2)
        h3 = n - h1 - h2
        if h3 < 3:
            h3 = 3
            h2 = n - h1 - h3
        return (h1, max(3, h2), h3)

    # -- 对外 --
    def zones(self) -> dict:
        return dict(self._zones)

    def zone(self, name: str):
        return self._zones.get(name)

    def describe(self) -> list:
        out = [
            f"size      : {self.cols}x{self.rows}",
            f"compact   : {self.compact}",
            f"right     : {'on' if self.has_right else 'off'} (w={self.right_w})",
            f"body_rows : {self.body_rows}",
            f"ui_h      : {self.ui_h}",
        ]
        for name in ("main", "plan", "todos", "tasks", "status", "input"):
            z = self._zones.get(name)
            if z is None:
                out.append(f"{name:10s}: -")
            else:
                r, c, h, w = z
                out.append(f"{name:10s}: r{r} c{c} {h}x{w}")
        return out