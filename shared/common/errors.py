class ProblemError(Exception):
    """Lỗi trả ra ngoài theo RFC 9457 (application/problem+json).

    Dùng chung cho mọi nhà cung cấp: adapter nào cũng phải dịch lỗi của mình về đây, để
    client của service luôn nhận cùng một kiểu lỗi dù phía sau là Goong hay Google.
    """

    def __init__(self, status: int, title: str, detail: str, type_: str = "about:blank"):
        super().__init__(detail)
        self.status = status
        self.title = title
        self.detail = detail
        self.type = type_
