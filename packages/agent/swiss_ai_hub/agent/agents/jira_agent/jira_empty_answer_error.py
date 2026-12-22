class JiraEmptyAnswerError(RuntimeError):
    """The answer model stopped without writing anything and not at its output limit.

    Raised rather than answered, so the run ends in an `ExceptionEvent` every surface shows as a failure: an empty
    reply would read as an answer that says nothing.
    """
