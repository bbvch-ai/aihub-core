"""End-to-end tests of the pii-anonymisation guardrail through a real LiteLLM proxy and the real Presidio analyzer.

NOT part of a CI `make test` scope: they start Docker containers (analyzer, LiteLLM, echo model) on port 4199.

    uv run pytest infra/deployment/tests/pii_guardrail/ -v

The LiteLLM config is built from the generated gateway config (infra/configs/litellm), so the guardrail block under
test is the one that ships. Two echo models stand in for providers: one external, one hosted inside the deployment.
"""

import json
import re
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
OUT = HERE / "out"
RECEIVED = OUT / "received.jsonl"
PROXY = "http://localhost:4199"
# The same gateway with PII_ANONYMISE_EXTERNAL_MODELS=false.
SWITCH_OFF_PROXY = "http://localhost:4198"
MASTER_KEY = "sk-e2e"
PII = ["Reto Wyss", "756.1234.5678.97", "CH93 0076 2011 6238 5295 7", "Seefeldstrasse 18, 8008 Zürich"]
PROMPT = (
    "Patient Reto Wyss, AHV 756.1234.5678.97, wohnt an der Seefeldstrasse 18, 8008 Zürich. "
    "IBAN CH93 0076 2011 6238 5295 7."
)
TOKEN = re.compile(r"<[A-Z][A-Z_]*_\d+>")


def image(key: str) -> str:
    tags = yaml.safe_load((REPO / "infra/deployment/compose-config.yml").read_text(encoding="utf-8"))["image_tags"]
    return f"ghcr.io/bbvch-ai/aihub-core/{tags[key]}"


def write_config() -> None:
    gateway = yaml.safe_load(
        (REPO / "infra/configs/litellm/litellm-config.infomaniak.dev.yml").read_text(encoding="utf-8")
    )
    echo = {"model": "openai/echo", "api_base": "http://echo:8000/v1", "api_key": "dummy"}
    config = {
        "model_list": [
            {
                "model_name": "echo-external",
                "litellm_params": echo,
                "model_info": {"mode": "chat", "aihub_hosting_location": "swiss_cloud"},
            },
            {
                "model_name": "echo-local",
                "litellm_params": echo,
                "model_info": {"mode": "chat", "aihub_hosting_location": "local"},
            },
        ],
        "guardrails": gateway["guardrails"],
        "general_settings": {"master_key": MASTER_KEY},
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "litellm-config.yml").write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")


def compose(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = {"ANALYZER_IMAGE": image("presidio_analyzer"), "LITELLM_IMAGE": image("litellm")}
    return subprocess.run(
        ["docker", "compose", "-f", str(HERE / "docker-compose.yml"), *args],
        check=check,
        capture_output=True,
        text=True,
        env={**__import__("os").environ, **env},
    )


@pytest.fixture(scope="session", autouse=True)
def stack() -> Iterator[None]:
    write_config()
    RECEIVED.write_text("", encoding="utf-8")
    compose("up", "-d", "--wait", "--wait-timeout", "600")
    yield
    compose("down", check=False)


def received() -> list[list[dict]]:
    return [json.loads(line)["messages"] for line in RECEIVED.read_text(encoding="utf-8").splitlines() if line]


def chat(model: str, content: str, proxy: str = PROXY, **extra) -> httpx.Response:
    body = {"model": model, "messages": [{"role": "user", "content": content}], **extra}
    return httpx.post(
        f"{proxy}/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {MASTER_KEY}"}, timeout=300
    )


def chat_stream(model: str, content: str, **extra) -> tuple[list[tuple[float, dict]], float]:
    body = {"model": model, "messages": [{"role": "user", "content": content}], "stream": True, **extra}
    started, events = time.perf_counter(), []
    with httpx.stream(
        "POST",
        f"{PROXY}/v1/chat/completions",
        json=body,
        timeout=300,
        headers={"Authorization": f"Bearer {MASTER_KEY}"},
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("data: ") and line != "data: [DONE]":
                events.append((time.perf_counter() - started, json.loads(line[6:])))
    return events, time.perf_counter() - started


def last_prompt_seen() -> str:
    return received()[-1][-1]["content"]


def test_should_send_placeholders_only_and_return_the_values_when_model_is_external() -> None:
    answer = chat("echo-external", PROMPT).json()["choices"][0]["message"]["content"]

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}\nUSER GOT:          {answer}")
    assert not [value for value in PII if value in seen]
    assert TOKEN.search(seen)
    assert answer == PROMPT


