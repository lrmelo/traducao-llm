import argparse
import json
import re
import sys
import time
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

OLLAMA_URL = "http://localhost:11434/api/chat"
DEFAULT_TARGET_LANGUAGE = "spanish"
RECOVERABLE_FILE_ATTEMPTS = 3
RECOVERABLE_FILE_RETRY_BASE_DELAY = 15
RECOVERABLE_FILE_RETRY_MAX_DELAY = 60
HEADER_RE = re.compile(r'^(\s*)l_[A-Za-z0-9_]+:(\s*)$')

# Tokens que NUNCA devem ser traduzidos/removidos.
# Cobre padrões comuns de arquivos de localização Paradox/CK3:
# [culture|E], [ROOT.Char.GetName], [GetGeographicalRegion('world_india').GetName]
# $variable$, #bold, #weak, #!, @icon!, \n, \t, {0}, {VALUE}
PROTECTED_TOKEN_RE = re.compile(
    r"""
    (\[[^\[\]\r\n]+\])      |  # [qualquer_coisa_sem_quebra]
    (\$[^$\r\n]+\$)          |  # $variavel$
    (@[A-Za-z0-9_]+!)         |  # @icon!
    (\#[A-Za-z0-9_]+|\#!)    |  # #bold, #weak, #P, #!, etc.
    (\\[nrt])                 |  # \n, \r, \t literais
    (\{[^{}\r\n]+\})            # {0}, {VALUE}, {qualquer_coisa}
    """,
    re.VERBOSE,
)

MASK_RE = re.compile(r"\u00a7KEEP\d{3,8}\u00a7")


def has_utf8_bom(path: Path) -> bool:
    with path.open("rb") as f:
        return f.read(3) == b"\xef\xbb\xbf"


def read_text_preserve_bom(path: Path):
    bom = has_utf8_bom(path)
    encoding = "utf-8-sig" if bom else "utf-8"
    return path.read_text(encoding=encoding), bom


def write_text_preserve_bom(path: Path, text: str, bom: bool):
    path.parent.mkdir(parents=True, exist_ok=True)
    encoding = "utf-8-sig" if bom else "utf-8"
    path.write_text(text, encoding=encoding)


def find_value_span(line: str):
    """
    Encontra o texto entre aspas em linhas do tipo:
    chave:0 "Texto humano"
    chave: "Texto humano"
    chave:1 "Texto com [ROOT.Char.GetName] e $variavel$"
    """
    if line.lstrip().startswith("#"):
        return None

    colon = line.find(":")
    if colon == -1:
        return None

    first_quote = line.find('"', colon)
    if first_quote == -1:
        return None

    i = first_quote + 1
    while i < len(line):
        if line[i] == '"':
            backslashes = 0
            j = i - 1
            while j >= 0 and line[j] == "\\":
                backslashes += 1
                j -= 1

            if backslashes % 2 == 0:
                return first_quote, i
        i += 1

    return None


def extract_entries(lines):
    entries = []
    for index, line in enumerate(lines):
        span = find_value_span(line)
        if span is None:
            continue
        start_q, end_q = span
        text = line[start_q + 1:end_q]
        if text.strip() == "":
            continue
        entries.append(
            {
                "line_index": index,
                "source_line": line.rstrip("\r\n"),
                "text": text,
            }
        )
    return entries


def deduplicate_entries(entries):
    unique_entries = []
    text_to_unique_index = {}
    entry_to_unique_index = []

    for entry in entries:
        text = entry["text"]
        unique_index = text_to_unique_index.get(text)
        if unique_index is None:
            unique_index = len(unique_entries)
            text_to_unique_index[text] = unique_index
            unique_entries.append(entry)
        entry_to_unique_index.append(unique_index)

    return unique_entries, entry_to_unique_index


def attach_translation_line_counts(unique_entries, entry_to_unique_index, entries=None):
    counts = Counter(entry_to_unique_index)
    line_indexes = {unique_index: [] for unique_index in range(len(unique_entries))}
    if entries is not None:
        for entry_index, unique_index in enumerate(entry_to_unique_index):
            line_indexes.setdefault(unique_index, []).append(entries[entry_index]["line_index"])

    for unique_index, entry in enumerate(unique_entries):
        entry["_translation_line_count"] = counts[unique_index]
        entry["_translation_line_indexes"] = line_indexes.get(unique_index) or [entry["line_index"]]


def read_optional_text_file(path):
    if not path:
        return ""

    glossary_path = Path(path).expanduser().resolve()
    if not glossary_path.exists():
        raise FileNotFoundError(f"Glossário não encontrado: {glossary_path}")

    text = glossary_path.read_text(encoding="utf-8-sig").strip()
    if len(text) > 12000:
        text = text[:12000].rstrip()
    return text


def protect_text(text: str, marker_group: int = 0):
    """
    Troca tokens protegidos por marcadores simples antes de enviar ao modelo.
    Depois da tradução, os marcadores são substituídos de volta pelos tokens originais.
    """
    tokens = []

    def repl(match):
        token = match.group(0)
        idx = len(tokens)
        marker = f"\u00a7KEEP{marker_group:04d}{idx:03d}\u00a7"
        tokens.append((marker, token))
        return marker

    masked = PROTECTED_TOKEN_RE.sub(repl, text)
    return masked, tokens


