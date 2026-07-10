import argparse
import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path

from sync_yml_translation import (
    build_translated_file_index,
    collect_yml_files,
    extract_keyed_entries,
    find_best_translated_candidate,
    path_key,
)
from translate_yml_ollama_v3 import (
    DEFAULT_MODEL,
    DEFAULT_TARGET_LANGUAGE,
    attach_translation_line_counts,
    compact_log_text,
    deduplicate_entries,
    find_value_span,
    log_message,
    make_chunks,
    pt_count,
    read_optional_text_file,
    read_text_preserve_bom,
    sanitize_for_yaml_value,
    translate_chunk_with_fallback,
    translated_line_count_for_chunk,
    transform_output_path,
    write_text_preserve_bom,
)
from yml_placeholders import (
    LOCALIZATION_KEY_REF_RE,
    MarkerValidationError,
    localization_key_refs,
    protected_token_list,
    validate_protected_tokens,
)


REPAIR_RETRY_INSTRUCTION = """
Esta entrada veio de uma tradução antiga que alterou, removeu ou traduziu tokens técnicos.
Retraduza o texto original para português brasileiro natural.
Preserve exatamente todos os placeholders, comandos do jogo e referências internas de chaves.
Exemplos que nunca devem ser alterados: [ROOT.Char.GetName], $variavel$, #bold, #indent_newline:2, event_key.0001.desc:0.
""".strip()


def same_reference_multiset(left, right):
    return Counter(left) == Counter(right)


def protected_token_issue(original_text, translated_text):
    original_tokens = protected_token_list(original_text)
    translated_tokens = protected_token_list(translated_text)
    if not original_tokens and not translated_tokens:
        return None

    try:
        validate_protected_tokens(original_text, translated_text)
        return None
    except MarkerValidationError as exc:
        return {
            "message": str(exc),
            "original_tokens": original_tokens,
            "translated_tokens": translated_tokens,
        }


def normalize_spaces_after_key_repair(text):
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text.strip()


def repair_key_references_in_text(original_text, translated_text):
    original_refs = localization_key_refs(original_text)
    if not original_refs:
        return translated_text, {
            "status": "sem_referencias",
            "changed": False,
            "needs_review": False,
            "original_refs": [],
            "translated_refs": [],
            "final_refs": [],
        }

    translated_refs = localization_key_refs(translated_text)
    if same_reference_multiset(original_refs, translated_refs):
        return translated_text, {
            "status": "ok",
            "changed": False,
            "needs_review": False,
            "original_refs": original_refs,
            "translated_refs": translated_refs,
            "final_refs": translated_refs,
        }

    replacement_index = 0

    def replace_ref(_match):
        nonlocal replacement_index
        if replacement_index < len(original_refs):
            value = original_refs[replacement_index]
        else:
            value = ""
        replacement_index += 1
        return value

    repaired = LOCALIZATION_KEY_REF_RE.sub(replace_ref, translated_text)
    missing_refs = original_refs[min(len(translated_refs), len(original_refs)):]
    if missing_refs:
        separator = " " if repaired and not repaired.endswith((" ", "\t")) else ""
        repaired = f"{repaired}{separator}{' '.join(missing_refs)}"

    repaired = normalize_spaces_after_key_repair(repaired)
    final_refs = localization_key_refs(repaired)
    resolved = same_reference_multiset(original_refs, final_refs)
    needs_review = len(translated_refs) != len(original_refs)

    if resolved:
        status = "corrigido_revisar" if needs_review else "corrigido"
    else:
        status = "nao_resolvido"
        needs_review = True

    return repaired, {
        "status": status,
        "changed": repaired != translated_text,
        "needs_review": needs_review,
        "original_refs": original_refs,
        "translated_refs": translated_refs,
        "final_refs": final_refs,
    }


def replace_line_value(line, new_text):
    span = find_value_span(line)
    if span is None:
        return line
    start_q, end_q = span
    return line[:start_q + 1] + sanitize_for_yaml_value(new_text) + line[end_q:]