def test_should_stream_the_restored_answer_when_model_is_external() -> None:
    events, _ = chat_stream("echo-external", PROMPT)
    texts = [(t, e["choices"][0]["delta"].get("content")) for t, e in events if e["choices"]]
    texts = [(t, text) for t, text in texts if text]

    answer = "".join(text for _, text in texts)
    print(f"\nCHUNKS: {len(texts)}, first text after {texts[0][0]:.2f} s, last after {texts[-1][0]:.2f} s")
    assert answer == PROMPT
    assert len(texts) > 5
    assert texts[0][0] < texts[-1][0]
    assert not [value for value in PII if value in last_prompt_seen()]


def test_should_keep_pronouns_and_field_labels_when_they_surround_personal_data() -> None:
    prompt = (
        "Sie sind ein Assistent und antworten dem Benutzer in seiner Sprache. Schreibe Ihnen eine Mahnung an "
        "Anna Muster, AHV-Nr. 756.9876.5432.10, Bahnhofstrasse 5, 3011 Bern, IBAN CH93 0076 2011 6238 5295 7. "
        "Nenne darin Name, AHV-Nummer, Adresse, Identität und IBAN."
    )

    answer = chat("echo-external", prompt).json()["choices"][0]["message"]["content"]

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}")
    assert seen.startswith("Sie sind ein Assistent und antworten dem Benutzer in seiner Sprache. Schreibe Ihnen")
    assert seen.endswith("Nenne darin Name, AHV-Nummer, Adresse, Identität und IBAN.")
    assert not [
        value
        for value in ["Anna Muster", "756.9876.5432.10", "3011 Bern", "CH93 0076 2011 6238 5295 7"]
        if value in seen
    ]
    assert answer == prompt


def test_should_keep_the_word_assistant_when_a_prompt_describes_the_assistant() -> None:
    prompt = (
        "You classify a user's message to an assistant. Decide what the message is about: the assistant itself, "
        "or the world. User message: please call Anna Muster."
    )

    chat("echo-external", prompt)

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}")
    assert seen.startswith(
        "You classify a user's message to an assistant. Decide what the message is about: the "
        "assistant itself, or the world."
    )
    assert "Anna Muster" not in seen


def test_should_keep_salutations_roles_and_room_numbers_around_a_patient_name() -> None:
    prompt = (
        "Grüezi mitenand. Sehr geehrte Kollegin, die obgenannte Patientin Anna Muster liegt seit Montag in "
        "Zimmer 12, ihr Ehemann ist informiert. Madame, Monsieur, la patiente est en chambre 4."
    )

    chat("echo-external", prompt)

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}")
    assert "Anna Muster" not in seen
    for kept in [
        "Grüezi mitenand.",
        "Sehr geehrte Kollegin,",
        "die obgenannte Patientin",
        "in Zimmer 12, ihr Ehemann ist informiert.",
        "Madame, Monsieur, la patiente est en chambre 4.",
    ]:
        assert kept in seen


@pytest.mark.parametrize(
    ("address", "masked"),
    [
        ("3011 Bern. Nenne", "3011 Bern"),
        ("9000 St. Gallen. Nenne", "9000 St. Gallen"),
        ("2300 La Chaux-de-Fonds. Nenne", "2300 La Chaux-de-Fonds"),
    ],
)
def test_should_end_the_postcode_and_city_at_the_sentence_end(address: str, masked: str) -> None:
    chat("echo-external", f"Anna Muster wohnt an der Bahnhofstrasse 5, {address} ihre Adresse.")

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}")
    assert masked not in seen
    assert re.search(r"<[A-Z_]+_\d+>\. Nenne ihre Adresse\.$", seen)


