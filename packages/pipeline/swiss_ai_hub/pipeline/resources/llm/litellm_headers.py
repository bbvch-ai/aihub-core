"""
Headers injected into every LiteLLM call originating from a Dagster pipeline.

The pipeline embeds millions of document chunks per run, and their content has no retrieval value in logs (embedding
inputs are reproducible from the source documents; outputs are vectors). LiteLLM's spend log keeps no message content
by default, but this header still keeps the inputs and vectors out of the OTEL and Langfuse traces, and out of the
spend log on a deployment that sets `LITELLM_STORE_PROMPTS_IN_SPEND_LOGS=true`. Cost, tokens, model and timing are
recorded either way.
"""

PIPELINE_REDACTION_HEADERS: dict[str, str] = {"x-litellm-enable-message-redaction": "true"}