def unprotect_text(masked_translation: str, tokens):
    text = masked_translation
    missing_markers = []

    for marker, original_token in tokens:
        if marker not in text:
            missing_markers.append(marker)
        text = text.replace(marker, original_token)

    extra_markers = MASK_RE.findall(text)

    if missing_markers:
        raise ValueError(f"Marcadores protegidos ausentes na resposta: {missing_markers}")

    if extra_markers:
        raise ValueError(f"Marcadores protegidos extras na resposta: {extra_markers}")

    return text


def protected_tokens(text: str):
    return PROTECTED_TOKEN_RE.findall(text)


def protected_token_list(text: str):
    return [m.group(0) for m in PROTECTED_TOKEN_RE.finditer(text)]


def validate_protected_tokens(original_text: str, translated_text: str):
    original_tokens = protected_token_list(original_text)
    translated_tokens = protected_token_list(translated_text)

    original_counter = Counter(original_tokens)
    translated_counter = Counter(translated_tokens)

    if original_counter != translated_counter:
        missing = original_counter - translated_counter
        extra = translated_counter - original_counter
        raise ValueError(
            "Tokens protegidos alterados. "
            f"Faltando: {dict(missing)} | Extras: {dict(extra)}"
        )


ENGLISH_SIGNAL_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "can", "for", "from", "has",
    "have", "if", "in", "into", "is", "less", "more", "not", "of", "on",
    "or", "our", "several", "that", "the", "their", "them", "these", "this",
    "to", "unlock", "unlocks", "war", "when", "whose", "will", "with",
    "your", "yours",
}


