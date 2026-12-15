import abc


class AbstractStreamTopicManager(abc.ABC):
    @abc.abstractmethod
    def get_stream(self) -> tuple[str, str]:
        pass

    @abc.abstractmethod
    def get_subject_for_all_control_events(self) -> str:
        pass

    def get_subject_for_control_events_of_execution_context(self, execution_context_id: str) -> str:
        """
        The control events of one run or walkthrough, which an event store loads on its own when the run started
        before the store's replay. Only the streams that fill an event store (agents, processes) support it.
        """
        raise NotImplementedError(f"{type(self).__name__} streams do not fill an event store")