def test_should_keep_numbered_line_labels_in_a_long_contract() -> None:
    filler = (
        "The contractor shall perform the services with the care of a diligent professional, keep all information "
        "received confidential, and inform the client without delay of any circumstance that may endanger the "
        "timely completion of the work. Clause {n} applies in addition to the general terms and conditions."
    )
    lines = {
        1: "Position 1: Rack server Dell PowerEdge R760, 8900.00 CHF.",
        6: "Position 2: Network switch Cisco C9300, 4200.00 CHF.",
        11: "Position 3: UPS APC Smart-UPS 3000, 1850.00 CHF.",
    }
    contract = "\n\n".join(lines.get(n, filler.format(n=n)) for n in range(12))

    chat("echo-external", contract)

    seen = last_prompt_seen()
    assert [line for line in lines.values() if line not in seen] == []


def tools() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "lookup_patient",
                "description": "Find a patient",
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
            },
        }
    ]


def test_should_restore_tool_call_arguments_when_not_streamed() -> None:
    message = chat("echo-external", 'Suche "Reto Wyss", AHV 756.1234.5678.97', tools=tools()).json()["choices"][0][
        "message"
    ]

    arguments = json.loads(message["tool_calls"][0]["function"]["arguments"])
    print(f"\nPROVIDER RECEIVED: {last_prompt_seen()}\nTOOL ARGUMENTS:    {arguments}")
    assert arguments == {"query": 'Suche "Reto Wyss", AHV 756.1234.5678.97'}
    assert "Reto Wyss" not in last_prompt_seen()


def test_should_restore_tool_call_arguments_when_streamed() -> None:
    events, _ = chat_stream("echo-external", 'Suche "Reto Wyss", AHV 756.1234.5678.97', tools=tools())

    arguments = "".join(
        call["function"].get("arguments") or ""
        for _, e in events
        if e["choices"]
        for call in e["choices"][0]["delta"].get("tool_calls") or []
    )
    assert json.loads(arguments) == {"query": 'Suche "Reto Wyss", AHV 756.1234.5678.97'}


def chat_history(model: str, messages: list[dict], **extra) -> httpx.Response:
    body = {"model": model, "messages": messages, **extra}
    return httpx.post(
        f"{PROXY}/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {MASTER_KEY}"}, timeout=300
    )


TOOL_ARGUMENTS = {"name": "Anna Muster", "email": "anna.muster@example.ch"}


def sent_with_role(role: str) -> dict:
    return next(message for message in received()[-1] if message["role"] == role)


def assistant_tool_call_history(assistant: dict) -> list[dict]:
    return [
        {"role": "user", "content": "Find the patient."},
        assistant,
        {"role": "tool", "tool_call_id": "call-1", "content": '{"found": true}'},
        {"role": "user", "content": "Summarise what you found."},
    ]


def test_should_mask_tool_call_arguments_in_the_history() -> None:
    assistant = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call-1",
                "type": "function",
                "function": {"name": "lookup_patient", "arguments": json.dumps(TOOL_ARGUMENTS)},
            }
        ],
    }

    chat_history("echo-external", assistant_tool_call_history(assistant), tools=tools()).raise_for_status()

    sent = sent_with_role("assistant")["tool_calls"][0]["function"]["arguments"]
    print(f"\nPROVIDER RECEIVED ARGUMENTS: {sent}")
    assert [value for value in TOOL_ARGUMENTS.values() if value in sent] == []
    assert {key: bool(TOKEN.fullmatch(value)) for key, value in json.loads(sent).items()} == {
        "name": True,
        "email": True,
    }


def test_should_mask_legacy_function_call_arguments_in_the_history() -> None:
    assistant = {
        "role": "assistant",
        "content": None,
        "function_call": {"name": "lookup_patient", "arguments": json.dumps(TOOL_ARGUMENTS)},
    }
    messages = [
        *assistant_tool_call_history(assistant)[:2],
        {"role": "function", "name": "lookup_patient", "content": '{"found": true}'},
        {"role": "user", "content": "Summarise what you found."},
    ]

    chat_history("echo-external", messages).raise_for_status()

    seen = json.dumps(received()[-1], ensure_ascii=False)
    print(f"\nPROVIDER RECEIVED: {seen}")
    assert [value for value in TOOL_ARGUMENTS.values() if value in seen] == []