def human_text_for_language_check(text: str):
    text = PROTECTED_TOKEN_RE.sub(" ", text)
    text = re.sub(r"#[A-Za-z0-9_!]+", " ", text)
    text = re.sub(r"[_$@{}|\\]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_for_untranslated_check(text: str):
    text = human_text_for_language_check(text).lower()
    text = re.sub(r"[^a-zÃ¡Ã Ã¢Ã£Ã©ÃªÃ­Ã³Ã´ÃµÃºÃ§0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def looks_like_untranslated_english(original_text: str, translated_text: str):
    original_normalized = normalize_for_untranslated_check(original_text)
    translated_normalized = normalize_for_untranslated_check(translated_text)

    if not original_normalized or original_normalized != translated_normalized:
        return False

    words = re.findall(r"[A-Za-z]+", human_text_for_language_check(original_text).lower())
    if len(words) < 3:
        return False

    signal_count = sum(1 for word in words if word in ENGLISH_SIGNAL_WORDS)
    return signal_count >= 1


def find_untranslated_suspects(unique_entries, translations_by_index):
    suspects = []
    for unique_index, entry in enumerate(unique_entries):
        translated_item = translations_by_index.get(unique_index)
        if not translated_item:
            continue
        if translated_item.get("skipped_due_error"):
            continue
        if looks_like_untranslated_english(entry["text"], translated_item["text"]):
            suspects.append(
                {
                    "unique_index": unique_index,
                    "line_index": entry["line_index"],
                    "original": entry["text"],
                    "translated": translated_item["text"],
                }
            )
    return suspects


def save_untranslated_suspect_report(debug_dir: Path, input_file: Path, suspects):
    debug_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", input_file.name)
    path = debug_dir / f"suspeitos_nao_traduzidos_{safe_name}_{stamp}.txt"

    lines = [
        f"Arquivo: {input_file}",
        f"Itens suspeitos restantes: {len(suspects)}",
        "",
    ]

    for suspect in suspects:
        lines.extend(
            [
                f"Linha: {suspect['line_index'] + 1}",
                f"Índice único: {suspect['unique_index']}",
                f"Original: {suspect['original']}",
                f"Tradução atual: {suspect['translated']}",
                "",
            ]
        )

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def save_problematic_line_report(debug_dir: Path, input_file, item, error):
    debug_dir.mkdir(parents=True, exist_ok=True)
    path = debug_dir / "linhas_problematicas_ignoradas.txt"
    line_indexes = [
        line_index for line_index in item.get("_line_indexes", [])
        if line_index is not None
    ]
    line_numbers = ", ".join(str(line_index + 1) for line_index in line_indexes)
    if not line_numbers and item.get("_line_index") is not None:
        line_numbers = str(int(item["_line_index"]) + 1)

    block = [
        "=" * 80,
        f"Data: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Arquivo: {input_file or ''}",
        f"Linhas afetadas: {line_numbers or 'desconhecida'}",
        f"ID interno: {item.get('id', '')}",
        f"Erro final: {error}",
        "Linha original:",
        item.get("_source_line") or item.get("_original_text", ""),
        "",
        "Texto extraído:",
        item.get("_original_text", ""),
        "",
    ]

    with path.open("a", encoding="utf-8") as f:
        f.write("\n".join(block))

    return path


def is_transient_ollama_failure(error):
    message = str(error).lower()
    patterns = [
        "urlopen error",
        "connection refused",
        "connection reset",
        "connection aborted",
        "timed out",
        "timeout",
        "remote end closed connection",
        "forcibly closed",
        "broken pipe",
        "incomplete read",
        "temporarily unavailable",
        "internal server error",
        "server error",
        "service unavailable",
        "bad gateway",
        "gateway timeout",
        "http error 500",
        "http error 502",
        "http error 503",
        "http error 504",
        "llama runner process has terminated",
        "runner process has terminated",
        "process has terminated",
        "process exited",
        "exit status",
        "no such host",
        "actively refused",
        "winerror 10053",
        "winerror 10054",
        "winerror 10061",
    ]
    return any(pattern in message for pattern in patterns)


def is_systemic_ollama_failure(error):
    message = str(error).lower()
    non_item_patterns = [
        "http error",
        "model not found",
        "not found",
    ]
    return is_transient_ollama_failure(error) or any(pattern in message for pattern in non_item_patterns)


def recoverable_file_retry_delay(attempt):
    return min(RECOVERABLE_FILE_RETRY_BASE_DELAY * attempt, RECOVERABLE_FILE_RETRY_MAX_DELAY)


def make_chunks(entries, max_chars):
    chunks = []
    current = []
    current_chars = 0

    for i, entry in enumerate(entries):
        item_id = str(entry.get("_translation_id", i))
        marker_group = int(item_id) if item_id.isdigit() else i
        masked_text, tokens = protect_text(entry["text"], marker_group=marker_group)
        item = {
            "id": item_id,
            "text": masked_text,
            "_original_text": entry["text"],
            "_tokens": tokens,
            "_translation_line_count": int(entry.get("_translation_line_count", 1)),
            "_line_index": entry.get("line_index"),
            "_line_indexes": entry.get("_translation_line_indexes", [entry.get("line_index")]),
            "_source_line": entry.get("source_line", ""),
        }
        item_chars = len(masked_text)

        if current and current_chars + item_chars > max_chars:
            chunks.append(current)
            current = []
            current_chars = 0

        current.append(item)
        current_chars += item_chars

    if current:
        chunks.append(current)

    return chunks


def translated_line_count_for_chunk(chunk):
    return sum(int(item.get("_translation_line_count", 1)) for item in chunk)


def strip_thinking_and_fences(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text.strip(), flags=re.IGNORECASE).strip()
        text = re.sub(r"```$", "", text.strip()).strip()
    return text


def save_debug_response(debug_dir: Path, content: str):
    debug_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    path = debug_dir / f"ollama_resposta_invalida_{stamp}.txt"
    path.write_text(content, encoding="utf-8")
    return path


def extract_items(content: str):
    cleaned = strip_thinking_and_fences(content)

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
            return parsed["items"]
        if isinstance(parsed, list):
            return parsed
    except Exception:
        pass

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(cleaned[start:end + 1])
        if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
            return parsed["items"]

    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(cleaned[start:end + 1])
        if isinstance(parsed, list):
            return parsed

    raise ValueError("A resposta não contém JSON válido com items.")


def prepare_batch_for_model(batch):
    # Remove campos internos antes de enviar ao Ollama.
    return [{"id": item["id"], "text": item["text"]} for item in batch]


def log_message(message, log_callback=None):
    print(message)
    if log_callback:
        log_callback(message)


def emit_progress(progress_callback=None, **event):
    if progress_callback:
        progress_callback(event)


def emit_error(error_callback=None, **event):
    if error_callback:
        error_callback(event)


def compact_log_text(value, limit=260):
    text = re.sub(r"\s+", " ", str(value)).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def pt_count(count, singular, plural):
    return f"{count} {singular if count == 1 else plural}"


def build_retry_feedback(previous_error):
    reason = str(previous_error).strip()
    if len(reason) > 1200:
        reason = reason[:1200].rstrip() + "..."

    return f"""
CORREÇÃO OBRIGATÓRIA PARA ESTA NOVA TENTATIVA:
A tentativa anterior foi recusada pelo validador local.
Motivo da recusa: {reason}

Refaça a tradução do mesmo JSON de entrada corrigindo apenas esse problema.
Não copie a resposta anterior.
Não adicione marcadores §KEEP...§ que não existam no item original.
Não remova marcadores §KEEP...§ existentes no item original.
Não mova marcadores §KEEP...§ para outro item.
Mantenha exatamente os mesmos IDs e a mesma quantidade de itens.
Responda somente com JSON válido.
""".strip()


def call_ollama(
    model,
    batch,
    temperature,
    num_ctx,
    retries,
    debug_dir,
    strict_placeholders,
    glossary_text="",
    retry_instruction="",
    log_callback=None,
    error_callback=None,
    progress_callback=None,
    input_file=None,
    context_label="lote",
):
    system_prompt = (
        "Você é um tradutor profissional de inglês para português do Brasil. "
        "Você traduz arquivos de localização de jogos e mods. "
        "Você deve obedecer estritamente ao formato JSON solicitado. "
        "Marcadores como §KEEP0000000§, §KEEP0001000§ e similares são códigos intocáveis."
    )

    schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "text": {"type": "string"}
                    },
                    "required": ["id", "text"]
                }
            }
        },
        "required": ["items"]
    }

    public_batch = prepare_batch_for_model(batch)
    glossary_block = ""
    if glossary_text:
        glossary_block = f"""

GLOSSÁRIO E GUIA DE ESTILO:
- Siga estes termos e preferências sempre que se aplicarem.
- Não copie o glossário para a resposta.
- Se uma regra do glossário conflitar com preservação de marcadores, preserve os marcadores.

{glossary_text}
""".rstrip()
    retry_instruction_block = ""
    if retry_instruction:
        retry_instruction_block = f"""

INSTRUÇÃO ADICIONAL:
{retry_instruction}
""".rstrip()

    user_prompt = f"""
/no_think

Traduza do inglês para português brasileiro natural os textos no JSON abaixo.

REGRAS OBRIGATÓRIAS:
- Responda somente com JSON válido.
- Não explique.
- Não escreva comentários.
- Não use markdown.
- Não adicione texto antes ou depois do JSON.
- Use exatamente este formato: {{"items":[{{"id":"0","text":"texto traduzido"}}]}}
- Traduza apenas o valor do campo "text".
- Mantenha o mesmo "id" de cada item.
- A saída deve ter exatamente o mesmo número de itens da entrada.
- Use português brasileiro natural.
- Se houver tom medieval, fantasia ou jogo, mantenha esse estilo.

REGRAS CRÍTICAS SOBRE MARCADORES:
- Não traduza, remova, duplique, reorganize internamente ou altere marcadores no formato §KEEP0000000§, §KEEP0001000§, §KEEP0002000§.
- Copie cada marcador exatamente como aparece.
- Marcadores representam variáveis, tags, placeholders, ícones, cores ou comandos do jogo.
- É obrigatório manter todos os marcadores presentes em cada item.
{glossary_block}
{retry_instruction_block}

Entrada:
{json.dumps({"items": public_batch}, ensure_ascii=False, indent=2)}
""".strip()

    last_error = None

    for attempt in range(1, retries + 1):
        content = ""
        try:
            emit_progress(
                progress_callback,
                phase="attempt_started",
                input_file=str(input_file) if input_file else "",
                context_label=context_label,
                attempt=attempt,
                retries=retries,
                items_in_batch=len(batch),
                is_retry=attempt > 1,
            )
            attempt_user_prompt = user_prompt
            if last_error is not None:
                if is_transient_ollama_failure(last_error):
                    log_message(
                        f"    {context_label}: tentativa {attempt}/{retries} após erro de conexão/Ollama. "
                        "Reenviando o mesmo lote.",
                        log_callback,
                    )
                else:
                    retry_feedback = build_retry_feedback(last_error)
                    attempt_user_prompt = user_prompt.replace(
                        "\nEntrada:\n",
                        f"\n{retry_feedback}\n\nEntrada:\n",
                    )
                    log_message(
                        f"    {context_label}: tentativa {attempt}/{retries} usando feedback do erro anterior.",
                        log_callback,
                    )

            if attempt > 1 and is_transient_ollama_failure(last_error):
                emit_progress(
                    progress_callback,
                    phase="ollama_reconnect_attempt",
                    input_file=str(input_file) if input_file else "",
                    context_label=context_label,
                    attempt=attempt,
                    retries=retries,
                )

            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": attempt_user_prompt}
                ],
                "stream": False,
                "think": False,
                "format": schema,
                "options": {
                    "temperature": temperature,
                    "num_ctx": num_ctx
                }
            }
            data = json.dumps(payload).encode("utf-8")

            req = urllib.request.Request(
                OLLAMA_URL,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST"
            )

            with urllib.request.urlopen(req, timeout=900) as response:
                raw = response.read().decode("utf-8")

            result = json.loads(raw)
            content = result["message"]["content"]
            translated = extract_items(content)

            expected_ids = [item["id"] for item in batch]
            received_ids = [item.get("id") for item in translated]

            if expected_ids != received_ids:
                raise ValueError(f"IDs diferentes. Esperado {expected_ids}, recebido {received_ids}")

            if len(translated) != len(batch):
                raise ValueError(f"Quantidade diferente. Esperado {len(batch)}, recebido {len(translated)}")

            final_items = []
            by_id = {item["id"]: item for item in batch}

            for translated_item in translated:
                item_id = translated_item["id"]
                source_item = by_id[item_id]
                translated_masked_text = translated_item.get("text", "")

                if strict_placeholders:
                    final_text = unprotect_text(translated_masked_text, source_item["_tokens"])
                    validate_protected_tokens(source_item["_original_text"], final_text)
                else:
                    final_text = translated_masked_text
                    for marker, original_token in source_item["_tokens"]:
                        final_text = final_text.replace(marker, original_token)

                final_items.append({"id": item_id, "text": final_text})

            return final_items

        except Exception as e:
            last_error = e
            debug_path = None
            if content:
                debug_path = save_debug_response(debug_dir, content)
            if debug_path:
                message = (
                    f"    {context_label}: tentativa {attempt}/{retries} falhou. "
                    f"Motivo: {compact_log_text(e)} | Resposta inválida salva em: {debug_path}"
                )
            else:
                message = (
                    f"    {context_label}: tentativa {attempt}/{retries} falhou. "
                    f"Motivo: {compact_log_text(e)}"
                )
            log_message(message, log_callback)
            emit_error(
                error_callback,
                phase="ollama_attempt",
                attempt=attempt,
                retries=retries,
                message=str(e),
                input_file=str(input_file) if input_file else "",
                context_label=context_label,
                debug_path=str(debug_path) if debug_path else "",
            )
            if attempt < retries:
                if is_transient_ollama_failure(e):
                    wait_seconds = min(5 * attempt, 30)
                    log_message(
                        f"    {context_label}: aguardando {wait_seconds}s antes de reenviar ao Ollama.",
                        log_callback,
                    )
                    emit_progress(
                        progress_callback,
                        phase="ollama_retry_wait",
                        input_file=str(input_file) if input_file else "",
                        context_label=context_label,
                        attempt=attempt,
                        retries=retries,
                        wait_seconds=wait_seconds,
                    )
                else:
                    wait_seconds = 2
                time.sleep(wait_seconds)

    raise RuntimeError(f"{context_label} falhou após {pt_count(retries, 'tentativa', 'tentativas')}. Último erro: {last_error}")


