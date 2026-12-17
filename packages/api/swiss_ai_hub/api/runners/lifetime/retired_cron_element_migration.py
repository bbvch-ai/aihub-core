from swiss_ai_hub.core.persistence.agents import AgentClassEntity

RETIRED_CRON_ELEMENT = "cronInput"


class RetiredCronElementMigration:
    """Removes the retired `cronInput` element from the forms discovery stored before #2655.

    A schedule is no longer part of a profile's form, and the element type is gone. A class form stored before the
    upgrade still lists it, and reading such a form fails validation, which stops the API at its first read of stored
    forms (`ConfigSecrets.ensure_key_for_stored_secrets`) before any agent is discovered again. An agent still on the
    old image cannot store it again: its discovery answer no longer parses, so the class stays offline until it is
    replaced.

    Only top-level elements are removed, because that is the only place the element ever was: `AgentConfig` declared
    `cron` as a top-level field, discovery published it at the top of the form, and no blueprint used the element.
    """

    @staticmethod
    async def run() -> int:
        """Strips the element from every stored class form; returns how many classes changed."""
        return await AgentClassEntity.remove_form_elements_of_type(RETIRED_CRON_ELEMENT)
