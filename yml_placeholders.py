import re
from collections import Counter


# Tokens que nunca devem ser traduzidos/removidos.
# Cobre padroes comuns de arquivos de localizacao Paradox/CK3:
# [culture|E], [ROOT.Char.GetName], [GetGeographicalRegion('world_india').GetName]
# $variable$, #bold, #weak, #!, @icon!, \n, \t, {0}, {VALUE}
# referencias internas a chaves de localizacao, como event_key:0 ou agot.event.0001.t:0
LOCALIZATION_KEY_REF_PATTERN = (
    r"(?<![A-Za-z0-9_.-])"
    r"(?:[A-Za-z_][A-Za-z0-9_.-]*[_\.][A-Za-z0-9_.-]*):\d+"
    r"(?![A-Za-z0-9_.-])"
)
LOCALIZATION_KEY_REF_RE = re.compile(LOCALIZATION_KEY_REF_PATTERN)

PROTECTED_TOKEN_RE = re.compile(
    r"""
    (\[[^\[\]\r\n]+\])      |  # [qualquer_coisa_sem_quebra]
    (\$[^$\r\n]+\$)          |  # $variavel$
    (@[A-Za-z0-9_]+!)         |  # @icon!
    (\#[A-Za-z0-9_]+(?::\d+)?|\#!) |  # #bold, #indent_newline:2, #P, #!, etc.
    (\\[nrt])                 |  # \n, \r, \t literais
    (\{[^{}\r\n]+\})          |  # {0}, {VALUE}, {qualquer_coisa}
    (?<![A-Za-z0-9_.-])(?:[A-Za-z_][A-Za-z0-9_.-]*[_\.][A-Za-z0-9_.-]*):\d+(?![A-Za-z0-9_.-])
                                  # chave_de_localizacao:0 ou namespace.key:1 dentro do texto
    """,
    re.VERBOSE,
)

PLACEHOLDER_MARKER_RE = re.compile(r"__PH_\d{4,8}_\d{3}__")
LEGACY_MARKER_RE = re.compile(r"\u00a7KEEP\d{3,8}\u00a7")
ANY_PLACEHOLDER_MARKER_RE = re.compile(
    rf"(?:{PLACEHOLDER_MARKER_RE.pattern}|{LEGACY_MARKER_RE.pattern})"
)
MARKER_PATTERN_DESCRIPTION = "__PH_0000_000__"
MARKER_EXAMPLES = "__PH_0000_000__, __PH_0001_000__, __PH_0106_001__"


class MarkerValidationError(ValueError):
    def __init__(self, message, missing_markers=None, extra_markers=None):
        super().__init__(message)
        self.missing_markers = missing_markers or []
        self.extra_markers = extra_markers or []


def protect_text(text: str, marker_group: int = 0):
    """
    Troca tokens protegidos por marcadores ASCII antes de enviar ao modelo.
    Depois da traducao, os marcadores sao substituidos pelos tokens originais.
    """
    tokens = []

    def repl(match):
        token = match.group(0)
        idx = len(tokens)
        marker = f"__PH_{marker_group:04d}_{idx:03d}__"
        tokens.append((marker, token))
        return marker

    masked = PROTECTED_TOKEN_RE.sub(repl, text)
    return masked, tokens


def marker_padding_after(source_masked_text: str, marker: str):
    pos = source_masked_text.find(marker)
    if pos == -1:
        return ""
    after = source_masked_text[pos + len(marker):]
    match = re.match(r"\s*", after)
    return match.group(0) if match else ""


def marker_padding_before(source_masked_text: str, marker: str):
    pos = source_masked_text.find(marker)
    if pos == -1:
        return ""
    before = source_masked_text[:pos]
    match = re.search(r"\s*$", before)
    return match.group(0) if match else ""


def repair_missing_boundary_markers(masked_translation: str, tokens, source_masked_text: str):
    """
    Recoloca automaticamente apenas marcadores que estavam na borda do texto original.
    Casos no meio da frase continuam indo para retry, porque a posicao pode mudar na traducao.
    """
    if not source_masked_text:
        return masked_translation, []

    missing = [marker for marker, _token in tokens if marker not in masked_translation]
    if not missing:
        return masked_translation, []

    prefix_segments = []
    suffix_segments = []

    for marker, _token in tokens:
        if marker not in missing:
            continue

        pos = source_masked_text.find(marker)
        if pos == -1:
            return masked_translation, []

        before = source_masked_text[:pos]
        after = source_masked_text[pos + len(marker):]

        if before.strip() == "":
            padding = marker_padding_after(source_masked_text, marker)
            segment = marker
            if padding and not masked_translation.startswith(padding):
                segment += padding
            prefix_segments.append(segment)
            continue

        if after.strip() == "":
            padding = marker_padding_before(source_masked_text, marker)
            segment = marker
            if padding and not masked_translation.endswith(padding):
                segment = padding + segment
            suffix_segments.append(segment)
            continue

        return masked_translation, []

    repaired = "".join(prefix_segments) + masked_translation + "".join(suffix_segments)
    return repaired, missing


def unprotect_text(masked_translation: str, tokens, source_masked_text: str = "", auto_repair=True):
    text = masked_translation

    if auto_repair:
        text, _repaired = repair_missing_boundary_markers(text, tokens, source_masked_text)

    missing_markers = []
    for marker, original_token in tokens:
        if marker not in text:
            missing_markers.append(marker)
        text = text.replace(marker, original_token)

    extra_markers = ANY_PLACEHOLDER_MARKER_RE.findall(text)

    if missing_markers:
        raise MarkerValidationError(
            f"Marcadores protegidos ausentes na resposta: {missing_markers}",
            missing_markers=missing_markers,
        )

    if extra_markers:
        raise MarkerValidationError(
            f"Marcadores protegidos extras na resposta: {extra_markers}",
            extra_markers=extra_markers,
        )

    return text


def protected_token_list(text: str):
    return [match.group(0) for match in PROTECTED_TOKEN_RE.finditer(text)]


def localization_key_refs(text: str):
    return [match.group(0) for match in LOCALIZATION_KEY_REF_RE.finditer(text)]


def validate_protected_tokens(original_text: str, translated_text: str):
    original_tokens = protected_token_list(original_text)
    translated_tokens = protected_token_list(translated_text)

    original_counter = Counter(original_tokens)
    translated_counter = Counter(translated_tokens)

    if original_counter != translated_counter:
        missing = original_counter - translated_counter
        extra = translated_counter - original_counter
        raise MarkerValidationError(
            "Tokens protegidos alterados. "
            f"Faltando: {dict(missing)} | Extras: {dict(extra)}",
            missing_markers=list(missing.elements()),
            extra_markers=list(extra.elements()),
        )


def human_text_for_language_check(text: str):
    text = PROTECTED_TOKEN_RE.sub(" ", text)
    text = re.sub(r"#[A-Za-z0-9_!]+", " ", text)
    text = re.sub(r"[_$@{}|\\]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def is_marker_validation_error(error):
    if isinstance(error, MarkerValidationError):
        return True
    message = str(error).lower()
    return (
        "marcadores protegidos" in message
        or "tokens protegidos alterados" in message
    )