def translate_chunk_with_fallback(
    model,
    batch,
    temperature,
    num_ctx,
    retries,
    debug_dir,
    strict_placeholders,
    glossary_text="",
    retry_instruction="",
    log_callback=None,
    error_callback=None,
    progress_callback=None,
    fallback_level=0,
    input_file=None,
    skip_failed_items=True,
    context_label="lote",
):
    try:
        return call_ollama(
            model=model,
            batch=batch,
            temperature=temperature,
            num_ctx=num_ctx,
            retries=retries,
            debug_dir=debug_dir,
            strict_placeholders=strict_placeholders,
            glossary_text=glossary_text,
            retry_instruction=retry_instruction,
            log_callback=log_callback,
            error_callback=error_callback,
            progress_callback=progress_callback,
            input_file=input_file,
            context_label=context_label,
        )
    except RuntimeError as e:
        if len(batch) <= 1:
            if not skip_failed_items or is_systemic_ollama_failure(e):
                raise

            item = batch[0]
            report_path = save_problematic_line_report(debug_dir, input_file, item, e)
            line_indexes = [
                line_index for line_index in item.get("_line_indexes", [])
                if line_index is not None
            ]
            line_numbers = ", ".join(str(line_index + 1) for line_index in line_indexes)
            message = (
                f"    {context_label}: item ignorado após todas as tentativas. "
                f"Linhas afetadas: {line_numbers or 'desconhecida'}. "
                f"Texto original mantido. Relatório: {report_path}"
            )
            log_message(message, log_callback)
            emit_error(
                error_callback,
                phase="item_skipped_after_retries",
                message=str(e),
                input_file=str(input_file) if input_file else "",
                context_label=context_label,
                line_numbers=line_numbers,
                debug_path=str(report_path),
            )
            return [
                {
                    "id": item["id"],
                    "text": item["_original_text"],
                    "skipped_due_error": True,
                }
            ]

        midpoint = len(batch) // 2
        left = batch[:midpoint]
        right = batch[midpoint:]
        message = (
            f"    {context_label}: falhou após {pt_count(retries, 'tentativa', 'tentativas')}. "
            f"Dividindo em {pt_count(len(left), 'item', 'itens')} + "
            f"{pt_count(len(right), 'item', 'itens')} para isolar o problema."
        )
        log_message(message, log_callback)
        emit_error(
            error_callback,
            phase="batch_split",
            message=str(e),
            input_file=str(input_file) if input_file else "",
            context_label=context_label,
            items_in_batch=len(batch),
            left_items=len(left),
            right_items=len(right),
        )

        return (
            translate_chunk_with_fallback(
                model=model,
                batch=left,
                temperature=temperature,
                num_ctx=num_ctx,
                retries=retries,
                debug_dir=debug_dir,
                strict_placeholders=strict_placeholders,
                glossary_text=glossary_text,
                retry_instruction=retry_instruction,
                log_callback=log_callback,
                error_callback=error_callback,
                progress_callback=progress_callback,
                fallback_level=fallback_level + 1,
                input_file=input_file,
                skip_failed_items=skip_failed_items,
                context_label=f"{context_label} > parte 1 ({pt_count(len(left), 'item', 'itens')})",
            )
            + translate_chunk_with_fallback(
                model=model,
                batch=right,
                temperature=temperature,
                num_ctx=num_ctx,
                retries=retries,
                debug_dir=debug_dir,
                strict_placeholders=strict_placeholders,
                glossary_text=glossary_text,
                retry_instruction=retry_instruction,
                log_callback=log_callback,
                error_callback=error_callback,
                progress_callback=progress_callback,
                fallback_level=fallback_level + 1,
                input_file=input_file,
                skip_failed_items=skip_failed_items,
                context_label=f"{context_label} > parte 2 ({pt_count(len(right), 'item', 'itens')})",
            )
        )


