"""业务异常类型。"""


class MesDataUnavailableError(Exception):
    """MES 数据源不可用且禁止 Mock 回退时抛出。"""
