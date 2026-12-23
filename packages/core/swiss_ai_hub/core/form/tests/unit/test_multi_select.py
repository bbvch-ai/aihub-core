import pytest

from swiss_ai_hub.core.form.elements.multi_select import MultiSelect
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.i18n.locale_string import LocaleString

pytestmark = pytest.mark.unit


def test_option_labels_given_as_locale_strings_are_localized() -> None:
    element = MultiSelect(
        label=LocaleString(en="Types", de="Typen"),
        options=[
            {"label": LocaleString(en="Invoice", de="Rechnung"), "value": "invoice"},
            {"label": "Plain", "value": "plain"},
        ],
        option_label="label",
        option_value="value",
    )

    localized = element.in_locale(LocaleHandler("de"))

    assert localized.options == [{"label": "Rechnung", "value": "invoice"}, {"label": "Plain", "value": "plain"}]
    assert element.options[0]["label"] == LocaleString(en="Invoice", de="Rechnung")