def escape_yaml_inner_quotes(text: str) -> str:
    result = []
    for i, char in enumerate(text):
        if char == '"':
            backslashes = 0
            j = i - 1
            while j >= 0 and text[j] == "\\":
                backslashes += 1
                j -= 1

            if backslashes % 2 == 0:
                result.append("\\")

        result.append(char)

    return "".join(result)


def sanitize_for_yaml_value(text: str) -> str:
    text = text.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n")
    return escape_yaml_inner_quotes(text)


def replace_entries(lines, entries, translations):
    new_lines = list(lines)
    for entry, translated_item in zip(entries, translations):
        index = entry["line_index"]
        line = new_lines[index]
        span = find_value_span(line)
        if span is None:
            continue
        start_q, end_q = span
        translated_text = sanitize_for_yaml_value(translated_item["text"])
        new_lines[index] = line[:start_q + 1] + translated_text + line[end_q:]
    return new_lines


def transform_output_path(input_file, input_root, output_root, target_language):
    relative = input_file.relative_to(input_root)
    parts = list(relative.parts)

    known_lang_dirs = {
        "english", "spanish", "french", "german", "russian",
        "simp_chinese", "korean", "braz_por"
    }
    parts = [target_language if p in known_lang_dirs else p for p in parts]

    filename = parts[-1]
    filename = re.sub(r"_l_[A-Za-z0-9_]+\.yml$", f"_l_{target_language}.yml", filename)
    parts[-1] = filename

    return output_root.joinpath(*parts)


