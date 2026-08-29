class ModelNotSupportedError(Exception):
    def __init__(self, model: str, supported: list[str]):
        self.model = model
        self.supported = supported
        super().__init__(f"model {model!r} not supported, choose from {supported}")


class UpstreamHTTPError(Exception):
    def __init__(self, status_code: int, body: str):
        self.status_code = status_code
        self.body = body
        super().__init__(f"upstream returned {status_code}: {body}")


class GatewayStreamError(Exception):
    """流式过程中断：携带已测得的时间（秒）与部分文本，供 router 补发收尾帧。"""

    def __init__(self, message: str, ttft: float | None, total_time: float):
        self.message = message
        self.ttft = ttft
        self.total_time = total_time
        super().__init__(message)