def test_should_use_the_same_placeholder_for_a_value_in_the_text_and_in_tool_call_arguments() -> None:
    assistant = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call-1",
                "type": "function",
                "function": {"name": "lookup_patient", "arguments": json.dumps({"query": "Anna Muster"})},
            }
        ],
    }
    messages = assistant_tool_call_history(assistant)
    messages[0]["content"] = "Find the patient Anna Muster."

    chat_history("echo-external", messages, tools=tools()).raise_for_status()

    in_text = TOKEN.findall(sent_with_role("user")["content"])
    in_arguments = json.loads(sent_with_role("assistant")["tool_calls"][0]["function"]["arguments"])["query"]
    assert in_text == [in_arguments]


def test_should_send_placeholders_only_on_the_turn_after_a_tool_call() -> None:
    first_turn = [{"role": "user", "content": 'Suche "Reto Wyss", AHV 756.1234.5678.97'}]
    message = chat_history("echo-external", first_turn, tools=tools()).json()["choices"][0]["message"]
    restored = json.loads(message["tool_calls"][0]["function"]["arguments"])
    second_turn = [
        *first_turn,
        {"role": "assistant", "content": None, "tool_calls": message["tool_calls"]},
        {"role": "tool", "tool_call_id": message["tool_calls"][0]["id"], "content": '{"found": true}'},
        {"role": "user", "content": "Danke."},
    ]

    chat_history("echo-external", second_turn).raise_for_status()

    seen = json.dumps(received()[-1], ensure_ascii=False)
    print(f"\nCLIENT GOT ARGUMENTS: {restored}\nPROVIDER RECEIVED:   {seen}")
    assert restored == {"query": 'Suche "Reto Wyss", AHV 756.1234.5678.97'}
    assert [value for value in ["Reto Wyss", "756.1234.5678.97"] if value in seen] == []


def test_should_mask_a_name_split_into_fields_and_keep_the_field_names() -> None:
    assistant = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call-1",
                "type": "function",
                "function": {
                    "name": "lookup_patient",
                    "arguments": json.dumps({"first_name": "Anna", "last_name": "Muster", "city": "Bern"}),
                },
            }
        ],
    }

    chat_history("echo-external", assistant_tool_call_history(assistant), tools=tools()).raise_for_status()

    sent = json.loads(sent_with_role("assistant")["tool_calls"][0]["function"]["arguments"])
    print(f"\nPROVIDER RECEIVED ARGUMENTS: {sent}")
    assert list(sent) == ["first_name", "last_name", "city"]
    assert all(TOKEN.fullmatch(value) for value in sent.values())


def test_should_mask_the_reasoning_of_an_earlier_turn() -> None:
    assistant = {
        "role": "assistant",
        "content": "Ich rufe an.",
        "reasoning_content": "The user wants to call Reto Wyss, AHV 756.1234.5678.97.",
    }

    chat_history("echo-external", assistant_tool_call_history(assistant)[:2] + [
        {"role": "user", "content": "Danke."}]).raise_for_status()

    sent = sent_with_role("assistant")
    print(f"\nPROVIDER RECEIVED ASSISTANT: {sent}")
    assert "reasoning_content" in sent
    assert [value for value in ["Reto Wyss", "756.1234.5678.97"] if value in json.dumps(sent, ensure_ascii=False)] == []


def test_should_tell_the_model_what_the_placeholders_are() -> None:
    chat("echo-external", PROMPT).raise_for_status()

    system = sent_with_role("system")["content"]
    print(f"\nPROVIDER RECEIVED SYSTEM: {system}")
    assert "<PERSON_n>" in system
    assert not TOKEN.search(system)


def test_should_not_tell_the_model_about_placeholders_when_nothing_was_masked() -> None:
    chat("echo-external", "Wie spät ist es?").raise_for_status()

    assert [message["role"] for message in received()[-1]] == ["user"]


def test_should_not_anonymise_when_model_is_local() -> None:
    answer = chat("echo-local", PROMPT).json()["choices"][0]["message"]["content"]

    assert last_prompt_seen() == PROMPT
    assert answer == PROMPT


def test_should_anonymise_when_local_model_call_requests_the_guardrail() -> None:
    answer = chat("echo-local", PROMPT, guardrails=["pii-anonymisation"]).json()["choices"][0]["message"]["content"]

    assert not [value for value in PII if value in last_prompt_seen()]
    assert answer == PROMPT


