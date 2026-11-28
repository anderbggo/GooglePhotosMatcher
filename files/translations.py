"""Interface texts and Spanish translations of log messages."""

TEXT = {
    "en": {
        "advanced": "Advanced options",
        "advanced_active": "Advanced options \u00b7 {count} active",
        "merge_no_parts": "No Takeout parts to merge were found in this folder",
        "multipart_hint": "Found {count} Takeout parts. Files split between parts are matched automatically",
        "theme": "Theme", "language": "Language", "system": "System", "light": "Light", "dark": "Dark",
        "folder": "Google Takeout folder", "browse": "Browse", "match": "Match", "preview": "Preview",
        "cancel": "Cancel", "matched": "Matched", "errors": "Errors",
        "unmatched": "Unmatched", "activity": "Activity", "ready": "Ready", "scanning": "Scanning...",
        "in_place": "Keep files in original folders (in-place)",
        "in_place_tip": "Preserve folder structure and restore media where it is without creating MatchedMedia",
        "merge_takeouts": "Merge Takeout parts into one folder",
        "merge_takeouts_tip": "When the folder has several Takeout parts, move their files into one combined folder before restoring, so split years and albums are joined. Only needed if you keep files in their original folders: files split between parts are matched anyway",
        "parallel": "Parallel processing",
        "parallel_tip": "Process a few files at once, each worker with its own ExifTool. Usually somewhat faster on large libraries; the gain depends on the disk and antivirus",
        "hardware_note": "Detected: {cores} CPU threads | {ram_gb} GB RAM",
        "folder_dynamic_note": "Selected folder: {total_files} files ({size_str}) \u00b7 estimated time {eta}",
        "scroll_bottom": "Scroll to bottom",
        "finishing": "Finishing current file...", "invalid_folder": "Invalid Takeout folder",
        "cancelled": "Cancelled", "preview_done": "Preview complete", "done": "Restoration complete",
        "results": "Open results", "report": "Open report", "about": "\u24d8  About", "support": "\u2661  Support me",
        "about_tip": "About Google Photos Matcher", "support_tip": "Support the developer",
        "theme_tip": "Choose the app theme", "language_tip": "Choose the app language",
        "browser_failed": "Could not open browser: {detail}", "preferences_failed": "Could not save preferences: {detail}",
        "backup_title": "A backup is a good idea",
        "backup_message": "Make a backup of this folder before continuing. Future-you is a big fan of backups.\n\nGPMatcher edits the originals. Restored media go into the flat MatchedMedia folder; originals of edited photos go into the flat EditedRaw folder. Takeout subfolders are not recreated; enable \"Keep files in original folders\" to leave media where they are instead. Name clashes get a number (photo(1).jpg), never overwriting existing files. Successful matches delete their JSON; failed or unmatched files keep theirs.\n\nThere is no automatic backup or undo. A failed write may have changed some metadata. GPMatcher restores dates, not the past.",
        "backup_continue": "Continue and match",
        "force": "Force match", "force_tip": "Retry errors and unmatched files with riskier fixes",
        "force_title": "Force match the remaining files?",
        "force_message": "Make a backup before continuing. GPMatcher retries failed or unmatched files with riskier fixes:\n\n\u2022 Correct extensions using the real file content (for example, a PNG named .jpg).\n\u2022 Ignore minor errors, rebuild damaged metadata or, as a last resort, remove existing metadata (camera, lens, etc.) before writing the Google Photos data.\n\u2022 Use the only file with the same name and another extension, or the only matching file in another folder; discard invalid GPS or descriptions.\n\u2022 Take the date from the file name or the file itself when the JSON has no valid date or is damaged (a damaged JSON is kept).\n\u2022 Copy a Live Photo identifier to the half that is missing it.\n\nMetadata repair retries use a temporary copy, replacing the original only on success. Live Photos only get the non-destructive retry.\n\nResults: MatchedMedia/ForcedMatches; edited originals: EditedRaw/ForcedMatches. Files that still fail keep their JSON, count as unmatched and appear in the CSV report. MKV files, files without any usable date and ambiguous matches cannot be forced.",
        "force_continue": "Force match",
        "multipart_dialog_title": "Multi-Part Takeout Detected",
        "multipart_dialog_desc": "Google Takeout splits large exports into parts, so one year or album can be scattered across them. When you click Match (after the backup warning), the files of these parts are moved into one combined folder and restored there. Nothing is overwritten and Preview never moves files.",
        "multipart_detected_parts_header": "Detected Partitions ({count}):",
        "multipart_folder_name_label": "Name of the combined folder:",
        "multipart_parent_hint": "Will be created in: {parent}",
        "multipart_confirm": "Merge when restoring",
        "multipart_skip": "Cancel",
        "multipart_skipped_log": "Multi-part merge skipped: folders will be kept separate",
    },
    "es": {
        "advanced": "Opciones avanzadas",
        "advanced_active": "Opciones avanzadas \u00b7 activas: {count}",
        "merge_no_parts": "No se han encontrado partes de Takeout que combinar en esta carpeta",
        "multipart_hint": "Se han encontrado {count} partes de Takeout. Los archivos repartidos entre partes se emparejan autom\u00e1ticamente",
        "theme": "Tema", "language": "Idioma", "system": "Sistema", "light": "Claro", "dark": "Oscuro",
        "folder": "Carpeta de Google Takeout", "browse": "Elegir carpeta", "match": "Restaurar", "preview": "Vista previa",
        "cancel": "Cancelar", "matched": "Restaurados", "errors": "Errores",
        "unmatched": "Sin pareja", "activity": "Actividad", "ready": "Listo", "scanning": "Analizando...",
        "in_place": "Conservar en carpetas originales (in situ)",
        "in_place_tip": "Conservar la estructura de carpetas y restaurar los archivos en su lugar sin crear MatchedMedia",
        "merge_takeouts": "Combinar las partes de Takeout en una carpeta",
        "merge_takeouts_tip": "Si la carpeta tiene varias partes de Takeout, mover sus archivos a una carpeta combinada antes de restaurar para unir a\u00f1os y \u00e1lbumes divididos. Solo hace falta si conservas las carpetas originales: los archivos repartidos entre partes se emparejan igualmente",
        "parallel": "Procesamiento en paralelo",
        "parallel_tip": "Procesar varios archivos a la vez, cada hilo con su propio ExifTool. Suele ser algo más rápido en bibliotecas grandes; la mejora depende del disco y del antivirus",
        "hardware_note": "Detectado: {cores} hilos de CPU | {ram_gb} GB RAM",
        "folder_dynamic_note": "Carpeta seleccionada: {total_files} archivos ({size_str}) \u00b7 tiempo estimado {eta}",
        "scroll_bottom": "Desplazarse al final",
        "finishing": "Finalizando archivo actual...", "invalid_folder": "Carpeta de Takeout no v\u00e1lida",
        "cancelled": "Cancelado", "preview_done": "Vista previa completada", "done": "Restauraci\u00f3n completada",
        "results": "Abrir resultados", "report": "Abrir informe", "about": "\u24d8  Acerca de", "support": "\u2661  Apoyarme",
        "about_tip": "Acerca de Google Photos Matcher", "support_tip": "Apoyar al desarrollador",
        "theme_tip": "Elegir el tema de la aplicaci\u00f3n", "language_tip": "Elegir el idioma de la aplicaci\u00f3n",
        "browser_failed": "No se pudo abrir el navegador: {detail}", "preferences_failed": "No se pudieron guardar las preferencias: {detail}",
        "backup_title": "Una copia de seguridad viene bien",
        "backup_message": "Recomendamos hacer una copia de esta carpeta antes de continuar. Tu yo del futuro te lo agradecer\u00e1; quiz\u00e1 hasta te invite a un caf\u00e9.\n\nGPMatcher modifica los originales. Los restaurados van a la carpeta plana MatchedMedia y los originales de fotos editadas a la carpeta plana EditedRaw. No se recrean las subcarpetas de Takeout; activa \"Conservar en carpetas originales\" para dejar los archivos donde est\u00e1n. Los nombres repetidos reciben un n\u00famero (photo(1).jpg), sin sobrescribir archivos. Las parejas completadas pierden su JSON; los archivos con errores o sin pareja lo conservan.\n\nNo hay copia autom\u00e1tica ni deshacer. Un fallo de escritura puede dejar metadatos cambiados. Restauramos fechas, no viajamos en el tiempo.",
        "backup_continue": "Continuar y restaurar",
        "force": "Forzar", "force_tip": "Reintentar errores y archivos sin pareja con arreglos m\u00e1s arriesgados",
        "force_title": "\u00bfForzar los archivos pendientes?",
        "force_message": "Haz una copia de seguridad antes de continuar. GPMatcher reintenta archivos con errores o sin pareja con arreglos m\u00e1s arriesgados:\n\n\u2022 Corregir extensiones seg\u00fan el contenido real (por ejemplo, un PNG llamado .jpg).\n\u2022 Ignorar errores menores, reconstruir metadatos da\u00f1ados o, como \u00faltimo recurso, borrar metadatos existentes (c\u00e1mara, objetivo, etc.) antes de escribir los de Google Fotos.\n\u2022 Usar el \u00fanico archivo con el mismo nombre y otra extensi\u00f3n, o el \u00fanico archivo que encaja en otra carpeta; descartar GPS o descripciones no v\u00e1lidos.\n\u2022 Tomar la fecha del nombre o del propio archivo si el JSON no tiene una fecha v\u00e1lida o est\u00e1 da\u00f1ado (un JSON da\u00f1ado se conserva).\n\u2022 Copiar el identificador Live Photo a la mitad que no lo tiene.\n\nLos reintentos de reparaci\u00f3n usan una copia temporal y solo sustituyen el original si tienen \u00e9xito. Las Live Photos solo reciben el reintento no destructivo.\n\nResultados: MatchedMedia/ForcedMatches; originales editados: EditedRaw/ForcedMatches. Los fallos conservan su JSON, cuentan como sin pareja y aparecen en el informe CSV. No se pueden forzar MKV, archivos sin ninguna fecha utilizable ni parejas ambiguas.",
        "force_continue": "Forzar",
        "multipart_dialog_title": "Partes Múltiples de Takeout Detectadas",
        "multipart_dialog_desc": "Google Takeout divide las exportaciones grandes en partes, as\u00ed que un a\u00f1o o \u00e1lbum puede quedar repartido. Al pulsar Restaurar (tras el aviso de copia de seguridad), los archivos de estas partes se mueven a una carpeta combinada y se restauran ah\u00ed. No se sobrescribe nada y la vista previa nunca mueve archivos.",
        "multipart_detected_parts_header": "Particiones detectadas ({count}):",
        "multipart_folder_name_label": "Nombre de la carpeta combinada:",
        "multipart_parent_hint": "Se creará en: {parent}",
        "multipart_confirm": "Combinar al restaurar",
        "multipart_skip": "Cancelar",
        "multipart_skipped_log": "Fusión de partes múltiples omitida: las carpetas se mantendrán separadas",
    },
}
SPANISH_MESSAGES = {
    "No JSON files found in the selected folder": "No se encontraron archivos JSON en la carpeta seleccionada",
    "Select the original Takeout folder, not an output folder": "Selecciona la carpeta original de Takeout, no una carpeta de resultados",
    "Missing photo timestamp": "Falta la fecha de la foto", "Invalid photo timestamp": "Fecha de la foto no v\u00e1lida",
    "Invalid GPS coordinates": "Coordenadas GPS no v\u00e1lidas", "Invalid description": "Descripci\u00f3n no v\u00e1lida",
    "Invalid JSON title": "T\u00edtulo del JSON no v\u00e1lido", "JSON metadata must be an object": "Los metadatos JSON deben ser un objeto",
    "Not a photo/video metadata sidecar": "No es un JSON de metadatos de foto o v\u00eddeo",
    "Cancelled before writing": "Cancelado antes de escribir",
    "No confirmed metadata match; original left untouched": "Sin metadatos asociados; original sin modificar",
    "Multiple companion videos; automatic pairing skipped": "Varios v\u00eddeos posibles; no se han asociado autom\u00e1ticamente",
    "Live Photo identifiers are missing or different; video left untouched": "Identificadores Live Photo ausentes o distintos; v\u00eddeo sin modificar",
    "Live Photo identifier changed during metadata writing; output not published": "El identificador Live Photo ha cambiado; resultado no publicado",
    "Live Photo identifier changed during metadata writing; media left in original folder": "El identificador Live Photo ha cambiado; archivos en su carpeta original",
    "MKV metadata cannot be written by ExifTool; original and JSON left untouched": "ExifTool no puede escribir metadatos MKV; original y JSON sin modificar",
    "ExifTool is required for this file. Use the standalone build, or install ExifTool on PATH when running the Python source.": "Este archivo necesita ExifTool. Usa el EXE completo o instala ExifTool en PATH si ejecutas el c\u00f3digo Python.",
}
SPANISH_PREFIXES = {
    "No unambiguous media match for ": "No se pudo identificar una pareja \u00fanica para ",
    "Ambiguous match: ": "Coincidencia ambigua: ", "Duplicate sidecar for ": "JSON duplicado para ",
    "Conflicting JSON sidecars for ": "JSON contradictorios para ",
    "Live Photo check skipped: ": "Comprobaci\u00f3n Live Photo omitida: ",
    "ExifTool failed: ": "Error de ExifTool: ", "ExifTool could not write requested metadata: ": "ExifTool no pudo escribir los metadatos: ",
    "Creation time unchanged: ": "Fecha de creaci\u00f3n sin modificar: ", "Scanning: ": "Analizando: ",
    "Could not open browser: ": "No se pudo abrir el navegador: ",
    "Could not save preferences: ": "No se pudieron guardar las preferencias: ",
    "Force match failed: ": "Forzado fallido: ", "Force match: ": "Forzado: ",
    "Self-healed: ": "Autorreparado: ", "Self-healing failed: ": "Autorreparación fallida: ",
    "Consolidated: ": "Consolidado: ", "Takeout consolidation complete: ": "Consolidación de Takeout completada: ",
}
SPANISH_LOG_STATUS = {"RESTORED": "RESTAURADO", "ALREADY_RESTORED": "YA RESTAURADO", "PREVIEW": "VISTA PREVIA", "ERROR": "ERROR", "SKIPPED": "OMITIDO", "CANCELLED": "CANCELADO", "UNMATCHED": "SIN PAREJA", "Report": "Informe"}


def text(language, key, **values):
    return TEXT.get(language, TEXT["en"])[key].format(**values)


def format_number(value, language):
    formatted = f"{value:,}"
    return formatted.replace(",", ".") if language == "es" else formatted


def localize_message(message, language):
    if language != "es":
        return message
    if message in SPANISH_MESSAGES:
        return SPANISH_MESSAGES[message]
    for prefix, translated in SPANISH_PREFIXES.items():
        if message.startswith(prefix):
            return translated + message[len(prefix):]
    status, separator, content = message.partition(": ")
    if separator and status in SPANISH_LOG_STATUS:
        filename, detail_separator, details = content.partition(" | ")
        if detail_separator:
            content = filename + detail_separator + localize_message(details, language)
        elif status == "ERROR":
            content = localize_message(content, language)
        return SPANISH_LOG_STATUS[status] + separator + content
    return message
