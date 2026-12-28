"""UCAS SEP 实用工具包启动入口（终端运行）。"""

from app.ui.main_window import SepToolkitApp


def main() -> None:
    SepToolkitApp().run()


if __name__ == "__main__":
    main()
