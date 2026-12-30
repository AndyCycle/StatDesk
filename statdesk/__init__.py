"""StatDesk 研衡 · 本地生物统计工作台。"""

VERSION = "2.0.0"


class DeskError(Exception):
    """An actionable message that can be shown to the operator."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status
