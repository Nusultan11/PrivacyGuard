"""Content-free Workspace failures."""


class ProtectionError(Exception):
    """A stable, content-free code; `messages.explain` turns it into plain language."""

    def __init__(self, code: str, details: tuple[str, ...] = ()) -> None:
        self.code = code
        self.details = details
        super().__init__(code)
