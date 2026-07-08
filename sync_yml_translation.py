import hashlib
import json
import re
import time
from pathlib import Path

from retry_policy import (
    RECOVERABLE_FILE_ATTEMPTS,
    can_retry_file_after_error,
    recoverable_file_retry_delay,
    should_skip_file_after_recovery,
)
from translate_yml_ollama_v3 import (
    UNTRANSLATED_RETRY_INSTRUCTION,
    attach_translation_line_counts,
    compact_log_text,
    deduplicate_entries,
    emit_error,
    emit_progress,
    extract_entries,
    find_untranslated_suspects,
    find_value_span,
    has_utf8_bom,
    log_message,
    make_chunks,
    pt_count,
    read_text_preserve_bom,
    save_untranslated_suspect_report,
    sanitize_for_yaml_value,
    transform_header,
    transform_output_path,
    translate_chunk_with_fallback,
    translated_line_count_for_chunk,
    write_text_preserve_bom,
)


MANIFEST_NAME = ".traducao_sync_manifest.json"


def path_key(path: Path, root: Path):
    return path.relative_to(root).as_posix()


def text_hash(text: str):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def source_file_hash(path: Path):
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest()


def load_manifest(root: Path):
    path = root / MANIFEST_NAME
    if not path.exists():
        return {"version": 1, "files": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"version": 1, "files": {}}


def save_manifest(root: Path, manifest):
    root.mkdir(parents=True, exist_ok=True)
    path = root / MANIFEST_NAME
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def entry_key_from_line(line: str):
    span = find_value_span(line)
    if span is None:
        return None
    colon = line.find(":")
    if colon == -1:
        return None
    key = line[:colon].strip()
    return key or None


def extract_keyed_entries(lines):
    entries = []
    for entry in extract_entries(lines):
        line = lines[entry["line_index"]]
        key = entry_key_from_line(line)
        if key:
            item = dict(entry)
            item["key"] = key
            entries.append(item)
    return entries


def keyed_text_map(lines):
    result = {}
    for entry in extract_keyed_entries(lines):
        result[entry["key"]] = entry["text"]
    return result


def replace_keyed_entries(lines, keyed_translations):
    new_lines = list(lines)
    for entry in extract_keyed_entries(new_lines):
        key = entry["key"]
        if key not in keyed_translations:
            continue
        line = new_lines[entry["line_index"]]
        span = find_value_span(line)
        if span is None:
            continue
        start_q, end_q = span
        translated_text = sanitize_for_yaml_value(keyed_translations[key])
        new_lines[entry["line_index"]] = line[:start_q + 1] + translated_text + line[end_q:]
    return new_lines


def collect_yml_files(root: Path):
    if root.is_file():
        return [root]
    return sorted(root.rglob("*.yml"))


def build_translated_file_index(translated_root: Path):
    files = collect_yml_files(translated_root) if translated_root.exists() else []
    index = {}
    key_sets = {}
    for file in files:
        try:
            text, _bom = read_text_preserve_bom(file)
            lines = text.splitlines(True)
            keys = set(keyed_text_map(lines))
        except Exception:
            keys = set()
        index[path_key(file, translated_root)] = file
        key_sets[file] = keys
    return index, key_sets


def find_best_translated_candidate(source_keys, translated_key_sets):
    if not source_keys:
        return None, 0, 0.0

    best_file = None
    best_overlap = 0
    best_ratio = 0.0

    for file, keys in translated_key_sets.items():
        if not keys:
            continue
        overlap = len(source_keys & keys)
        ratio = overlap / max(len(source_keys), 1)
        if overlap > best_overlap or (overlap == best_overlap and ratio > best_ratio):
            best_file = file
            best_overlap = overlap
            best_ratio = ratio

    if best_file is None:
        return None, 0, 0.0

    if len(source_keys) <= 3:
        if best_overlap == len(source_keys):
            return best_file, best_overlap, best_ratio
        return None, best_overlap, best_ratio

    if best_overlap >= 3 and best_ratio >= 0.5:
        return best_file, best_overlap, best_ratio

    return None, best_overlap, best_ratio