def retranslate_repair_entries(
    entries,
    model,
    max_chars,
    temperature,
    num_ctx,
    retries,
    debug_dir,
    glossary_text,
    input_file,
    log_callback=None,
    error_callback=None,
    progress_callback=None,
):
    if not entries:
        return {}

    unique_entries, entry_to_unique_index = deduplicate_entries(entries)
    attach_translation_line_counts(unique_entries, entry_to_unique_index, entries)
    repair_max_chars = min(max_chars, 2000)
    chunks = make_chunks(unique_entries, max_chars=repair_max_chars)
    translated_by_unique_index = {}

    log_message(
        f"  Reparo IA: {pt_count(len(entries), 'linha problemática', 'linhas problemáticas')} "
        f"em {pt_count(len(chunks), 'lote', 'lotes')} de reparo.",
        log_callback,
    )

    for chunk_number, chunk in enumerate(chunks, start=1):
        translated_entries_in_chunk = translated_line_count_for_chunk(chunk)
        context_label = (
            f"reparo {chunk_number}/{len(chunks)} "
            f"({pt_count(len(chunk), 'texto único', 'textos únicos')}, "
            f"{pt_count(translated_entries_in_chunk, 'linha', 'linhas')})"
        )
        log_message(f"  {context_label}: reenviando à IA com proteção atualizada.", log_callback)
        translated_chunk = translate_chunk_with_fallback(
            model=model,
            batch=chunk,
            temperature=temperature,
            num_ctx=num_ctx,
            retries=retries,
            debug_dir=debug_dir,
            strict_placeholders=True,
            glossary_text=glossary_text,
            retry_instruction=REPAIR_RETRY_INSTRUCTION,
            log_callback=log_callback,
            error_callback=error_callback,
            progress_callback=progress_callback,
            input_file=input_file,
            skip_failed_items=True,
            context_label=context_label,
        )
        for item in translated_chunk:
            translated_by_unique_index[int(item["id"])] = item

    result = {}
    for entry_index, entry in enumerate(entries):
        unique_index = entry_to_unique_index[entry_index]
        translated = translated_by_unique_index[unique_index]
        result[entry["key"]] = translated
    return result