def transform_header(lines, target_language):
    new_lines = list(lines)
    for i, line in enumerate(new_lines[:10]):
        match = HEADER_RE.match(line)
        if match:
            indent, trailing = match.groups()
            new_lines[i] = f"{indent}l_{target_language}:{trailing}"
            break
    return new_lines


UNTRANSLATED_RETRY_INSTRUCTION = """
Alguns itens foram reenviados porque a tradução anterior voltou igual ao inglês original.
Traduza de fato o texto humano para português brasileiro natural.
Mantenha nomes próprios, siglas e termos consagrados quando fizer sentido, mas não deixe frases em inglês sem tradução.
Preserve todos os marcadores §KEEP...§ exatamente como aparecem.
Responda somente com JSON válido.
""".strip()


def translate_file(
    input_file,
    input_root,
    output_root,
    model,
    target_language,
    max_chars,
    temperature,
    num_ctx,
    retries,
    debug_dir,
    strict_placeholders,
    glossary_text="",
    progress_callback=None,
    log_callback=None,
    error_callback=None,
    file_number=None,
    total_files=None,
):
    file_prefix = "[Arquivo]"
    if file_number is not None and total_files is not None:
        file_prefix = f"[Arquivo {file_number}/{total_files}]"
    log_message(f"\n{file_prefix} {input_file}", log_callback)
    emit_progress(progress_callback, phase="file_started", input_file=str(input_file))
    text, bom = read_text_preserve_bom(input_file)
    lines = text.splitlines(True)
    entries = extract_entries(lines)
    unique_entries, entry_to_unique_index = deduplicate_entries(entries)
    attach_translation_line_counts(unique_entries, entry_to_unique_index, entries)
    output_file = transform_output_path(input_file, input_root, output_root, target_language)

    log_message(f"  Saída: {output_file}", log_callback)
    log_message(f"  Entradas traduzíveis: {pt_count(len(entries), 'linha', 'linhas')}", log_callback)
    if len(unique_entries) != len(entries):
        repeated = len(entries) - len(unique_entries)
        log_message(
            f"  Otimização: {pt_count(len(unique_entries), 'texto único', 'textos únicos')}; "
            f"{pt_count(repeated, 'linha repetida será reaproveitada', 'linhas repetidas serão reaproveitadas')}.",
            log_callback,
        )

    emit_progress(
        progress_callback,
        phase="file_analyzed",
        input_file=str(input_file),
        output_file=str(output_file),
        entries_total=len(entries),
        unique_entries_total=len(unique_entries),
    )

    if not entries:
        new_lines = transform_header(lines, target_language)
        write_text_preserve_bom(output_file, "".join(new_lines), bom)
        log_message("  Nada para traduzir neste arquivo. Cabeçalho ajustado e arquivo salvo.", log_callback)
        emit_progress(
            progress_callback,
            phase="file_saved",
            input_file=str(input_file),
            output_file=str(output_file),
            entries_total=0,
            chunks_total=0,
        )
        return output_file

    chunks = make_chunks(unique_entries, max_chars=max_chars)
    log_message(f"  Lotes planejados: {len(chunks)} (limite aproximado: {max_chars} caracteres por lote)", log_callback)
    emit_progress(
        progress_callback,
        phase="chunks_created",
        input_file=str(input_file),
        output_file=str(output_file),
        entries_total=len(entries),
        unique_entries_total=len(unique_entries),
        chunks_total=len(chunks),
    )

    translations_by_index = {}

    for chunk_number, chunk in enumerate(chunks, start=1):
        translated_entries_in_chunk = translated_line_count_for_chunk(chunk)
        context_label = (
            f"lote {chunk_number}/{len(chunks)} "
            f"({pt_count(len(chunk), 'texto único', 'textos únicos')}, "
            f"{pt_count(translated_entries_in_chunk, 'linha', 'linhas')})"
        )
        log_message(f"  {context_label}: enviando ao modelo.", log_callback)
        emit_progress(
            progress_callback,
            phase="chunk_started",
            input_file=str(input_file),
            output_file=str(output_file),
            chunk_number=chunk_number,
            chunks_total=len(chunks),
            items_in_chunk=len(chunk),
            translated_entries_in_chunk=translated_entries_in_chunk,
            entries_total=len(entries),
            unique_entries_total=len(unique_entries),
        )
        translated_chunk = translate_chunk_with_fallback(
            model=model,
            batch=chunk,
            temperature=temperature,
            num_ctx=num_ctx,
            retries=retries,
            debug_dir=debug_dir,
            strict_placeholders=strict_placeholders,
            glossary_text=glossary_text,
            log_callback=log_callback,
            error_callback=error_callback,
            progress_callback=progress_callback,
            input_file=input_file,
            skip_failed_items=True,
            context_label=context_label,
        )
        for item in translated_chunk:
            translations_by_index[int(item["id"])] = item
        emit_progress(
            progress_callback,
            phase="chunk_completed",
            input_file=str(input_file),
            output_file=str(output_file),
            chunk_number=chunk_number,
            chunks_total=len(chunks),
            items_in_chunk=len(chunk),
            translated_entries_in_chunk=translated_entries_in_chunk,
            entries_total=len(entries),
            unique_entries_total=len(unique_entries),
        )

    untranslated_suspects = find_untranslated_suspects(unique_entries, translations_by_index)
    if untranslated_suspects:
        emit_progress(
            progress_callback,
            phase="suspects_found",
            input_file=str(input_file),
            suspects_count=len(untranslated_suspects),
        )
        log_message(
            f"  Revisão automática: {len(untranslated_suspects)} textos parecem não ter sido traduzidos. Reenviando somente esses itens.",
            log_callback,
        )
        suspect_entries = []
        for suspect in untranslated_suspects:
            entry = dict(unique_entries[suspect["unique_index"]])
            entry["_translation_id"] = suspect["unique_index"]
            suspect_entries.append(entry)

        suspect_chunks = make_chunks(suspect_entries, max_chars=min(max_chars, 1500))

        try:
            for suspect_chunk_number, suspect_chunk in enumerate(suspect_chunks, start=1):
                log_message(
                    f"  Revisão automática {suspect_chunk_number}/{len(suspect_chunks)}: "
                    f"reenviando {pt_count(len(suspect_chunk), 'texto suspeito', 'textos suspeitos')}.",
                    log_callback,
                )
                translated_suspect_chunk = translate_chunk_with_fallback(
                    model=model,
                    batch=suspect_chunk,
                    temperature=temperature,
                    num_ctx=num_ctx,
                    retries=retries,
                    debug_dir=debug_dir,
                    strict_placeholders=strict_placeholders,
                    glossary_text=glossary_text,
                    retry_instruction=UNTRANSLATED_RETRY_INSTRUCTION,
                    log_callback=log_callback,
                    error_callback=error_callback,
                    progress_callback=progress_callback,
                    input_file=input_file,
                    skip_failed_items=False,
                    context_label=(
                        f"revisão automática {suspect_chunk_number}/{len(suspect_chunks)} "
                        f"({pt_count(len(suspect_chunk), 'texto suspeito', 'textos suspeitos')})"
                    ),
                )
                for item in translated_suspect_chunk:
                    translations_by_index[int(item["id"])] = item
        except Exception as e:
            log_message(
                f"  Revisão automática falhou. Mantendo traduções válidas anteriores e gerando relatório. Motivo: {compact_log_text(e)}",
                log_callback,
            )
            emit_error(
                error_callback,
                phase="selective_retry",
                message=str(e),
                input_file=str(input_file),
            )

        remaining_suspects = find_untranslated_suspects(unique_entries, translations_by_index)
        if remaining_suspects:
            emit_progress(
                progress_callback,
                phase="suspects_remaining",
                input_file=str(input_file),
                suspects_count=len(remaining_suspects),
            )
            report_path = save_untranslated_suspect_report(debug_dir, input_file, remaining_suspects)
            log_message(
                f"  Revisão automática: {len(remaining_suspects)} suspeitos permaneceram. Relatório: {report_path}",
                log_callback,
            )
        else:
            emit_progress(
                progress_callback,
                phase="suspects_resolved",
                input_file=str(input_file),
                suspects_count=0,
            )
            log_message("  Revisão automática: todos os suspeitos foram resolvidos.", log_callback)

    translations = [
        translations_by_index[entry_to_unique_index[i]]
        for i in range(len(entries))
    ]
    new_lines = replace_entries(lines, entries, translations)
    new_lines = transform_header(new_lines, target_language)
    write_text_preserve_bom(output_file, "".join(new_lines), bom)

    log_message(f"  Arquivo concluído. Salvo em: {output_file}", log_callback)
    emit_progress(
        progress_callback,
        phase="file_saved",
        input_file=str(input_file),
        output_file=str(output_file),
        entries_total=len(entries),
        unique_entries_total=len(unique_entries),
        chunks_total=len(chunks),
    )
    return output_file


