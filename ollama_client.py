import json
import urllib.request


OLLAMA_URL = "http://localhost:11434/api/chat"
DEFAULT_TIMEOUT_SECONDS = 900


class OllamaResponseError(ValueError):
    pass


def build_chat_payload(model, system_prompt, user_prompt, temperature, num_ctx, schema):
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "think": False,
        "format": schema,
        "options": {
            "temperature": temperature,
            "num_ctx": num_ctx,
        },
    }


def parse_chat_content(raw_response):
    try:
        result = json.loads(raw_response)
    except json.JSONDecodeError as exc:
        raise OllamaResponseError(f"Resposta HTTP do Ollama não é JSON válido: {exc}") from exc

    try:
        content = result["message"]["content"]
    except (KeyError, TypeError) as exc:
        raise OllamaResponseError("Resposta do Ollama não contém message.content.") from exc

    if not isinstance(content, str):
        raise OllamaResponseError("Resposta do Ollama contém message.content inválido.")

    return content


def request_chat_content(
    model,
    system_prompt,
    user_prompt,
    temperature,
    num_ctx,
    schema,
    url=OLLAMA_URL,
    timeout=DEFAULT_TIMEOUT_SECONDS,
    urlopen=None,
):
    if urlopen is None:
        urlopen = urllib.request.urlopen

    payload = build_chat_payload(
        model=model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        temperature=temperature,
        num_ctx=num_ctx,
        schema=schema,
    )
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8")

    return parse_chat_content(raw)
