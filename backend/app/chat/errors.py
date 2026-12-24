class ChatError(Exception):
    """Error yang boleh dilihat klien: kode stabil + pesan ramah (Bahasa Indonesia)."""

    def __init__(
        self, code: str, message: str, *, status: int, retry_after_s: int | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retry_after_s = retry_after_s