def translate_file_with_recovery(
    input_file,
    input_root,
    output_root,
    model,
    target_language,
    max_chars,
    temperature,
    num_ctx,
    retries,
    debug_dir,
    strict_placeholders,
    glossary_text="",
    progress_callback=None,
    log_callback=None,
    error_callback=None,
    file_number=None,
    total_files=None,
    recoverable_attempts=RECOVERABLE_FILE_ATTEMPTS,
):
    for file_attempt in range(1, recoverable_attempts + 1):
        try:
            return translate_file(
                input_file=input_file,
                input_root=input_root,
                output_root=output_root,
                model=model,
                target_language=target_language,
                max_chars=max_chars,
                temperature=temperature,
                num_ctx=num_ctx,
                retries=retries,
                debug_dir=debug_dir,
                strict_placeholders=strict_placeholders,
                glossary_text=glossary_text,
                progress_callback=progress_callback,
                log_callback=log_callback,
                error_callback=error_callback,
                file_number=file_number,
                total_files=total_files,
            )
        except Exception as e:
            if not is_transient_ollama_failure(e) or file_attempt >= recoverable_attempts:
                raise

            wait_seconds = recoverable_file_retry_delay(file_attempt)
            log_message(
                f"  Recuperação do arquivo: erro transitório do Ollama/conexão. "
                f"Tentando novamente o arquivo em {wait_seconds}s "
                f"({file_attempt + 1}/{recoverable_attempts}). Motivo: {compact_log_text(e)}",
                log_callback,
            )
            emit_error(
                error_callback,
                phase="file_retry",
                message=str(e),
                input_file=str(input_file),
                attempt=file_attempt,
                retries=recoverable_attempts,
            )
            emit_progress(
                progress_callback,
                phase="file_retry_wait",
                input_file=str(input_file),
                file_index=file_number,
                total_files=total_files,
                attempt=file_attempt,
                retries=recoverable_attempts,
                wait_seconds=wait_seconds,
            )
            time.sleep(wait_seconds)


