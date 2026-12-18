from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_fields import RecordExtractionFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approvals import ToolApprovals
from swiss_ai_hub.agent.context.run.run_context import RunContext


class ExtractionConfirmation:
    """Whether a run asks the user to confirm an extraction (the request form, and the sample of a large selection)
    before reading.

    Only a profile that turned `confirm_request` on asks, and never in a run another agent asked as a tool: nobody sees
    that run, and the dispatcher fails it as soon as it asks. Every other run extracts what it read from the request,
    within the profile's boundary and ceiling.
    """

    @staticmethod
    async def asks(config: RecordExtractionFields, run_context: RunContext) -> bool:
        if config.record_extraction.confirm_request is not True:
            return False
        return not await ToolApprovals.nobody_to_ask(run_context)