def count_sync_entries_to_translate(
    source_files,
    input_root,
    translated_root,
    target_language,
    translated_index,
    translated_key_sets,
    previous_manifest,
):
    total = 0

    for source_file in source_files:
        source_text, _source_bom = read_text_preserve_bom(source_file)
        source_lines = source_text.splitlines(True)
        source_entries = extract_keyed_entries(source_lines)
        source_key_set = {entry["key"] for entry in source_entries}

        expected_existing_file = transform_output_path(source_file, input_root, translated_root, target_language)
        expected_existing_rel = path_key(expected_existing_file, translated_root)

        base_file = None
        base_rel = ""

        if expected_existing_rel in translated_index:
            base_file = translated_index[expected_existing_rel]
            base_rel = expected_existing_rel
        else:
            candidate, _overlap, _ratio = find_best_translated_candidate(source_key_set, translated_key_sets)
            if candidate is not None:
                base_file = candidate
                base_rel = path_key(candidate, translated_root)

        translated_by_key = {}
        old_file_state = previous_manifest.get("files", {}).get(base_rel, {})
        old_entries_state = old_file_state.get("entries", {})

        if base_file and base_file.exists():
            base_text, _base_bom = read_text_preserve_bom(base_file)
            translated_by_key = keyed_text_map(base_text.splitlines(True))

        for entry in source_entries:
            key = entry["key"]
            existing_translation = translated_by_key.get(key)
            old_hash = old_entries_state.get(key, {}).get("source_hash")

            if existing_translation is None:
                total += 1
                continue

            if old_hash is None:
                continue

            if old_hash != text_hash(entry["text"]):
                total += 1

    return total


