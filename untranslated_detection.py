import re
from pathlib import Path
from datetime import datetime

from yml_placeholders import human_text_for_language_check


CATEGORY_UNTRANSLATED = "untranslated"
CATEGORY_SUSPECT = "suspect"
CATEGORY_ACCEPTED_EQUAL = "accepted_equal"

CATEGORY_LABELS = {
    CATEGORY_UNTRANSLATED: "Nao traduzido",
    CATEGORY_SUSPECT: "Suspeito",
    CATEGORY_ACCEPTED_EQUAL: "Aceito igual",
}

ENGLISH_SIGNAL_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "can", "character",
    "county", "default", "disabled", "empire", "enabled", "for", "from",
    "has", "have", "if", "in", "into", "is", "kingdom", "less", "lord",
    "more", "not", "of", "on", "or", "our", "several", "that", "the",
    "their", "them", "these", "this", "to", "unlock", "unlocks", "war",
    "when", "whose", "will", "with", "your", "yours",
}


def normalize_for_untranslated_check(text: str):
    text = human_text_for_language_check(text).lower()
    text = re.sub(r"[^a-z\u00e1\u00e0\u00e2\u00e3\u00e9\u00ea\u00ed\u00f3\u00f4\u00f5\u00fa\u00e70-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def human_words(text: str):
    clean = human_text_for_language_check(text)
    return re.findall(r"[A-Za-z][A-Za-z'-]*", clean)


def is_title_or_upper_word(word: str):
    return word.isupper() or (word[:1].isupper() and word[1:].islower())


def classify_untranslated_match(original_text: str, translated_text: str):
    original_normalized = normalize_for_untranslated_check(original_text)
    translated_normalized = normalize_for_untranslated_check(translated_text)

    if not original_normalized or original_normalized != translated_normalized:
        return None

    words = human_words(original_text)
    lower_words = [word.lower() for word in words]
    word_count = len(words)
    signal_count = sum(1 for word in lower_words if word in ENGLISH_SIGNAL_WORDS)

    base = {
        "word_count": word_count,
        "english_signal_count": signal_count,
        "normalized": original_normalized,
    }

    if word_count == 0:
        return {
            **base,
            "category": CATEGORY_ACCEPTED_EQUAL,
            "reason": "Sem texto humano relevante apos remover marcadores.",
        }

    if word_count == 1:
        if signal_count >= 1:
            return {
                **base,
                "category": CATEGORY_SUSPECT,
                "reason": "Termo unico em ingles retornou igual; pode ser termo ou falta de traducao.",
            }
        return {
            **base,
            "category": CATEGORY_ACCEPTED_EQUAL,
            "reason": "Termo unico sem sinal forte de ingles.",
        }

    if word_count >= 5 and signal_count >= 1:
        return {
            **base,
            "category": CATEGORY_UNTRANSLATED,
            "reason": "Frase longa voltou igual ao ingles original.",
        }

    if word_count >= 4 and signal_count >= 2:
        return {
            **base,
            "category": CATEGORY_UNTRANSLATED,
            "reason": "Texto voltou igual e contem varios sinais de ingles.",
        }

    if signal_count >= 1:
        return {
            **base,
            "category": CATEGORY_SUSPECT,
            "reason": "Texto curto voltou igual e contem sinal de ingles.",
        }

    if word_count <= 4 and all(is_title_or_upper_word(word) for word in words):
        return {
            **base,
            "category": CATEGORY_ACCEPTED_EQUAL,
            "reason": "Texto curto parece nome proprio, titulo ou sigla.",
        }

    return {
        **base,
        "category": CATEGORY_SUSPECT,
        "reason": "Texto voltou igual, mas sem sinal suficiente para confirmar erro.",
    }


def find_untranslated_issues(unique_entries, translations_by_index, include_accepted=False):
    issues = []
    for unique_index, entry in enumerate(unique_entries):
        translated_item = translations_by_index.get(unique_index)
        if not translated_item:
            continue
        if translated_item.get("skipped_due_error"):
            continue

        classification = classify_untranslated_match(entry["text"], translated_item["text"])
        if classification is None:
            continue
        if classification["category"] == CATEGORY_ACCEPTED_EQUAL and not include_accepted:
            continue

        issues.append(
            {
                **classification,
                "unique_index": unique_index,
                "line_index": entry["line_index"],
                "original": entry["text"],
                "translated": translated_item["text"],
            }
        )
    return issues


def retryable_untranslated_issues(issues):
    return [issue for issue in issues if issue.get("category") == CATEGORY_UNTRANSLATED]


def reportable_untranslated_issues(issues):
    return [
        issue for issue in issues
        if issue.get("category") in {CATEGORY_UNTRANSLATED, CATEGORY_SUSPECT}
    ]


def issue_counts(issues):
    return {
        "untranslated": sum(1 for issue in issues if issue.get("category") == CATEGORY_UNTRANSLATED),
        "suspect": sum(1 for issue in issues if issue.get("category") == CATEGORY_SUSPECT),
        "accepted_equal": sum(1 for issue in issues if issue.get("category") == CATEGORY_ACCEPTED_EQUAL),
    }


def save_untranslated_issue_report(debug_dir: Path, input_file: Path, issues):
    debug_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", input_file.name)
    path = debug_dir / f"nao_traduzidos_e_suspeitos_{safe_name}_{stamp}.txt"
    counts = issue_counts(issues)

    lines = [
        f"Arquivo: {input_file}",
        f"Nao traduzidos: {counts['untranslated']}",
        f"Suspeitos: {counts['suspect']}",
        "",
    ]

    current_category = None
    for issue in sorted(issues, key=lambda item: (item.get("category", ""), item.get("line_index", 0))):
        if issue.get("category") != current_category:
            current_category = issue.get("category")
            lines.extend(["", f"== {CATEGORY_LABELS.get(current_category, current_category)} ==", ""])
        lines.extend(
            [
                f"Linha: {issue['line_index'] + 1}",
                f"Indice unico: {issue['unique_index']}",
                f"Palavras: {issue.get('word_count', 0)} | Sinais de ingles: {issue.get('english_signal_count', 0)}",
                f"Motivo: {issue.get('reason', '')}",
                f"Original: {issue['original']}",
                f"Traducao atual: {issue['translated']}",
                "",
            ]
        )

    path.write_text("\n".join(lines), encoding="utf-8")
    return path
