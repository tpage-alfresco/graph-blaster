"""Exceptions for the safe Python-subset interpreter."""


class SandboxError(Exception):
    """Source rejected before it ever ran (syntax error or forbidden construct)."""

    def __init__(self, message, line=None, filename=None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.filename = filename

    def __str__(self):
        if not self.filename:
            return self.message
        where = self.filename + (f" line {self.line}" if self.line else "")
        return f"{where}: {self.message}"


class _Fatal(BaseException):
    """Base for failures that ship code must not be able to catch with try/except."""


class BudgetExceeded(_Fatal):
    """The ship used up its step budget, recursion depth or size limits."""


class Violation(_Fatal):
    """The ship tried to do something the sandbox does not allow at runtime."""
