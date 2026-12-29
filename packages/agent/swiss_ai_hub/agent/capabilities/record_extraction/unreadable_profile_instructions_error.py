class UnreadableProfileInstructionsError(RuntimeError):
    """The model gave no usable reading of the profile's instructions, so the condition they may set is unknown and no
    document is read. Kept apart from an unreadable request, which the user can fix by rewording it."""