def translate_entries_for_sync(
    entries,
    model,
    max_chars,
    temperature,
    num_ctx,
    retries,
    debug_dir,
    strict_placeholders,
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
    chunks = make_chunks(unique_entries, max_chars=max_chars)
    translations_by_index = {}

    emit_progress(
        progress_callback,
        phase="chunks_created",
        input_file=str(input_file),
        entries_total=len(entries),
        unique_entries_total=len(unique_entries),
        chunks_total=len(chunks),
    )

    for chunk_number, chunk in enumerate(chunks, start=1):
        translated_entries_in_chunk = translated_line_count_for_chunk(chunk)
        context_label = (
            f"lote de sincronização {chunk_number}/{len(chunks)} "
            f"({pt_count(len(chunk), 'texto único', 'textos únicos')}, "
            f"{pt_count(translated_entries_in_chunk, 'linha', 'linhas')})"
        )
        log_message(
            f"  {context_label}: enviando ao modelo.",
            log_callback,
        )
        emit_progress(
            progress_callback,
            phase="chunk_started",
            input_file=str(input_file),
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
            chunk_number=chunk_number,
            chunks_total=len(chunks),
            items_in_chunk=len(chunk),
            translated_entries_in_chunk=translated_entries_in_chunk,
            entries_total=len(entries),
            unique_entries_total=len(unique_entries),
        )

    suspects = find_untranslated_suspects(unique_entries, translations_by_index)
    if suspects:
        emit_progress(
            progress_callback,
            phase="suspects_found",
            input_file=str(input_file),
            suspects_count=len(suspects),
        )
        log_message(
            f"  Revisão automática: {len(suspects)} textos parecem não ter sido traduzidos. Reenviando somente esses itens.",
            log_callback,
        )
        suspect_entries = []
        for suspect in suspects:
            entry = dict(unique_entries[suspect["unique_index"]])
            entry["_translation_id"] = suspect["unique_index"]
            suspect_entries.append(entry)

        try:
            suspect_chunks = make_chunks(suspect_entries, max_chars=min(max_chars, 1500))
            for chunk_number, chunk in enumerate(suspect_chunks, start=1):
                log_message(
                    f"  Revisão automática {chunk_number}/{len(suspect_chunks)}: "
                    f"reenviando {pt_count(len(chunk), 'texto suspeito', 'textos suspeitos')}.",
                    log_callback,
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
                    retry_instruction=UNTRANSLATED_RETRY_INSTRUCTION,
                    log_callback=log_callback,
                    error_callback=error_callback,
                    progress_callback=progress_callback,
                    input_file=input_file,
                    skip_failed_items=False,
                    context_label=(
                        f"revisão automática de sincronização {chunk_number}/{len(suspect_chunks)} "
                        f"({pt_count(len(chunk), 'texto suspeito', 'textos suspeitos')})"
                    ),
                )
                for item in translated_chunk:
                    translations_by_index[int(item["id"])] = item
        except Exception as e:
            log_message(
                f"  Revisão automática falhou. Mantendo traduções válidas anteriores. Motivo: {compact_log_text(e)}",
                log_callback,
            )
            emit_error(
                error_callback,
                phase="sync_selective_retry",
                message=str(e),
                input_file=str(input_file),
            )

        remaining = find_untranslated_suspects(unique_entries, translations_by_index)
        if remaining:
            emit_progress(
                progress_callback,
                phase="suspects_remaining",
                input_file=str(input_file),
                suspects_count=len(remaining),
            )
            report_path = save_untranslated_suspect_report(debug_dir, input_file, remaining)
            log_message(
                f"  Revisão automática: {len(remaining)} suspeitos permaneceram. Relatório: {report_path}",
                log_callback,
            )
        else:
            emit_progress(
                progress_callback,
                phase="suspects_resolved",
                input_file=str(input_file),
                suspects_count=0,
            )

    result = {}
    for entry_index, entry in enumerate(entries):
        unique_index = entry_to_unique_index[entry_index]
        translated = translations_by_index[unique_index]["text"]
        result[entry["key"]] = translated
    return result


def sync_translation_tree(
    original_root,
    translated_root,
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
    result_callback=None,
):
    original_root = Path(original_root).resolve()
    translated_root = Path(translated_root).resolve()
    output_root = Path(output_root).resolve()
    debug_dir = Path(debug_dir).resolve()

    if original_root.is_file():
        source_files = [original_root]
        input_root = original_root.parent
    else:
        source_files = collect_yml_files(original_root)
        input_root = original_root

    if not source_files:
        raise RuntimeError("Nenhum arquivo .yml encontrado na pasta original.")

    previous_manifest = load_manifest(translated_root)
    next_manifest = {
        "version": 1,
        "target_language": target_language,
        "files": {},
    }

    translated_index, translated_key_sets = build_translated_file_index(translated_root)
    translation_entries_total = count_sync_entries_to_translate(
        source_files=source_files,
        input_root=input_root,
        translated_root=translated_root,
        target_language=target_language,
        translated_index=translated_index,
        translated_key_sets=translated_key_sets,
        previous_manifest=previous_manifest,
    )
    used_translated_keys = set()
    summary = {
        "source_files": len(source_files),
        "new_files": 0,
        "updated_files": 0,
        "unchanged_files": 0,
        "moved_or_renamed_files": 0,
        "new_entries": 0,
        "changed_entries": 0,
        "reused_entries": 0,
        "entries_without_history": 0,
        "obsolete_files": 0,
        "failed_files": 0,
    }

    emit_progress(
        progress_callback,
        phase="sync_started",
        files_total=len(source_files),
        translation_entries_total=translation_entries_total,
    )
    log_message("[Sincronização] Iniciando comparação do original com a tradução existente.", log_callback)
    log_message(f"  Arquivos originais encontrados: {len(source_files)}", log_callback)
    log_message(
        f"  Entradas novas/alteradas para traduzir: {pt_count(translation_entries_total, 'entrada', 'entradas')}",
        log_callback,
    )

    for file_index, source_file in enumerate(source_files, start=1):
        emit_progress(
            progress_callback,
            phase="file_started",
            file_index=file_index,
            total_files=len(source_files),
            input_file=str(source_file),
        )
        log_message(f"\n[Arquivo {file_index}/{len(source_files)}] {source_file}", log_callback)

        source_text, source_bom = read_text_preserve_bom(source_file)
        source_lines = source_text.splitlines(True)
        source_entries = extract_keyed_entries(source_lines)
        source_key_set = {entry["key"] for entry in source_entries}

        expected_output_file = transform_output_path(source_file, input_root, output_root, target_language)
        expected_existing_file = transform_output_path(source_file, input_root, translated_root, target_language)
        expected_rel = path_key(expected_output_file, output_root)
        expected_existing_rel = path_key(expected_existing_file, translated_root)

        base_file = None
        base_rel = ""
        base_reason = "new"

        if expected_existing_rel in translated_index:
            base_file = translated_index[expected_existing_rel]
            base_rel = expected_existing_rel
            base_reason = "expected"
        else:
            candidate, overlap, ratio = find_best_translated_candidate(source_key_set, translated_key_sets)
            if candidate is not None:
                base_file = candidate
                base_rel = path_key(candidate, translated_root)
                base_reason = "moved"
                summary["moved_or_renamed_files"] += 1
                log_message(
                    f"  Base encontrada por chaves: usando possível arquivo movido/renomeado {candidate} "
                    f"({overlap} chaves em comum, {ratio:.0%}).",
                    log_callback,
                )

        translated_by_key = {}
        old_file_state = previous_manifest.get("files", {}).get(base_rel, {})
        old_entries_state = old_file_state.get("entries", {})

        if base_file and base_file.exists():
            base_text, _base_bom = read_text_preserve_bom(base_file)
            translated_by_key = keyed_text_map(base_text.splitlines(True))
            used_translated_keys.add(base_rel)
            if base_reason == "expected":
                log_message(f"  Base existente: {base_file}", log_callback)
        else:
            log_message("  Base existente: nenhuma. Este arquivo será traduzido do zero.", log_callback)

        keyed_output = {}
        entries_to_translate = []
        file_new = base_file is None
        file_changed = False
        reused_entries = 0
        entries_without_history = 0

        for entry in source_entries:
            key = entry["key"]
            current_hash = text_hash(entry["text"])
            existing_translation = translated_by_key.get(key)
            old_hash = old_entries_state.get(key, {}).get("source_hash")

            if existing_translation is None:
                entries_to_translate.append(entry)
                summary["new_entries"] += 1
                file_changed = True
                continue

            if old_hash is None:
                keyed_output[key] = existing_translation
                summary["entries_without_history"] += 1
                entries_without_history += 1
                reused_entries += 1
                continue

            if old_hash != current_hash:
                entries_to_translate.append(entry)
                summary["changed_entries"] += 1
                file_changed = True
                continue

            keyed_output[key] = existing_translation
            summary["reused_entries"] += 1
            reused_entries += 1

        if entries_to_translate:
            log_message(
                f"  Ação: traduzir {pt_count(len(entries_to_translate), 'entrada nova/alterada', 'entradas novas/alteradas')}; "
                f"reaproveitar {pt_count(reused_entries, 'tradução', 'traduções')}; "
                f"manter {pt_count(entries_without_history, 'entrada sem histórico', 'entradas sem histórico')}.",
                log_callback,
            )
            translated_new = None
            for recovery_attempt in range(1, RECOVERABLE_FILE_ATTEMPTS + 1):
                try:
                    translated_new = translate_entries_for_sync(
                        entries=entries_to_translate,
                        model=model,
                        max_chars=max_chars,
                        temperature=temperature,
                        num_ctx=num_ctx,
                        retries=retries,
                        debug_dir=debug_dir,
                        strict_placeholders=strict_placeholders,
                        glossary_text=glossary_text,
                        input_file=source_file,
                        log_callback=log_callback,
                        error_callback=error_callback,
                        progress_callback=progress_callback,
                    )
                    break
                except Exception as e:
                    if should_skip_file_after_recovery(e, recovery_attempt, RECOVERABLE_FILE_ATTEMPTS):
                        summary["failed_files"] += 1
                        log_message(
                            f"  Arquivo ignorado após tentativas de recuperação. "
                            f"Motivo: {compact_log_text(e)}",
                            log_callback,
                        )
                        emit_error(
                            error_callback,
                            phase="sync_file_skipped_after_recovery",
                            message=str(e),
                            input_file=str(source_file),
                        )
                        emit_progress(
                            progress_callback,
                            phase="file_failed",
                            file_index=file_index,
                            total_files=len(source_files),
                            input_file=str(source_file),
                        )
                        if result_callback:
                            result_callback(
                                {
                                    "status": "falhou",
                                    "source": str(source_file),
                                    "output": str(expected_output_file),
                                    "translated": str(base_file) if base_file else "",
                                    "new_or_changed_entries": len(entries_to_translate),
                                    "reused_entries": reused_entries,
                                    "without_history": entries_without_history,
                                }
                            )
                        break

                    if not can_retry_file_after_error(e, recovery_attempt, RECOVERABLE_FILE_ATTEMPTS):
                        raise

                    wait_seconds = recoverable_file_retry_delay(recovery_attempt)
                    log_message(
                        f"  Recuperação do arquivo: erro transitório do Ollama/conexão. "
                        f"Tentando novamente em {wait_seconds}s "
                        f"({recovery_attempt + 1}/{RECOVERABLE_FILE_ATTEMPTS}). "
                        f"Motivo: {compact_log_text(e)}",
                        log_callback,
                    )
                    emit_error(
                        error_callback,
                        phase="file_retry",
                        message=str(e),
                        input_file=str(source_file),
                        attempt=recovery_attempt,
                        retries=RECOVERABLE_FILE_ATTEMPTS,
                    )
                    emit_progress(
                        progress_callback,
                        phase="file_retry_wait",
                        input_file=str(source_file),
                        file_index=file_index,
                        total_files=len(source_files),
                        attempt=recovery_attempt,
                        retries=RECOVERABLE_FILE_ATTEMPTS,
                        wait_seconds=wait_seconds,
                    )
                    time.sleep(wait_seconds)

            if translated_new is None:
                continue
            keyed_output.update(translated_new)
        else:
            log_message(
                f"  Ação: nenhuma entrada nova/alterada. "
                f"Reaproveitando {pt_count(reused_entries, 'tradução existente', 'traduções existentes')}.",
                log_callback,
            )

        new_lines = replace_keyed_entries(source_lines, keyed_output)
        new_lines = transform_header(new_lines, target_language)
        write_text_preserve_bom(expected_output_file, "".join(new_lines), source_bom)

        file_state = {
            "source_rel": path_key(source_file, input_root),
            "source_file_hash": source_file_hash(source_file),
            "base_translated_rel": base_rel,
            "entries": {
                entry["key"]: {
                    "source_hash": text_hash(entry["text"]),
                    "line": entry["line_index"] + 1,
                }
                for entry in source_entries
            },
        }
        next_manifest["files"][expected_rel] = file_state

        if file_new:
            summary["new_files"] += 1
            status = "novo"
        elif file_changed or base_reason == "moved":
            summary["updated_files"] += 1
            status = "atualizado"
        else:
            summary["unchanged_files"] += 1
            status = "reaproveitado"

        if result_callback:
            result_callback(
                {
                    "status": status,
                    "source": str(source_file),
                    "output": str(expected_output_file),
                    "translated": str(base_file) if base_file else "",
                    "new_or_changed_entries": len(entries_to_translate),
                    "reused_entries": reused_entries,
                    "without_history": entries_without_history,
                }
            )

        log_message(f"  Resultado: arquivo {status}. Salvo em: {expected_output_file}", log_callback)
        emit_progress(
            progress_callback,
            phase="file_saved",
            file_index=file_index,
            total_files=len(source_files),
            input_file=str(source_file),
            output_file=str(expected_output_file),
        )

    existing_translated_rels = set(translated_index)
    obsolete_rels = sorted(existing_translated_rels - used_translated_keys)
    summary["obsolete_files"] = len(obsolete_rels)

    if obsolete_rels:
        report_path = debug_dir / "arquivos_traduzidos_obsoletos.txt"
        debug_dir.mkdir(parents=True, exist_ok=True)
        report_path.write_text("\n".join(obsolete_rels), encoding="utf-8")
        log_message(
            f"\n[Aviso] {len(obsolete_rels)} arquivos traduzidos não existem mais no original atual. "
            f"Relatório: {report_path}",
            log_callback,
        )

    manifest_path = save_manifest(output_root, next_manifest)
    log_message(f"\n[Sincronização] Manifesto salvo em: {manifest_path}", log_callback)
    log_message(
        "[Sincronização concluída] "
        f"Novos: {summary['new_files']} | "
        f"Atualizados: {summary['updated_files']} | "
        f"Reaproveitados: {summary['unchanged_files']} | "
        f"Possíveis movidos/renomeados: {summary['moved_or_renamed_files']} | "
        f"Entradas novas: {summary['new_entries']} | "
        f"Entradas alteradas: {summary['changed_entries']}",
        log_callback,
    )
    return summary