def repair_file_key_references(
    original_file,
    translated_file,
    output_file,
    model,
    max_chars,
    temperature,
    num_ctx,
    retries,
    debug_dir,
    glossary_text,
    log_callback=None,
    error_callback=None,
    progress_callback=None,
):
    original_text, _original_bom = read_text_preserve_bom(original_file)
    translated_text, translated_bom = read_text_preserve_bom(translated_file)
    original_lines = original_text.splitlines(True)
    translated_lines = translated_text.splitlines(True)

    translated_entries = {
        entry["key"]: entry
        for entry in extract_keyed_entries(translated_lines)
    }

    details = []
    missing_keys = 0
    changed = False
    entries_to_retranslate = []
    issue_by_key = {}
    translated_entry_by_key = {}

    for original_entry in extract_keyed_entries(original_lines):
        key = original_entry["key"]
        translated_entry = translated_entries.get(key)
        if translated_entry is None:
            missing_keys += 1
            details.append(
                {
                    "status": "chave_nao_encontrada",
                    "file": str(translated_file),
                    "key": key,
                    "line": "",
                    "original_refs": localization_key_refs(original_entry["text"]),
                    "original_tokens": protected_token_list(original_entry["text"]),
                    "translated_refs": [],
                    "translated_tokens": [],
                    "final_refs": [],
                    "final_tokens": [],
                }
            )
            continue

        issue = protected_token_issue(
            original_entry["text"],
            translated_entry["text"],
        )
        if issue is None:
            continue

        entry = dict(original_entry)
        entry["_translation_line_count"] = 1
        entry["_translation_line_indexes"] = [original_entry["line_index"]]
        entries_to_retranslate.append(entry)
        issue_by_key[key] = issue
        translated_entry_by_key[key] = translated_entry

    if entries_to_retranslate:
        translated_by_key = retranslate_repair_entries(
            entries=entries_to_retranslate,
            model=model,
            max_chars=max_chars,
            temperature=temperature,
            num_ctx=num_ctx,
            retries=retries,
            debug_dir=debug_dir,
            glossary_text=glossary_text,
            input_file=original_file,
            log_callback=log_callback,
            error_callback=error_callback,
            progress_callback=progress_callback,
        )

    for original_entry in entries_to_retranslate:
        key = original_entry["key"]
        translated_entry = translated_entry_by_key[key]
        line_index = translated_entry["line_index"]
        old_text = translated_entry["text"]
        ai_item = translated_by_key[key]
        issue = issue_by_key[key]
        original_refs = localization_key_refs(original_entry["text"])
        status = "retraduzido_ia"
        needs_review = False

        if ai_item.get("skipped_due_error"):
            new_text, repair_info = repair_key_references_in_text(original_entry["text"], old_text)
            status = "fallback_mecanico_revisar"
            needs_review = True
            final_refs = repair_info["final_refs"]
            final_tokens = protected_token_list(new_text)
        else:
            new_text = ai_item["text"]
            final_refs = localization_key_refs(new_text)
            final_tokens = protected_token_list(new_text)
            post_issue = protected_token_issue(original_entry["text"], new_text)
            if post_issue is not None:
                repaired_text, repair_info = repair_key_references_in_text(original_entry["text"], new_text)
                new_text = repaired_text
                status = "ia_com_fallback_mecanico_revisar"
                needs_review = True
                final_refs = repair_info["final_refs"]
                final_tokens = protected_token_list(new_text)

        if new_text != old_text:
            translated_lines[line_index] = replace_line_value(translated_lines[line_index], new_text)
            changed = True

        details.append(
            {
                "status": status,
                "file": str(translated_file),
                "key": key,
                "line": line_index + 1,
                "needs_review": needs_review,
                "reason": issue["message"],
                "original_refs": original_refs,
                "original_tokens": issue["original_tokens"],
                "translated_refs": localization_key_refs(old_text),
                "translated_tokens": issue["translated_tokens"],
                "final_refs": final_refs,
                "final_tokens": final_tokens,
            }
        )

    if changed:
        write_text_preserve_bom(output_file, "".join(translated_lines), translated_bom)
    else:
        output_file.parent.mkdir(parents=True, exist_ok=True)
        if translated_file.resolve() != output_file.resolve():
            shutil.copy2(translated_file, output_file)

    return {
        "changed": changed,
        "details": details,
        "missing_keys": missing_keys,
        "lines_detected": len(entries_to_retranslate),
    }


def copy_translated_tree(translated_root, output_root):
    translated_root = Path(translated_root)
    output_root = Path(output_root)
    if translated_root.is_file():
        output_root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(translated_root, output_root / translated_root.name)
        return

    translated_resolved = translated_root.resolve()
    output_resolved = output_root.resolve()
    if translated_resolved == output_resolved:
        raise ValueError("A saida de reparo nao pode ser a mesma pasta da traducao existente.")
    try:
        output_resolved.relative_to(translated_resolved)
        raise ValueError("A saida de reparo nao pode ficar dentro da traducao existente.")
    except ValueError as exc:
        if "nao pode" in str(exc):
            raise

    output_root.mkdir(parents=True, exist_ok=True)
    for source in translated_root.rglob("*"):
        target = output_root / source.relative_to(translated_root)
        if source.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def write_repair_report(report_path, summary, details):
    report_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "Relatorio de reparo por retraducao de tokens tecnicos",
        f"Data: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        f"Arquivos verificados: {summary['files_checked']}",
        f"Arquivos com correcoes: {summary['files_repaired']}",
        f"Linhas problemáticas detectadas: {summary['lines_detected']}",
        f"Linhas retraduzidas pela IA: {summary['lines_retranslated']}",
        f"Linhas com fallback ou revisao manual: {summary['fallback_repairs']}",
        f"Linhas que precisam de revisao: {summary['lines_needing_review']}",
        f"Arquivos traduzidos nao encontrados: {summary['missing_files']}",
        f"Chaves nao encontradas nos traduzidos: {summary['missing_keys']}",
        "",
    ]

    if details:
        lines.append("Detalhes:")
        for item in details:
            lines.extend(
                [
                    "-" * 80,
                    f"Status: {item.get('status', '')}",
                    f"Arquivo: {item.get('file', '')}",
                    f"Chave: {item.get('key', '')}",
                    f"Linha traduzida: {item.get('line', '')}",
                    f"Motivo: {item.get('reason', '')}",
                    f"Refs no original: {', '.join(item.get('original_refs') or [])}",
                    f"Refs no traduzido antes: {', '.join(item.get('translated_refs') or [])}",
                    f"Refs no traduzido depois: {', '.join(item.get('final_refs') or [])}",
                    f"Tokens no original: {', '.join(item.get('original_tokens') or [])}",
                    f"Tokens no traduzido antes: {', '.join(item.get('translated_tokens') or [])}",
                    f"Tokens no traduzido depois: {', '.join(item.get('final_tokens') or [])}",
                ]
            )
    else:
        lines.append("Nenhuma linha com token tecnico quebrado precisou ser retraduzida.")

    report_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return report_path


