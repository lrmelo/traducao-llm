import re

from yml_placeholders import (
    MARKER_EXAMPLES,
    MARKER_PATTERN_DESCRIPTION,
    is_marker_validation_error,
)


def retry_error_fingerprint(error):
    return re.sub(r"\s+", " ", str(error)).strip().lower()


def classify_retry_error(error):
    if is_marker_validation_error(error):
        return "marcadores"

    message = retry_error_fingerprint(error)
    if "json" in message or "items" in message:
        return "json"
    if "ids diferentes" in message or "mesmo id" in message:
        return "ids"
    if "quantidade diferente" in message or "mesmo numero" in message:
        return "quantidade"
    return "geral"


def compact_reason(error, limit=1200):
    reason = str(error).strip()
    if len(reason) <= limit:
        return reason
    return reason[:limit].rstrip() + "..."


def marker_feedback_variant(retry_number, repeated_count):
    if repeated_count >= 2 or retry_number >= 3:
        return f"""
MODO REPARO DE MARCADORES:
- Nao reescreva livremente a resposta.
- Para cada item, compare os marcadores do texto original com os marcadores da sua resposta.
- Copie literalmente cada marcador do item original para o mesmo item na resposta.
- Se a traducao anterior estava boa, preserve o sentido e corrija apenas os marcadores.
- Marcadores validos seguem este formato: {MARKER_PATTERN_DESCRIPTION}.
- Exemplos: {MARKER_EXAMPLES}.
""".strip()

    if retry_number == 2:
        return f"""
CHECKLIST OBRIGATORIO DE MARCADORES:
- Antes de responder, confira item por item.
- Nenhum marcador {MARKER_PATTERN_DESCRIPTION} pode sumir.
- Nenhum marcador {MARKER_PATTERN_DESCRIPTION} pode ser criado.
- Nenhum marcador pode mudar de item.
- Copie os marcadores literalmente, sem traduzir e sem alterar caracteres.
""".strip()

    return f"""
O erro foi em marcadores protegidos.
Os marcadores usam este formato: {MARKER_PATTERN_DESCRIPTION}.
Exemplos: {MARKER_EXAMPLES}.
Corrija a resposta mantendo todos os marcadores exatamente como aparecem no JSON de entrada.
""".strip()


def json_feedback_variant(retry_number, repeated_count):
    if repeated_count >= 2 or retry_number >= 3:
        return """
MODO REPARO DE JSON:
- Ignore qualquer texto fora do objeto JSON.
- Responda apenas um objeto JSON valido.
- O objeto deve ter somente a chave "items".
- "items" deve ser uma lista de objetos com "id" e "text".
- Nao use markdown, comentarios ou explicacoes.
""".strip()

    if retry_number == 2:
        return """
CHECKLIST OBRIGATORIO DE JSON:
- A resposta comeca com { e termina com }.
- A chave principal e "items".
- Cada item tem "id" e "text".
- Nao inclua texto antes ou depois do JSON.
""".strip()

    return """
O erro foi no formato JSON.
Refaca a resposta usando somente JSON valido no formato solicitado.
""".strip()


def structure_feedback_variant(kind, retry_number, repeated_count):
    if repeated_count >= 2 or retry_number >= 3:
        return """
MODO REPARO DE ESTRUTURA:
- Nao altere a lista de itens.
- Use exatamente os mesmos IDs da entrada.
- Mantenha exatamente a mesma quantidade de itens.
- Traduza somente o campo "text".
- Nao junte, remova, divida ou reordene itens.
""".strip()

    if kind == "ids":
        return """
O erro foi nos IDs.
Mantenha cada "id" exatamente igual ao "id" do item correspondente na entrada.
Nao renumere, nao remova e nao reordene IDs.
""".strip()

    return """
O erro foi na quantidade de itens.
A resposta deve ter exatamente a mesma quantidade de itens da entrada.
Nao junte textos, nao descarte itens e nao crie itens novos.
""".strip()


def generic_feedback_variant(retry_number, repeated_count):
    if repeated_count >= 2 or retry_number >= 3:
        return """
MODO CORRECAO ESTRITA:
- Releia as regras obrigatorias.
- Corrija somente o problema apontado pelo validador.
- Preserve IDs, quantidade de itens, marcadores e JSON valido.
- Responda apenas o JSON final.
""".strip()

    if retry_number == 2:
        return """
CHECKLIST OBRIGATORIO:
- JSON valido.
- Mesmos IDs.
- Mesma quantidade de itens.
- Marcadores preservados literalmente.
- Somente o campo "text" traduzido.
""".strip()

    return """
Corrija somente o problema apontado pelo validador local.
Mantenha a mesma estrutura e responda apenas com JSON valido.
""".strip()


def retry_feedback_variant(kind, retry_number, repeated_count):
    if kind == "marcadores":
        return marker_feedback_variant(retry_number, repeated_count)
    if kind == "json":
        return json_feedback_variant(retry_number, repeated_count)
    if kind in {"ids", "quantidade"}:
        return structure_feedback_variant(kind, retry_number, repeated_count)
    return generic_feedback_variant(retry_number, repeated_count)


def retry_feedback_mode(retry_number, repeated_count):
    if repeated_count >= 2 or retry_number >= 3:
        return "reparo"
    if retry_number == 2:
        return "checklist"
    return "direto"


def build_retry_feedback(previous_error, attempt, repeated_count=1):
    kind = classify_retry_error(previous_error)
    retry_number = max(int(attempt or 2) - 1, 1)
    repeated_count = max(int(repeated_count or 1), 1)
    variant = retry_feedback_variant(kind, retry_number, repeated_count)
    reason = compact_reason(previous_error)

    return f"""
CORRECAO OBRIGATORIA PARA ESTA NOVA TENTATIVA:
A tentativa anterior foi recusada pelo validador local.
Tipo de problema: {kind}.
Motivo da recusa: {reason}

{variant}

Refaca a traducao do mesmo JSON de entrada corrigindo apenas esse problema.
Nao copie a resposta anterior se ela mantiver o erro.
Nao adicione marcadores {MARKER_PATTERN_DESCRIPTION} que nao existam no item original.
Nao remova marcadores {MARKER_PATTERN_DESCRIPTION} existentes no item original.
Nao mova marcadores {MARKER_PATTERN_DESCRIPTION} para outro item.
Mantenha exatamente os mesmos IDs e a mesma quantidade de itens.
Responda somente com JSON valido.
""".strip()
