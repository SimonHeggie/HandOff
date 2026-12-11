"""Errors that prevent a publication attempt from safely continuing."""


class CaptureInputError(RuntimeError):
    """Retained artwork is missing, ambiguous or fails integrity checks."""


class PublicationSafetyError(RuntimeError):
    """An admission limit or process failure makes continuation unsafe."""


class MissingCaptureInput(CaptureInputError, FileNotFoundError):
    """Required retained file is missing."""