def main():
    parser = argparse.ArgumentParser(description="Traduz arquivos .yml de localização usando Ollama local.")
    parser.add_argument("--input", required=True, help="Pasta ou arquivo .yml de entrada.")
    parser.add_argument("--output", required=True, help="Pasta de saída.")
    parser.add_argument("--model", default="qwen3:8b", help="Modelo do Ollama.")
    parser.add_argument(
        "--target-language",
        default=DEFAULT_TARGET_LANGUAGE,
        help=f"Idioma de saída. Padrão: {DEFAULT_TARGET_LANGUAGE}"
    )
    parser.add_argument("--max-chars", type=int, default=4000, help="Tamanho aproximado de cada lote em caracteres.")
    parser.add_argument("--temperature", type=float, default=0.0, help="Temperatura do modelo.")
    parser.add_argument("--num-ctx", type=int, default=32768, help="Janela de contexto enviada ao Ollama.")
    parser.add_argument("--retries", type=int, default=5, help="Tentativas por lote em caso de erro.")
    parser.add_argument("--debug-dir", default=".ollama_debug", help="Pasta onde salvar respostas inválidas do modelo.")
    parser.add_argument("--glossary", default="", help="Arquivo .txt opcional com glossário e guia de estilo.")
    parser.add_argument(
        "--no-strict-placeholders",
        action="store_true",
        help="Desativa validação rígida de placeholders. Não recomendado."
    )

    args = parser.parse_args()

    input_path = Path(args.input).resolve()
    output_root = Path(args.output).resolve()
    debug_dir = Path(args.debug_dir).resolve()
    strict_placeholders = not args.no_strict_placeholders
    try:
        glossary_text = read_optional_text_file(args.glossary)
    except OSError as e:
        print(e)
        sys.exit(1)

    if not input_path.exists():
        print(f"Entrada não encontrada: {input_path}")
        sys.exit(1)

    if input_path.is_file():
        files = [input_path]
        input_root = input_path.parent
    else:
        files = sorted(input_path.rglob("*.yml"))
        input_root = input_path

    if not files:
        print("Nenhum arquivo .yml encontrado.")
        sys.exit(1)

    print("=== Tradução iniciada ===")
    print(f"Modelo: {args.model}")
    print(f"Idioma técnico de saída: {args.target_language}")
    print(f"Entrada: {input_path}")
    print(f"Saída: {output_root}")
    print(f"Debug: {debug_dir}")
    print(f"Arquivos encontrados: {len(files)}")
    print(f"Validação rígida de placeholders: {'ativada' if strict_placeholders else 'desativada'}")
    if glossary_text:
        print(f"Glossário: {Path(args.glossary).resolve()}")

    failed_files = []

    for file_number, file in enumerate(files, start=1):
        try:
            translate_file_with_recovery(
                input_file=file,
                input_root=input_root,
                output_root=output_root,
                model=args.model,
                target_language=args.target_language,
                max_chars=args.max_chars,
                temperature=args.temperature,
                num_ctx=args.num_ctx,
                retries=args.retries,
                debug_dir=debug_dir,
                strict_placeholders=strict_placeholders,
                glossary_text=glossary_text,
                file_number=file_number,
                total_files=len(files),
            )
        except Exception as e:
            if is_transient_ollama_failure(e):
                failed_files.append((file, e))
                print("\n=== Arquivo ignorado após recuperação ===")
                print(f"Arquivo: {file}")
                print(f"Motivo: {e}")
                print("Ação: a tradução continuará nos próximos arquivos.")
                continue

            print("\n=== Interrompido por erro ===")
            print(f"Arquivo: {file}")
            print(f"Motivo: {e}")
            print("Ação: o processo foi interrompido para evitar arquivo incompleto ou com placeholders quebrados.")
            print("Dica: se o erro for de lote grande, reduza --max-chars para 1500 ou 1000 e rode novamente.")
            sys.exit(1)

    if failed_files:
        print("\n=== Tradução concluída com falhas ===")
        print(f"Arquivos não traduzidos: {len(failed_files)}")
        for file, error in failed_files:
            print(f"- {file}: {compact_log_text(error)}")
        sys.exit(1)

    print("\n=== Tradução concluída ===")


if __name__ == "__main__":
    main()
