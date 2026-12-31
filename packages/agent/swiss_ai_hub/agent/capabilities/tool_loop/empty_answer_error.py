class EmptyAnswerError(RuntimeError):
    """The model ended the tool loop without text, and again when asked once more.

    Raised rather than answered, so the run ends in an `ExceptionEvent` every surface shows as a failure: an empty
    reply shows as a finished answer that says nothing.
    """