def resolve_translated_file(source_file, input_root, translated_root, target_language, translated_index, translated_key_sets):
    expected_file = transform_output_path(source_file, input_root, translated_root, target_language)
    expected_rel = path_key(expected_file, translated_root)
    if expected_rel in translated_index:
        return translated_index[expected_rel]

    source_text, _bom = read_text_preserve_bom(source_file)
    source_keys = {entry["key"] for entry in extract_keyed_entries(source_text.splitlines(True))}
    candidate, _overlap, _ratio = find_best_translated_candidate(source_keys, translated_key_sets)
    return candidate


def output_path_for_translated(translated_file, translated_root, output_root):
    if translated_root.is_file():
        return output_root / translated_file.name
    return output_root / translated_file.relative_to(translated_root)


def repair_translation_tree(
    original_root,
    translated_root,
    output_root,
    model=DEFAULT_MODEL,
    target_language=DEFAULT_TARGET_LANGUAGE,
    max_chars=3000,
    temperature=0,
    num_ctx=32768,
    retries=5,
    debug_dir=".ollama_debug",
    glossary_text="",
    log_callback=None,
    error_callback=None,
    progress_callback=None,
):
    original_root = Path(original_root).expanduser().resolve()
    translated_root = Path(translated_root).expanduser().resolve()
    output_root = Path(output_root).expanduser().resolve()
    debug_dir = Path(debug_dir).expanduser().resolve()

    if not original_root.exists():
        raise FileNotFoundError(f"Original nao encontrado: {original_root}")
    if not translated_root.exists():
        raise FileNotFoundError(f"Traducao existente nao encontrada: {translated_root}")

    if original_root.is_file():
        source_files = [original_root]
        input_root = original_root.parent
    else:
        source_files = collect_yml_files(original_root)
        input_root = original_root

    if not source_files:
        raise RuntimeError("Nenhum arquivo .yml encontrado no original.")

    copy_translated_tree(translated_root, output_root)
    translated_index, translated_key_sets = build_translated_file_index(translated_root)

    summary = {
        "files_checked": 0,
        "files_repaired": 0,
        "lines_detected": 0,
        "lines_retranslated": 0,
        "fallback_repairs": 0,
        "lines_needing_review": 0,
        "missing_files": 0,
        "missing_keys": 0,
    }
    all_details = []

    log_message("[Reparo] Verificando tokens tecnicos em traducoes existentes.", log_callback)
    log_message(f"  Modelo: {model}", log_callback)
    log_message(f"  Original: {original_root}", log_callback)
    log_message(f"  Traducao existente: {translated_root}", log_callback)
    log_message(f"  Saida reparada: {output_root}", log_callback)

    for source_file in source_files:
        translated_file = resolve_translated_file(
            source_file=source_file,
            input_root=input_root,
            translated_root=translated_root,
            target_language=target_language,
            translated_index=translated_index,
            translated_key_sets=translated_key_sets,
        )
        if translated_file is None:
            summary["missing_files"] += 1
            all_details.append(
                {
                    "status": "arquivo_traduzido_nao_encontrado",
                    "file": str(source_file),
                    "key": "",
                    "line": "",
                    "original_refs": [],
                    "translated_refs": [],
                    "final_refs": [],
                }
            )
            continue

        output_file = output_path_for_translated(translated_file, translated_root, output_root)
        result = repair_file_key_references(
            original_file=source_file,
            translated_file=translated_file,
            output_file=output_file,
            model=model,
            max_chars=max_chars,
            temperature=temperature,
            num_ctx=num_ctx,
            retries=retries,
            debug_dir=debug_dir,
            glossary_text=glossary_text,
            log_callback=log_callback,
            error_callback=error_callback,
            progress_callback=progress_callback,
        )
        summary["files_checked"] += 1
        summary["missing_keys"] += result["missing_keys"]
        summary["lines_detected"] += result["lines_detected"]
        if result["changed"]:
            summary["files_repaired"] += 1
        summary["lines_retranslated"] += sum(
            1 for item in result["details"]
            if item["status"] == "retraduzido_ia"
        )
        summary["fallback_repairs"] += sum(
            1 for item in result["details"]
            if item["status"] in {"fallback_mecanico_revisar", "ia_com_fallback_mecanico_revisar"}
        )
        summary["lines_needing_review"] += sum(
            1 for item in result["details"]
            if item.get("needs_review")
        )
        all_details.extend(result["details"])

    report_path = write_repair_report(
        debug_dir / "reparo_referencias_chaves.txt",
        summary,
        all_details,
    )
    summary["report_path"] = str(report_path)

    log_message(
        "[Reparo concluido] "
        f"Arquivos verificados: {summary['files_checked']} | "
        f"Arquivos com correcoes: {summary['files_repaired']} | "
        f"Detectadas: {summary['lines_detected']} | "
        f"Retraduzidas: {summary['lines_retranslated']} | "
        f"Fallback: {summary['fallback_repairs']} | "
        f"Revisar: {summary['lines_needing_review']} | "
        f"Relatorio: {report_path}",
        log_callback,
    )
    return summary


