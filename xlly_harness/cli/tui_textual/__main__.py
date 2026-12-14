"""`python -m xlly_harness.cli.tui_textual` 的入口。"""
from .app import XllyTUI

if __name__ == "__main__":
    XllyTUI().run()
