class RequestFailedError(Exception):
    """The service answered that it could not handle the request, for example because its database did not respond.

    It says nothing about what was asked for, so callers report the service as unavailable, as when it never answers.
    """