def main():
    parser = argparse.ArgumentParser(
        description="Retraduz linhas com tokens tecnicos quebrados em arquivos .yml ja traduzidos."
    )
    parser.add_argument("--original", required=True, help="Pasta ou arquivo original.")
    parser.add_argument("--translated", required=True, help="Pasta ou arquivo traduzido existente.")
    parser.add_argument("--output", required=True, help="Pasta onde salvar a copia reparada.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Modelo do Ollama. Padrao: {DEFAULT_MODEL}")
    parser.add_argument(
        "--target-language",
        default=DEFAULT_TARGET_LANGUAGE,
        help=(
            "Slot tecnico usado em pasta, arquivo e cabecalho. "
            f"Nao muda o idioma do texto, que e portugues brasileiro. Padrao: {DEFAULT_TARGET_LANGUAGE}"
        ),
    )
    parser.add_argument("--max-chars", type=int, default=3000, help="Tamanho aproximado de cada lote em caracteres.")
    parser.add_argument("--temperature", type=float, default=0.0, help="Temperatura do modelo.")
    parser.add_argument("--num-ctx", type=int, default=32768, help="Janela de contexto enviada ao Ollama.")
    parser.add_argument("--retries", type=int, default=5, help="Tentativas por lote em caso de erro.")
    parser.add_argument("--debug-dir", default=".ollama_debug", help="Pasta onde salvar o relatorio de reparo.")
    parser.add_argument("--glossary", default="", help="Arquivo opcional de glossario / guia de estilo.")
    args = parser.parse_args()

    try:
        glossary_text = read_optional_text_file(args.glossary)
        repair_translation_tree(
            original_root=args.original,
            translated_root=args.translated,
            output_root=args.output,
            model=args.model,
            target_language=args.target_language,
            max_chars=args.max_chars,
            temperature=args.temperature,
            num_ctx=args.num_ctx,
            retries=args.retries,
            debug_dir=args.debug_dir,
            glossary_text=glossary_text,
        )
    except Exception as exc:
        print(f"Erro no reparo: {compact_log_text(exc)}")
        raise


if __name__ == "__main__":
    main()
