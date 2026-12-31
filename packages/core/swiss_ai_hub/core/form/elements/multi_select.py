from typing import Annotated, Any, Literal, Self

from pydantic import Field

from swiss_ai_hub.core.form.base.prime_vue_element import PrimeVueElement
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.i18n.locale_string import LocaleString


class MultiSelect(PrimeVueElement):
    """https://formkit-primevue.netlify.app/inputs/MultiSelect"""

    formkit: Annotated[Literal["primeMultiSelect"], Field(description="PrimeVue MultiSelect element.")] = (
        "primeMultiSelect"
    )
    disabled: Annotated[bool, Field(description="Whether the input is disabled")] = False
    readonly: Annotated[bool, Field(description="Whether the input is readonly")] = False
    placeholder: Annotated[LocaleString | str | None, Field(description="Placeholder text")] = None
    options: Annotated[list[dict[str, Any]], Field(description="Array of selectable option objects")]
    option_label: Annotated[
        str | None, Field(description="Property name to use as the label of an option", alias="optionLabel")
    ] = None
    option_value: Annotated[
        str | None, Field(description="Property name to use as the value of an option", alias="optionValue")
    ] = None
    filter: Annotated[bool, Field(description="Whether to enable filtering")] = False

    def in_locale(self, t: LocaleHandler) -> Self:
        """Option labels given as `LocaleString` are localized too, as `Select` does."""
        self_copy = super().in_locale(t)
        if isinstance(self_copy.placeholder, LocaleString):
            self_copy.placeholder = t.extract(self_copy.placeholder)
        if self_copy.option_label is not None:
            self_copy.options = [self_copy._localized(option, t) for option in self_copy.options]
        return self_copy

    def _localized(self, option: dict[str, Any], t: LocaleHandler) -> dict[str, Any]:
        label = option.get(self.option_label) if self.option_label else None
        if not isinstance(label, LocaleString):
            return option
        return {**option, self.option_label: t.extract(label)}