def test_should_anonymise_a_local_model_call_from_an_anonymising_profile() -> None:
    """The agents' own client, inside a step of a profile with anonymisation on, against a model the gateway would
    not anonymise by itself."""
    from llama_index.core.base.llms.types import ChatMessage, MessageRole
    from swiss_ai_hub.core.generative_ai import GatewayGuardrails
    from swiss_ai_hub.core.generative_ai.resources.models.llm.resilient_open_ai_like import ResilientOpenAILike

    llm = ResilientOpenAILike(
        model="echo-local", api_base=f"{PROXY}/v1", api_key=MASTER_KEY, is_chat_model=True, connect_timeout=5.0
    )
    with GatewayGuardrails.requesting(GatewayGuardrails.PII_ANONYMISATION):
        answer = llm.chat([ChatMessage(role=MessageRole.USER, content=PROMPT)]).message.content

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}\nUSER GOT:          {answer}")
    assert not [value for value in PII if value in seen]
    assert answer == PROMPT



def test_should_send_values_to_an_external_model_when_the_switch_is_off() -> None:
    answer = chat("echo-external", PROMPT, proxy=SWITCH_OFF_PROXY).json()["choices"][0]["message"]["content"]

    assert last_prompt_seen() == PROMPT
    assert answer == PROMPT


def test_should_anonymise_an_external_model_call_from_an_anonymising_profile_when_the_switch_is_off() -> None:
    from llama_index.core.base.llms.types import ChatMessage, MessageRole
    from swiss_ai_hub.core.generative_ai import GatewayGuardrails
    from swiss_ai_hub.core.generative_ai.resources.models.llm.resilient_open_ai_like import ResilientOpenAILike

    llm = ResilientOpenAILike(
        model="echo-external", api_base=f"{SWITCH_OFF_PROXY}/v1", api_key=MASTER_KEY, is_chat_model=True,
        connect_timeout=5.0
    )
    with GatewayGuardrails.requesting(GatewayGuardrails.PII_ANONYMISATION):
        answer = llm.chat([ChatMessage(role=MessageRole.USER, content=PROMPT)]).message.content

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}\nUSER GOT:          {answer}")
    assert not [value for value in PII if value in seen]
    assert answer == PROMPT

def test_should_keep_hand_made_placeholder_when_a_new_person_is_detected() -> None:
    prompt = "Brief an <PERSON_1>, Kopie an Reto Wyss"

    answer = chat("echo-external", prompt).json()["choices"][0]["message"]["content"]

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}\nUSER GOT:          {answer}")
    assert seen.startswith("Brief an <PERSON_1>, Kopie an <")
    assert "<PERSON_1>, Kopie an <PERSON_1>" not in seen and "Reto Wyss" not in seen
    assert answer == prompt


def test_should_ship_no_builtin_presidio_guardrail_or_anonymizer() -> None:
    for config in (REPO / "infra/configs/litellm").glob("litellm-config.*.yml"):
        guardrails = yaml.safe_load(config.read_text(encoding="utf-8"))["guardrails"]
        assert [g["litellm_params"]["guardrail"] for g in guardrails] == [
            "pii_anonymisation_guardrail.PiiAnonymisationGuardrail"
        ], config.name
    for stack in (REPO / "infra").glob("docker-compose.*.yml"):
        assert "presidio-anonymizer" not in stack.read_text(encoding="utf-8"), stack.name


def test_should_refuse_the_call_when_analyzer_is_unavailable() -> None:
    """Last two: stop the analyzer for the rest of the session. A text the gateway has not analysed yet."""
    compose("stop", "presidio-analyzer")
    calls_before = len(received())

    response = chat("echo-external", f"Neuer Fall: {PROMPT}")

    print(f"\nHTTP {response.status_code}: {response.text[:300]}")
    assert response.status_code >= 400
    assert "PII anonymisation is unavailable" in response.text
    assert len(received()) == calls_before  # nothing reached the provider


def test_should_still_anonymise_a_text_analysed_before_when_analyzer_is_unavailable() -> None:
    """A conversation's earlier messages come from the gateway's cache, so they need no analyzer."""
    answer = chat("echo-external", PROMPT).json()["choices"][0]["message"]["content"]

    seen = last_prompt_seen()
    print(f"\nPROVIDER RECEIVED: {seen}")
    assert not [value for value in PII if value in seen]
    assert answer == PROMPT
