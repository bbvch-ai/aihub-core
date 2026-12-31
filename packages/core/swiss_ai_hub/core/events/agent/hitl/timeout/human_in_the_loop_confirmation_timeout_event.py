from swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_timeout_event import HumanInTheLoopTimeoutEvent


class HumanInTheLoopConfirmationTimeoutEvent(HumanInTheLoopTimeoutEvent):
    """
    A yes/no question went unanswered. Its own class, like its response, so a step waiting for it does not also fire
    when an input or chat question of the same run times out.
    """
