"""Clear, specific errors so the chatbot can explain what went wrong."""


class AppError(Exception):
    """Base class. The message is safe to show to the user."""


class UnsupportedDocument(AppError):
    pass


class FileTooLarge(AppError):
    pass


class UnreadableDocument(AppError):
    pass


class LLMUnavailable(AppError):
    pass


class LLMError(AppError):
    pass


class ExtractionError(AppError):
    pass
