import os
import queue
import threading
import traceback
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from retry_policy import is_transient_ollama_failure
from repair_yml_key_refs import repair_translation_tree
from sync_yml_translation import sync_translation_tree
from translate_yml_ollama_v3 import (
    DEFAULT_MODEL,
    DEFAULT_TARGET_LANGUAGE,
    extract_entries,
    read_optional_text_file,
    read_text_preserve_bom,
    translate_file_with_recovery,
)


APP_TITLE = "Tradutor YML Ollama"


class TranslatorApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1040x760")
        self.root.minsize(860, 620)

        self.base_dir = Path.cwd()
        self.event_queue = queue.Queue()
        self.worker = None
        self.running = False
        self.error_events = {}
        self.problem_events = {}
        self.pending_issue_counts = {}
        self.total_files = 0
        self.completed_files = 0
        self.current_debug_dir = self.base_dir / ".ollama_debug"
        self.error_log_path = self.current_debug_dir / "erros_gui.log"

        self.input_var = tk.StringVar(value=str(self.base_dir / "entrada"))
        self.output_var = tk.StringVar(value=str(self.base_dir / "saida"))
        self.debug_var = tk.StringVar(value=str(self.current_debug_dir))
        self.glossary_var = tk.StringVar(value="")
        self.sync_original_var = tk.StringVar(value=str(self.base_dir / "entrada"))
        self.sync_translated_var = tk.StringVar(value=str(self.base_dir / "saida"))
        self.sync_output_var = tk.StringVar(value=str(self.base_dir / "saida_sincronizada"))
        self.repair_original_var = tk.StringVar(value=str(self.base_dir / "entrada"))
        self.repair_translated_var = tk.StringVar(value=str(self.base_dir / "saida"))
        self.repair_output_var = tk.StringVar(value=str(self.base_dir / "saida_reparada"))
        self.model_var = tk.StringVar(value=DEFAULT_MODEL)
        self.target_var = tk.StringVar(value=DEFAULT_TARGET_LANGUAGE)
        self.max_chars_var = tk.StringVar(value="3000")
        self.temperature_var = tk.StringVar(value="0")
        self.num_ctx_var = tk.StringVar(value="32768")
        self.retries_var = tk.StringVar(value="5")
        self.strict_var = tk.BooleanVar(value=True)

        self.status_var = tk.StringVar(value="Pronto")
        self.file_status_var = tk.StringVar(value="Nenhum arquivo em andamento")
        self.count_status_var = tk.StringVar(value="0 de 0 arquivos")
        self.chunk_status_var = tk.StringVar(value="0 de 0 lotes")
        self.translation_progress_var = tk.StringVar(value="0% - 0 de 0 linhas")
        self.attempt_status_var = tk.StringVar(value="Tentativa: -")
        self.last_action_var = tk.StringVar(value="Última ação: aguardando")
        self.problem_summary_var = tk.StringVar(value="Retries: 0 | Divisões: 0 | Ignoradas: 0 | Pendentes: 0 não trad. | 0 suspeitos")
        self.total_translation_entries = 0
        self.completed_translation_entries = 0
        self.current_file_progress_start = 0
        self.retry_count = 0
        self.batch_split_count = 0
        self.skipped_line_count = 0
        self.untranslated_count = 0
        self.suspect_count = 0

        self.configure_style()
        self.build_ui()
        self.root.after(100, self.drain_events)

    def configure_style(self):
        style = ttk.Style()
        style.theme_use("clam")

        self.colors = {
            "bg": "#F7FAF9",
            "surface": "#FFFFFF",
            "surface_alt": "#E8F1F4",
            "text": "#134E4A",
            "muted": "#4B6B68",
            "primary": "#0D9488",
            "primary_dark": "#0F766E",
            "danger": "#DC2626",
            "border": "#A7DCD7",
        }

        self.root.configure(bg=self.colors["bg"])
        style.configure(".", font=("Segoe UI", 10), background=self.colors["bg"], foreground=self.colors["text"])
        style.configure("TFrame", background=self.colors["bg"])
        style.configure("Surface.TFrame", background=self.colors["surface"], relief="solid", borderwidth=1)
        style.configure("TLabel", background=self.colors["bg"], foreground=self.colors["text"])
        style.configure("Muted.TLabel", background=self.colors["bg"], foreground=self.colors["muted"])
        style.configure("Surface.TLabel", background=self.colors["surface"], foreground=self.colors["text"])
        style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"), background=self.colors["bg"], foreground=self.colors["text"])
        style.configure("Section.TLabel", font=("Segoe UI", 10, "bold"), background=self.colors["surface"], foreground=self.colors["text"])
        style.configure("TButton", padding=(12, 7), background=self.colors["surface_alt"], foreground=self.colors["text"])
        style.map("TButton", background=[("active", "#D5ECE9"), ("disabled", "#EEF2F2")])
        style.configure("Primary.TButton", background=self.colors["primary"], foreground="#FFFFFF")
        style.map("Primary.TButton", background=[("active", self.colors["primary_dark"]), ("disabled", "#9CCFCC")])
        style.configure("Danger.TLabel", background=self.colors["surface"], foreground=self.colors["danger"])
        style.configure("Horizontal.TProgressbar", troughcolor="#D7EAE8", background=self.colors["primary"], bordercolor="#D7EAE8")
        style.configure("TNotebook", background=self.colors["bg"], borderwidth=0)
        style.configure("TNotebook.Tab", padding=(14, 8))
        style.configure("Treeview", rowheight=26, fieldbackground=self.colors["surface"], background=self.colors["surface"])

    def build_ui(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(3, weight=1)

        header = ttk.Frame(self.root, padding=(18, 12, 18, 6))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=APP_TITLE, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text="Tradução local de arquivos .yml com progresso em tempo real e registro de erros.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(3, 0))

        self.build_model_panel()
        self.build_progress_panel()
        self.build_tabs()

    def build_model_panel(self):
        panel = ttk.Frame(self.root, padding=12, style="Surface.TFrame")
        panel.grid(row=1, column=0, sticky="ew", padx=18, pady=(6, 8))
        for col in range(12):
            panel.columnconfigure(col, weight=1)

        ttk.Label(panel, text="Configurações do modelo", style="Section.TLabel").grid(
            row=0,
            column=0,
            columnspan=12,
            sticky="w",
        )

        self.add_model_field(panel, 1, 0, "Modelo", self.model_var, width=22)
        self.add_model_field(panel, 1, 2, "Slot técnico", self.target_var, width=12)
        self.add_model_field(panel, 1, 4, "Max chars", self.max_chars_var, width=10)
        self.add_model_field(panel, 1, 6, "Temperatura", self.temperature_var, width=10)
        self.add_model_field(panel, 1, 8, "Num ctx", self.num_ctx_var, width=10)
        self.add_model_field(panel, 1, 10, "Tentativas", self.retries_var, width=10)

        self.strict_check = ttk.Checkbutton(
            panel,
            text="Validação rígida de placeholders",
            variable=self.strict_var,
        )
        self.strict_check.grid(row=3, column=0, columnspan=4, sticky="w", pady=(10, 0))
        ttk.Label(
            panel,
            text="O texto é traduzido para português. O slot técnico define pasta, arquivo e cabeçalho, por exemplo spanish.",
            style="Muted.TLabel",
        ).grid(row=4, column=0, columnspan=12, sticky="w", pady=(6, 0))

    def add_model_field(self, parent, row, col, label, variable, width=12):
        field = ttk.Frame(parent, style="Surface.TFrame")
        field.grid(row=row, column=col, columnspan=2, sticky="ew", padx=(0, 10), pady=(8, 0))
        field.columnconfigure(0, weight=1)
        ttk.Label(field, text=label, style="Surface.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(field, textvariable=variable, width=width).grid(row=1, column=0, sticky="ew", pady=(3, 0))

    def build_tabs(self):
        notebook = ttk.Notebook(self.root)
        notebook.grid(row=3, column=0, sticky="nsew", padx=18, pady=(0, 18))
        self.build_translate_tab(notebook)
        self.build_sync_tab(notebook)
        self.build_repair_tab(notebook)
        self.build_problem_tab(notebook)
        self.build_log_tab(notebook)
        self.build_error_tab(notebook)

    def build_translate_tab(self, notebook):
        frame = ttk.Frame(notebook, padding=12)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        form = ttk.Frame(frame, padding=12, style="Surface.TFrame")
        form.grid(row=0, column=0, sticky="ew")
        for col in range(6):
            form.columnconfigure(col, weight=1)

        ttk.Label(form, text="Entrada", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.add_input_row(form, 1)

        ttk.Label(form, text="Saída", style="Section.TLabel").grid(row=2, column=0, sticky="w", pady=(10, 0))
        self.add_path_row(form, 3, self.output_var, self.choose_output, "Pasta de saída")

        ttk.Label(form, text="Debug", style="Section.TLabel").grid(row=4, column=0, sticky="w", pady=(10, 0))
        self.add_path_row(form, 5, self.debug_var, self.choose_debug, "Pasta de debug")

        ttk.Label(form, text="Glossário / guia de estilo", style="Section.TLabel").grid(
            row=6,
            column=0,
            sticky="w",
            pady=(10, 0),
        )
        self.add_path_row(form, 7, self.glossary_var, self.choose_glossary, "Arquivo de glossário")

        actions = ttk.Frame(form, style="Surface.TFrame")
        actions.grid(row=8, column=0, columnspan=6, sticky="ew", pady=(10, 0))
        actions.columnconfigure(0, weight=1)
        ttk.Label(
            actions,
            text="Traduz uma pasta ou arquivo .yml para a pasta de saída.",
            style="Surface.TLabel",
        ).grid(row=0, column=0, sticky="w")
        self.start_button = ttk.Button(
            actions,
            text="Iniciar tradução",
            style="Primary.TButton",
            command=self.start_translation,
        )
        self.start_button.grid(row=0, column=1, sticky="e")
        ttk.Button(actions, text="Abrir saída", command=self.open_output).grid(row=0, column=2, sticky="e", padx=(8, 0))
        ttk.Button(actions, text="Abrir debug", command=self.open_debug).grid(row=0, column=3, sticky="e", padx=(8, 0))

        ttk.Label(
            frame,
            text="Use a aba Log para acompanhar detalhes e a aba Erros para revisar falhas.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="nw", pady=(10, 0))
        notebook.add(frame, text="Traduzir")

    def build_sync_tab(self, notebook):
        sync_frame = ttk.Frame(notebook, padding=12)
        sync_frame.columnconfigure(0, weight=1)
        sync_frame.rowconfigure(2, weight=1)

        form = ttk.Frame(sync_frame, padding=12, style="Surface.TFrame")
        form.grid(row=0, column=0, sticky="ew")
        for col in range(6):
            form.columnconfigure(col, weight=1)

        ttk.Label(form, text="Original atualizado", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.add_sync_path_row(form, 1, self.sync_original_var, self.choose_sync_original, "Pasta original atualizada")

        ttk.Label(form, text="Tradução existente", style="Section.TLabel").grid(row=2, column=0, sticky="w", pady=(10, 0))
        self.add_sync_path_row(form, 3, self.sync_translated_var, self.choose_sync_translated, "Pasta traduzida existente")

        ttk.Label(form, text="Saída sincronizada", style="Section.TLabel").grid(row=4, column=0, sticky="w", pady=(10, 0))
        self.add_sync_path_row(form, 5, self.sync_output_var, self.choose_sync_output, "Pasta de saída sincronizada")

        actions = ttk.Frame(form, style="Surface.TFrame")
        actions.grid(row=6, column=0, columnspan=6, sticky="ew", pady=(10, 0))
        actions.columnconfigure(0, weight=1)
        ttk.Label(
            actions,
            text="Compara o original atualizado com a tradução existente e gera uma nova saída sincronizada.",
            style="Surface.TLabel",
        ).grid(row=0, column=0, sticky="w")
        self.sync_start_button = ttk.Button(
            actions,
            text="Sincronizar tradução",
            style="Primary.TButton",
            command=self.start_sync,
        )
        self.sync_start_button.grid(row=0, column=1, sticky="e")
        ttk.Button(actions, text="Abrir saída sincronizada", command=self.open_sync_output).grid(
            row=0,
            column=2,
            sticky="e",
            padx=(8, 0),
        )

        ttk.Label(sync_frame, text="Resultado", style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(12, 6))

        columns = ("status", "entries", "reused", "history", "source", "output")
        self.sync_tree = ttk.Treeview(sync_frame, columns=columns, show="headings", selectmode="browse")
        self.sync_tree.heading("status", text="Status")
        self.sync_tree.heading("entries", text="Traduzidas")
        self.sync_tree.heading("reused", text="Reaproveitadas")
        self.sync_tree.heading("history", text="Sem histórico")
        self.sync_tree.heading("source", text="Original")
        self.sync_tree.heading("output", text="Saída")
        self.sync_tree.column("status", width=120, stretch=False)
        self.sync_tree.column("entries", width=90, stretch=False)
        self.sync_tree.column("reused", width=110, stretch=False)
        self.sync_tree.column("history", width=110, stretch=False)
        self.sync_tree.column("source", width=300, stretch=True)
        self.sync_tree.column("output", width=300, stretch=True)
        self.sync_tree.grid(row=2, column=0, sticky="nsew")

        sync_scroll = ttk.Scrollbar(sync_frame, command=self.sync_tree.yview)
        self.sync_tree.configure(yscrollcommand=sync_scroll.set)
        sync_scroll.grid(row=2, column=1, sticky="ns")
        notebook.add(sync_frame, text="Sincronizar")

    def build_repair_tab(self, notebook):
        repair_frame = ttk.Frame(notebook, padding=12)
        repair_frame.columnconfigure(0, weight=1)

        form = ttk.Frame(repair_frame, padding=12, style="Surface.TFrame")
        form.grid(row=0, column=0, sticky="ew")
        for col in range(6):
            form.columnconfigure(col, weight=1)

        ttk.Label(form, text="Original usado na tradução", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.add_sync_path_row(form, 1, self.repair_original_var, self.choose_repair_original, "Pasta original")

        ttk.Label(form, text="Tradução existente", style="Section.TLabel").grid(row=2, column=0, sticky="w", pady=(10, 0))
        self.add_sync_path_row(form, 3, self.repair_translated_var, self.choose_repair_translated, "Pasta traduzida existente")

        ttk.Label(form, text="Saída reparada", style="Section.TLabel").grid(row=4, column=0, sticky="w", pady=(10, 0))
        self.add_sync_path_row(form, 5, self.repair_output_var, self.choose_repair_output, "Pasta de saída reparada")

        actions = ttk.Frame(form, style="Surface.TFrame")
        actions.grid(row=6, column=0, columnspan=6, sticky="ew", pady=(10, 0))
        actions.columnconfigure(0, weight=1)
        ttk.Label(
            actions,
            text="Retraduz com IA apenas as linhas onde tokens técnicos foram alterados na tradução antiga.",
            style="Surface.TLabel",
        ).grid(row=0, column=0, sticky="w")
        self.repair_start_button = ttk.Button(
            actions,
            text="Retraduzir problemas",
            style="Primary.TButton",
            command=self.start_repair,
        )
        self.repair_start_button.grid(row=0, column=1, sticky="e")
        ttk.Button(actions, text="Abrir saída reparada", command=self.open_repair_output).grid(
            row=0,
            column=2,
            sticky="e",
            padx=(8, 0),
        )

        ttk.Label(
            repair_frame,
            text="O reparo preserva o restante da tradução, gera uma nova pasta de saída e salva um relatório em Debug.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="nw", pady=(10, 0))
        notebook.add(repair_frame, text="Reparar")

    def build_problem_tab(self, notebook):
        problem_frame = ttk.Frame(notebook, padding=10)
        problem_frame.rowconfigure(1, weight=1)
        problem_frame.columnconfigure(0, weight=1)
        ttk.Label(
            problem_frame,
            text="Acompanhe retries, divisões de lote, linhas ignoradas, não traduzidos e suspeitos sem ler o log completo.",
            style="Muted.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        columns = ("time", "type", "file", "ref", "action", "debug")
        self.problem_tree = ttk.Treeview(problem_frame, columns=columns, show="headings", selectmode="browse")
        self.problem_tree.heading("time", text="Hora")
        self.problem_tree.heading("type", text="Tipo")
        self.problem_tree.heading("file", text="Arquivo")
        self.problem_tree.heading("ref", text="Referência")
        self.problem_tree.heading("action", text="Ação")
        self.problem_tree.heading("debug", text="Debug")
        self.problem_tree.column("time", width=145, stretch=False)
        self.problem_tree.column("type", width=150, stretch=False)
        self.problem_tree.column("file", width=240, stretch=True)
        self.problem_tree.column("ref", width=170, stretch=False)
        self.problem_tree.column("action", width=360, stretch=True)
        self.problem_tree.column("debug", width=240, stretch=True)
        self.problem_tree.grid(row=1, column=0, sticky="nsew")
        self.problem_tree.bind("<<TreeviewSelect>>", self.show_selected_problem)

        problem_scroll = ttk.Scrollbar(problem_frame, command=self.problem_tree.yview)
        self.problem_tree.configure(yscrollcommand=problem_scroll.set)
        problem_scroll.grid(row=1, column=1, sticky="ns")

        self.problem_detail = tk.Text(problem_frame, wrap="word", height=7, borderwidth=0, padx=10, pady=10)
        self.problem_detail.configure(bg=self.colors["surface"], fg=self.colors["text"], insertbackground=self.colors["text"])
        self.problem_detail.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.problem_detail.insert("end", "Nenhum problema registrado nesta sessão.")
        self.problem_detail.configure(state="disabled")
        notebook.add(problem_frame, text="Problemas")

    def build_log_tab(self, notebook):
        log_frame = ttk.Frame(notebook, padding=10)
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, wrap="word", height=14, borderwidth=0, padx=10, pady=10)
        self.log_text.configure(bg=self.colors["surface"], fg=self.colors["text"], insertbackground=self.colors["text"])
        log_scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        log_scroll.grid(row=0, column=1, sticky="ns")
        notebook.add(log_frame, text="Log")

    def build_error_tab(self, notebook):
        error_frame = ttk.Frame(notebook, padding=10)
        error_frame.rowconfigure(1, weight=1)
        error_frame.columnconfigure(0, weight=1)
        ttk.Label(
            error_frame,
            text="Erros também são gravados em .ollama_debug\\erros_gui.log. Respostas inválidas ficam na pasta de debug.",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        columns = ("time", "phase", "message", "debug")
        self.error_tree = ttk.Treeview(error_frame, columns=columns, show="headings", selectmode="browse")
        self.error_tree.heading("time", text="Hora")
        self.error_tree.heading("phase", text="Fase")
        self.error_tree.heading("message", text="Erro")
        self.error_tree.heading("debug", text="Arquivo debug")
        self.error_tree.column("time", width=145, stretch=False)
        self.error_tree.column("phase", width=120, stretch=False)
        self.error_tree.column("message", width=460, stretch=True)
        self.error_tree.column("debug", width=240, stretch=True)
        self.error_tree.grid(row=1, column=0, sticky="nsew")
        self.error_tree.bind("<<TreeviewSelect>>", self.show_selected_error)

        error_scroll = ttk.Scrollbar(error_frame, command=self.error_tree.yview)
        self.error_tree.configure(yscrollcommand=error_scroll.set)
        error_scroll.grid(row=1, column=1, sticky="ns")

        self.error_detail = tk.Text(error_frame, wrap="word", height=7, borderwidth=0, padx=10, pady=10)
        self.error_detail.configure(bg=self.colors["surface"], fg=self.colors["text"], insertbackground=self.colors["text"])
        self.error_detail.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.error_detail.insert("end", "Nenhum erro registrado nesta sessão.")
        self.error_detail.configure(state="disabled")
        notebook.add(error_frame, text="Erros")

    def build_progress_panel(self):
        panel = ttk.Frame(self.root, padding=12, style="Surface.TFrame")
        panel.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 8))
        panel.columnconfigure(1, weight=1)
        panel.columnconfigure(3, weight=0)

        ttk.Label(panel, text="Status", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(panel, textvariable=self.status_var, style="Surface.TLabel").grid(row=0, column=1, sticky="w", padx=(10, 0))
        ttk.Label(panel, textvariable=self.count_status_var, style="Surface.TLabel").grid(row=0, column=3, sticky="e")

        ttk.Label(panel, text="Tradução", style="Section.TLabel").grid(row=1, column=0, sticky="w", pady=(7, 0))
        self.overall_progress = ttk.Progressbar(panel, mode="determinate", maximum=100)
        self.overall_progress.grid(row=1, column=1, sticky="ew", padx=(10, 10), pady=(7, 0))
        ttk.Label(panel, textvariable=self.translation_progress_var, style="Surface.TLabel").grid(row=1, column=3, sticky="e", pady=(7, 0))

        ttk.Label(panel, text="Arquivo atual", style="Section.TLabel").grid(row=2, column=0, sticky="w", pady=(9, 0))
        ttk.Label(panel, textvariable=self.file_status_var, style="Surface.TLabel").grid(row=2, column=1, sticky="w", padx=(10, 0), pady=(9, 0))
        ttk.Label(panel, textvariable=self.chunk_status_var, style="Surface.TLabel").grid(row=2, column=3, sticky="e", pady=(9, 0))
        self.file_progress = ttk.Progressbar(panel, mode="determinate", maximum=100)
        self.file_progress.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(5, 0))

        ttk.Label(panel, text="Tentativa", style="Section.TLabel").grid(row=4, column=0, sticky="w", pady=(9, 0))
        ttk.Label(panel, textvariable=self.attempt_status_var, style="Surface.TLabel").grid(row=4, column=1, sticky="w", padx=(10, 0), pady=(9, 0))
        ttk.Label(panel, textvariable=self.problem_summary_var, style="Surface.TLabel").grid(row=4, column=3, sticky="e", pady=(9, 0))

        ttk.Label(panel, text="Última ação", style="Section.TLabel").grid(row=5, column=0, sticky="w", pady=(6, 0))
        ttk.Label(panel, textvariable=self.last_action_var, style="Surface.TLabel").grid(
            row=5,
            column=1,
            columnspan=3,
            sticky="w",
            padx=(10, 0),
            pady=(6, 0),
        )

    def add_path_row(self, parent, row, variable, command, label):
        entry = ttk.Entry(parent, textvariable=variable)
        entry.grid(row=row, column=0, columnspan=5, sticky="ew", pady=(4, 0))
        ttk.Button(parent, text="Selecionar", command=command).grid(
            row=row,
            column=5,
            sticky="e",
            padx=(8, 0),
            pady=(4, 0),
        )

    def add_input_row(self, parent, row):
        entry = ttk.Entry(parent, textvariable=self.input_var)
        entry.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        ttk.Button(parent, text="Pasta", command=self.choose_input_folder).grid(
            row=row,
            column=4,
            sticky="e",
            padx=(8, 0),
            pady=(4, 0),
        )
        ttk.Button(parent, text="Arquivo", command=self.choose_input_file).grid(
            row=row,
            column=5,
            sticky="e",
            padx=(8, 0),
            pady=(4, 0),
        )

    def add_sync_path_row(self, parent, row, variable, command, label):
        entry = ttk.Entry(parent, textvariable=variable)
        entry.grid(row=row, column=0, columnspan=5, sticky="ew", pady=(4, 0))
        ttk.Button(parent, text="Selecionar", command=command).grid(
            row=row,
            column=5,
            sticky="e",
            padx=(8, 0),
            pady=(4, 0),
        )

    def choose_input_folder(self):
        path = filedialog.askdirectory(title="Selecionar pasta de entrada")
        if path:
            self.input_var.set(path)

    def choose_input_file(self):
        path = filedialog.askopenfilename(title="Selecionar arquivo .yml", filetypes=[("YML", "*.yml"), ("Todos", "*.*")])
        if path:
            self.input_var.set(path)

    def choose_output(self):
        path = filedialog.askdirectory(title="Selecionar pasta de saída")
        if path:
            self.output_var.set(path)

    def choose_debug(self):
        path = filedialog.askdirectory(title="Selecionar pasta de debug")
        if path:
            self.debug_var.set(path)

    def choose_sync_original(self):
        path = filedialog.askdirectory(title="Selecionar pasta original atualizada")
        if path:
            self.sync_original_var.set(path)

    def choose_sync_translated(self):
        path = filedialog.askdirectory(title="Selecionar pasta traduzida existente")
        if path:
            self.sync_translated_var.set(path)

    def choose_sync_output(self):
        path = filedialog.askdirectory(title="Selecionar pasta de saída sincronizada")
        if path:
            self.sync_output_var.set(path)

    def choose_repair_original(self):
        path = filedialog.askdirectory(title="Selecionar pasta original usada na tradução")
        if path:
            self.repair_original_var.set(path)

    def choose_repair_translated(self):
        path = filedialog.askdirectory(title="Selecionar pasta traduzida existente")
        if path:
            self.repair_translated_var.set(path)

    def choose_repair_output(self):
        path = filedialog.askdirectory(title="Selecionar pasta de saída reparada")
        if path:
            self.repair_output_var.set(path)

    def choose_glossary(self):
        path = filedialog.askopenfilename(
            title="Selecionar glossário",
            filetypes=[("Texto", "*.txt"), ("Markdown", "*.md"), ("Todos", "*.*")],
        )
        if path:
            self.glossary_var.set(path)

    def open_output(self):
        self.open_folder(self.output_var.get())

    def open_debug(self):
        self.open_folder(self.debug_var.get())

    def open_sync_output(self):
        self.open_folder(self.sync_output_var.get())

    def open_repair_output(self):
        self.open_folder(self.repair_output_var.get())

    def open_folder(self, path):
        target = Path(path).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(str(target))

    def start_translation(self):
        if self.running:
            return

        try:
            config = self.read_config()
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        self.clear_session()
        self.running = True
        self.set_controls_enabled(False)
        self.status_var.set("Preparando tradução")
        self.worker = threading.Thread(target=self.translation_worker, args=(config,), daemon=True)
        self.worker.start()

    def start_sync(self):
        if self.running:
            return

        try:
            config = self.read_sync_config()
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        self.clear_session()
        self.running = True
        self.set_controls_enabled(False)
        self.status_var.set("Preparando sincronização")
        self.worker = threading.Thread(target=self.sync_worker, args=(config,), daemon=True)
        self.worker.start()

    def start_repair(self):
        if self.running:
            return

        try:
            config = self.read_repair_config()
        except ValueError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        self.clear_session()
        self.running = True
        self.set_controls_enabled(False)
        self.status_var.set("Preparando reparo")
        self.worker = threading.Thread(target=self.repair_worker, args=(config,), daemon=True)
        self.worker.start()

    def read_config(self):
        input_path = Path(self.input_var.get()).expanduser().resolve()
        output_root = Path(self.output_var.get()).expanduser().resolve()
        debug_dir = Path(self.debug_var.get()).expanduser().resolve()

        if not input_path.exists():
            raise ValueError(f"Entrada não encontrada:\n{input_path}")

        try:
            max_chars = int(self.max_chars_var.get())
            num_ctx = int(self.num_ctx_var.get())
            retries = int(self.retries_var.get())
            temperature = float(self.temperature_var.get().replace(",", "."))
        except ValueError as exc:
            raise ValueError("Max chars, temperatura, num ctx e tentativas precisam ser números válidos.") from exc

        if max_chars <= 0 or num_ctx <= 0 or retries <= 0:
            raise ValueError("Max chars, num ctx e tentativas precisam ser maiores que zero.")

        model = self.model_var.get().strip()
        target_language = self.target_var.get().strip()
        if not model:
            raise ValueError("Informe o modelo do Ollama.")
        if not target_language:
            raise ValueError("Informe o slot técnico de saída.")

        try:
            glossary_text = read_optional_text_file(self.glossary_var.get().strip())
        except OSError as exc:
            raise ValueError(str(exc)) from exc

        return {
            "input_path": input_path,
            "output_root": output_root,
            "debug_dir": debug_dir,
            "glossary_path": self.glossary_var.get().strip(),
            "glossary_text": glossary_text,
            "model": model,
            "target_language": target_language,
            "max_chars": max_chars,
            "temperature": temperature,
            "num_ctx": num_ctx,
            "retries": retries,
            "strict_placeholders": self.strict_var.get(),
        }

    def read_sync_config(self):
        original_root = Path(self.sync_original_var.get()).expanduser().resolve()
        translated_root = Path(self.sync_translated_var.get()).expanduser().resolve()
        output_root = Path(self.sync_output_var.get()).expanduser().resolve()
        debug_dir = Path(self.debug_var.get()).expanduser().resolve()

        if not original_root.exists():
            raise ValueError(f"Pasta original não encontrada:\n{original_root}")
        if not translated_root.exists():
            raise ValueError(f"Pasta traduzida existente não encontrada:\n{translated_root}")

        try:
            max_chars = int(self.max_chars_var.get())
            num_ctx = int(self.num_ctx_var.get())
            retries = int(self.retries_var.get())
            temperature = float(self.temperature_var.get().replace(",", "."))
        except ValueError as exc:
            raise ValueError("Max chars, temperatura, num ctx e tentativas precisam ser números válidos.") from exc

        if max_chars <= 0 or num_ctx <= 0 or retries <= 0:
            raise ValueError("Max chars, num ctx e tentativas precisam ser maiores que zero.")

        model = self.model_var.get().strip()
        target_language = self.target_var.get().strip()
        if not model:
            raise ValueError("Informe o modelo do Ollama.")
        if not target_language:
            raise ValueError("Informe o slot técnico de saída.")

        try:
            glossary_text = read_optional_text_file(self.glossary_var.get().strip())
        except OSError as exc:
            raise ValueError(str(exc)) from exc

        return {
            "original_root": original_root,
            "translated_root": translated_root,
            "output_root": output_root,
            "debug_dir": debug_dir,
            "glossary_path": self.glossary_var.get().strip(),
            "glossary_text": glossary_text,
            "model": model,
            "target_language": target_language,
            "max_chars": max_chars,
            "temperature": temperature,
            "num_ctx": num_ctx,
            "retries": retries,
            "strict_placeholders": self.strict_var.get(),
        }

    def read_repair_config(self):
        original_root = Path(self.repair_original_var.get()).expanduser().resolve()
        translated_root = Path(self.repair_translated_var.get()).expanduser().resolve()
        output_root = Path(self.repair_output_var.get()).expanduser().resolve()
        debug_dir = Path(self.debug_var.get()).expanduser().resolve()

        if not original_root.exists():
            raise ValueError(f"Pasta original não encontrada:\n{original_root}")
        if not translated_root.exists():
            raise ValueError(f"Pasta traduzida existente não encontrada:\n{translated_root}")

        try:
            max_chars = int(self.max_chars_var.get())
            num_ctx = int(self.num_ctx_var.get())
            retries = int(self.retries_var.get())
            temperature = float(self.temperature_var.get().replace(",", "."))
        except ValueError as exc:
            raise ValueError("Max chars, temperatura, num ctx e tentativas precisam ser números válidos.") from exc

        if max_chars <= 0 or num_ctx <= 0 or retries <= 0:
            raise ValueError("Max chars, num ctx e tentativas precisam ser maiores que zero.")

        model = self.model_var.get().strip()
        target_language = self.target_var.get().strip()
        if not model:
            raise ValueError("Informe o modelo do Ollama.")
        if not target_language:
            raise ValueError("Informe o slot técnico de saída.")
        if output_root == translated_root:
            raise ValueError("A saída reparada precisa ser diferente da tradução existente.")

        try:
            glossary_text = read_optional_text_file(self.glossary_var.get().strip())
        except OSError as exc:
            raise ValueError(str(exc)) from exc

        return {
            "original_root": original_root,
            "translated_root": translated_root,
            "output_root": output_root,
            "debug_dir": debug_dir,
            "glossary_path": self.glossary_var.get().strip(),
            "glossary_text": glossary_text,
            "model": model,
            "target_language": target_language,
            "max_chars": max_chars,
            "temperature": temperature,
            "num_ctx": num_ctx,
            "retries": retries,
        }

    def clear_session(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        for item in self.error_tree.get_children():
            self.error_tree.delete(item)
        self.error_events.clear()
        if hasattr(self, "problem_tree"):
            for item in self.problem_tree.get_children():
                self.problem_tree.delete(item)
        self.problem_events.clear()
        self.pending_issue_counts.clear()
        if hasattr(self, "problem_detail"):
            self.problem_detail.configure(state="normal")
            self.problem_detail.delete("1.0", "end")
            self.problem_detail.insert("end", "Nenhum problema registrado nesta sessão.")
            self.problem_detail.configure(state="disabled")
        self.error_detail.configure(state="normal")
        self.error_detail.delete("1.0", "end")
        self.error_detail.insert("end", "Nenhum erro registrado nesta sessão.")
        self.error_detail.configure(state="disabled")
        self.overall_progress["value"] = 0
        self.file_progress["value"] = 0
        self.completed_files = 0
        self.total_files = 0
        self.completed_translation_entries = 0
        self.total_translation_entries = 0
        self.current_file_progress_start = 0
        self.retry_count = 0
        self.batch_split_count = 0
        self.skipped_line_count = 0
        self.untranslated_count = 0
        self.suspect_count = 0
        self.count_status_var.set("0 de 0 arquivos")
        self.chunk_status_var.set("0 de 0 lotes")
        self.translation_progress_var.set("0% - 0 de 0 linhas")
        self.attempt_status_var.set("Tentativa: -")
        self.last_action_var.set("Última ação: aguardando")
        self.update_problem_summary()
        self.file_status_var.set("Nenhum arquivo em andamento")
        if hasattr(self, "sync_tree"):
            for item in self.sync_tree.get_children():
                self.sync_tree.delete(item)

    def set_controls_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        self.start_button.configure(state=state)
        if hasattr(self, "sync_start_button"):
            self.sync_start_button.configure(state=state)
        if hasattr(self, "repair_start_button"):
            self.repair_start_button.configure(state=state)

    def count_translatable_entries(self, files):
        total = 0
        for file in files:
            text, _bom = read_text_preserve_bom(file)
            total += len(extract_entries(text.splitlines(True)))
        return total

    def translation_worker(self, config):
        try:
            self.current_debug_dir = config["debug_dir"]
            self.error_log_path = self.current_debug_dir / "erros_gui.log"
            self.current_debug_dir.mkdir(parents=True, exist_ok=True)
            self.append_error_log("=== Tradução iniciada em " + self.timestamp() + " ===")

            input_path = config["input_path"]
            if input_path.is_file():
                files = [input_path]
                input_root = input_path.parent
            else:
                files = sorted(input_path.rglob("*.yml"))
                input_root = input_path

            if not files:
                raise RuntimeError("Nenhum arquivo .yml encontrado.")

            total_translation_entries = self.count_translatable_entries(files)
            self.event_queue.put(
                (
                    "init",
                    {
                        "total_files": len(files),
                        "input_path": str(input_path),
                        "translation_entries_total": total_translation_entries,
                    },
                )
            )
            self.queue_log("=== Tradução iniciada ===")
            self.queue_log(f"Modelo: {config['model']}")
            self.queue_log("Texto traduzido: português brasileiro")
            self.queue_log(f"Slot técnico de saída: {config['target_language']}")
            self.queue_log(f"Entrada: {input_path}")
            self.queue_log(f"Saída: {config['output_root']}")
            self.queue_log(f"Debug: {config['debug_dir']}")
            self.queue_log(f"Arquivos encontrados: {len(files)}")
            self.queue_log(f"Entradas traduzíveis: {total_translation_entries}")
            if config["glossary_text"]:
                self.queue_log(f"Glossário: {config['glossary_path']}")
            self.queue_log(
                "Validação rígida de placeholders: "
                + ("ativada" if config["strict_placeholders"] else "desativada")
            )

            failed_files = []
            for index, file in enumerate(files, start=1):
                self.event_queue.put(("file_index", {"index": index, "total_files": len(files), "file": str(file)}))

                def progress_callback(event, file_index=index):
                    event["file_index"] = file_index
                    event["total_files"] = len(files)
                    self.event_queue.put(("progress", event))

                def log_callback(message):
                    self.queue_log(message)

                def error_callback(event, file_path=file):
                    event["input_file"] = str(file_path)
                    self.queue_error(event)

                try:
                    translate_file_with_recovery(
                        input_file=file,
                        input_root=input_root,
                        output_root=config["output_root"],
                        model=config["model"],
                        target_language=config["target_language"],
                        max_chars=config["max_chars"],
                        temperature=config["temperature"],
                        num_ctx=config["num_ctx"],
                        retries=config["retries"],
                        debug_dir=config["debug_dir"],
                        strict_placeholders=config["strict_placeholders"],
                        glossary_text=config["glossary_text"],
                        progress_callback=progress_callback,
                        log_callback=log_callback,
                        error_callback=error_callback,
                        file_number=index,
                        total_files=len(files),
                    )
                except Exception as exc:
                    if not is_transient_ollama_failure(exc):
                        raise

                    failed_files.append({"file": str(file), "message": str(exc)})
                    self.queue_log(
                        "\nArquivo ignorado após tentativas de recuperação: "
                        f"{file}\nMotivo: {exc}\nAção: a tradução continuará nos próximos arquivos."
                    )
                    self.queue_error(
                        {
                            "phase": "file_skipped_after_recovery",
                            "message": str(exc),
                            "input_file": str(file),
                            "debug_path": "",
                        }
                    )
                    self.event_queue.put(
                        (
                            "progress",
                            {
                                "phase": "file_failed",
                                "file_index": index,
                                "total_files": len(files),
                                "input_file": str(file),
                            },
                        )
                    )
                self.event_queue.put(("file_done", {"index": index, "total_files": len(files), "file": str(file)}))

            self.event_queue.put(("done", {"ok": True, "failed_files": failed_files}))
        except Exception as exc:
            detail = traceback.format_exc()
            self.queue_error({"phase": "processo", "message": str(exc), "traceback": detail, "debug_path": ""})
            self.event_queue.put(("done", {"ok": False, "message": str(exc)}))

    def sync_worker(self, config):
        try:
            self.current_debug_dir = config["debug_dir"]
            self.error_log_path = self.current_debug_dir / "erros_gui.log"
            self.current_debug_dir.mkdir(parents=True, exist_ok=True)
            self.append_error_log("=== Sincronização iniciada em " + self.timestamp() + " ===")

            self.queue_log("=== Sincronização iniciada ===")
            self.queue_log(f"Modelo: {config['model']}")
            self.queue_log("Texto traduzido: português brasileiro")
            self.queue_log(f"Slot técnico de saída: {config['target_language']}")
            self.queue_log(f"Original atualizado: {config['original_root']}")
            self.queue_log(f"Tradução existente: {config['translated_root']}")
            self.queue_log(f"Saída sincronizada: {config['output_root']}")
            self.queue_log(f"Debug: {config['debug_dir']}")
            if config["glossary_text"]:
                self.queue_log(f"Glossário: {config['glossary_path']}")
            self.queue_log(
                "Validação rígida de placeholders: "
                + ("ativada" if config["strict_placeholders"] else "desativada")
            )

            def progress_callback(event):
                self.event_queue.put(("progress", event))

            def log_callback(message):
                self.queue_log(message)

            def error_callback(event):
                self.queue_error(event)

            def result_callback(event):
                self.event_queue.put(("sync_result", event))

            summary = sync_translation_tree(
                original_root=config["original_root"],
                translated_root=config["translated_root"],
                output_root=config["output_root"],
                model=config["model"],
                target_language=config["target_language"],
                max_chars=config["max_chars"],
                temperature=config["temperature"],
                num_ctx=config["num_ctx"],
                retries=config["retries"],
                debug_dir=config["debug_dir"],
                strict_placeholders=config["strict_placeholders"],
                glossary_text=config["glossary_text"],
                progress_callback=progress_callback,
                log_callback=log_callback,
                error_callback=error_callback,
                result_callback=result_callback,
            )
            self.event_queue.put(("done", {"ok": True, "summary": summary}))
        except Exception as exc:
            detail = traceback.format_exc()
            self.queue_error({"phase": "sincronizacao", "message": str(exc), "traceback": detail, "debug_path": ""})
            self.event_queue.put(("done", {"ok": False, "message": str(exc)}))

    def repair_worker(self, config):
        try:
            self.current_debug_dir = config["debug_dir"]
            self.error_log_path = self.current_debug_dir / "erros_gui.log"
            self.current_debug_dir.mkdir(parents=True, exist_ok=True)
            self.append_error_log("=== Reparo iniciado em " + self.timestamp() + " ===")

            self.queue_log("=== Reparo de referências iniciado ===")
            self.queue_log(f"Modelo: {config['model']}")
            self.queue_log("Texto retraduzido: português brasileiro")
            self.queue_log(f"Slot técnico de saída: {config['target_language']}")
            self.queue_log(f"Original usado na tradução: {config['original_root']}")
            self.queue_log(f"Tradução existente: {config['translated_root']}")
            self.queue_log(f"Saída reparada: {config['output_root']}")
            self.queue_log(f"Debug: {config['debug_dir']}")
            if config["glossary_text"]:
                self.queue_log(f"Glossário: {config['glossary_path']}")

            def log_callback(message):
                self.queue_log(message)

            def error_callback(event):
                self.queue_error(event)

            summary = repair_translation_tree(
                original_root=config["original_root"],
                translated_root=config["translated_root"],
                output_root=config["output_root"],
                model=config["model"],
                target_language=config["target_language"],
                max_chars=config["max_chars"],
                temperature=config["temperature"],
                num_ctx=config["num_ctx"],
                retries=config["retries"],
                debug_dir=config["debug_dir"],
                glossary_text=config["glossary_text"],
                log_callback=log_callback,
                error_callback=error_callback,
            )
            self.event_queue.put(("done", {"ok": True, "repair_summary": summary}))
        except Exception as exc:
            detail = traceback.format_exc()
            self.queue_error({"phase": "reparo", "message": str(exc), "traceback": detail, "debug_path": ""})
            self.event_queue.put(("done", {"ok": False, "message": str(exc)}))

    def queue_log(self, message):
        self.event_queue.put(("log", {"message": message}))

    def queue_error(self, event):
        event = dict(event)
        event.setdefault("time", self.timestamp())
        event.setdefault("phase", "")
        event.setdefault("message", "")
        event.setdefault("debug_path", "")
        self.append_error_log(self.format_error_for_file(event))
        self.event_queue.put(("error", event))

    def append_error_log(self, text):
        try:
            self.error_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.error_log_path.open("a", encoding="utf-8") as f:
                f.write(text.rstrip() + "\n")
        except OSError:
            pass

    def drain_events(self):
        while True:
            try:
                kind, payload = self.event_queue.get_nowait()
            except queue.Empty:
                break
            self.handle_event(kind, payload)
        self.root.after(100, self.drain_events)

    def handle_event(self, kind, payload):
        if kind == "init":
            self.total_files = payload["total_files"]
            self.completed_files = 0
            self.set_translation_total(int(payload.get("translation_entries_total") or 0))
            self.count_status_var.set(f"0 de {self.total_files} arquivos")
            self.status_var.set("Tradução em andamento")
            self.set_last_action("Execução iniciada. Preparando arquivos.")
        elif kind == "file_index":
            file_name = Path(payload["file"]).name
            self.file_status_var.set(file_name)
            self.file_progress["value"] = 0
            self.chunk_status_var.set("0 de 0 lotes")
            self.attempt_status_var.set("Tentativa: -")
            self.current_file_progress_start = self.completed_translation_entries
            self.set_last_action(f"Iniciando arquivo {payload.get('index')}/{payload.get('total_files')}: {file_name}.")
        elif kind == "progress":
            self.apply_progress(payload)
        elif kind == "file_done":
            self.completed_files = payload["index"]
            self.update_overall_progress()
        elif kind == "log":
            self.append_log(payload["message"])
        elif kind == "error":
            self.add_error(payload)
        elif kind == "sync_result":
            self.add_sync_result(payload)
        elif kind == "done":
            self.running = False
            self.set_controls_enabled(True)
            if payload.get("ok"):
                failed_files = payload.get("failed_files") or []
                summary = payload.get("summary") or {}
                failed_count = len(failed_files) or int(summary.get("failed_files") or 0)
                if failed_count:
                    self.status_var.set("Concluído com falhas")
                else:
                    self.status_var.set("Concluído")
                    self.completed_translation_entries = self.total_translation_entries
                    self.update_translation_progress()
                self.completed_files = self.total_files
                self.update_overall_progress()
                self.file_progress["value"] = 100
                self.attempt_status_var.set("Tentativa: -")
                if failed_count:
                    self.set_last_action(f"Execução concluída com {failed_count} arquivo(s) não traduzido(s).")
                    if failed_files:
                        self.append_log("\nArquivos não traduzidos:")
                        for failed in failed_files:
                            self.append_log(f"- {failed.get('file')}: {failed.get('message')}")
                else:
                    self.set_last_action("Execução concluída.")
                if payload.get("summary"):
                    self.append_log(
                        "\nResumo da sincronização: "
                        f"novos={summary.get('new_files', 0)} | "
                        f"atualizados={summary.get('updated_files', 0)} | "
                        f"reaproveitados={summary.get('unchanged_files', 0)} | "
                        f"obsoletos reportados={summary.get('obsolete_files', 0)} | "
                        f"falhas={summary.get('failed_files', 0)}"
                    )
                if payload.get("repair_summary"):
                    repair_summary = payload.get("repair_summary") or {}
                    self.append_log(
                        "\nResumo do reparo: "
                        f"arquivos verificados={repair_summary.get('files_checked', 0)} | "
                        f"arquivos corrigidos={repair_summary.get('files_repaired', 0)} | "
                        f"detectadas={repair_summary.get('lines_detected', 0)} | "
                        f"retraduzidas={repair_summary.get('lines_retranslated', 0)} | "
                        f"fallback={repair_summary.get('fallback_repairs', 0)} | "
                        f"revisar={repair_summary.get('lines_needing_review', 0)} | "
                        f"relatório={repair_summary.get('report_path', '')}"
                    )
                self.append_log("\n=== Concluído com falhas ===" if failed_count else "\n=== Concluído ===")
            else:
                self.status_var.set("Interrompido por erro")
                self.set_last_action("Execução interrompida por erro.")
                self.append_log("\n=== Interrompido por erro ===")
                self.append_log("Motivo: " + payload.get("message", "Falha desconhecida"))

    def set_translation_total(self, total):
        self.total_translation_entries = max(int(total), 0)
        self.completed_translation_entries = 0
        self.update_translation_progress()

    def add_completed_translation_entries(self, count):
        if count <= 0:
            return
        self.completed_translation_entries += int(count)
        if self.total_translation_entries:
            self.completed_translation_entries = min(
                self.completed_translation_entries,
                self.total_translation_entries,
            )
        self.update_translation_progress()

    def update_translation_progress(self):
        total = self.total_translation_entries
        completed = self.completed_translation_entries
        if total <= 0:
            self.overall_progress["value"] = 0
            self.translation_progress_var.set("0% - 0 de 0 linhas")
            return

        percentage = min((completed / total) * 100, 100)
        self.overall_progress["value"] = percentage
        self.translation_progress_var.set(f"{percentage:.1f}% - {completed} de {total} linhas")

    def compact_ui_text(self, text, limit=140):
        text = " ".join(str(text).split())
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."

    def set_last_action(self, text):
        self.last_action_var.set("Última ação: " + self.compact_ui_text(text, 150))

    def issue_key_for_event(self, event):
        return event.get("input_file") or event.get("output_file") or "__global__"

    def set_pending_issues(self, event):
        key = self.issue_key_for_event(event)
        self.pending_issue_counts[key] = {
            "untranslated": max(int(event.get("untranslated_count") or 0), 0),
            "suspects": max(int(event.get("suspects_count") or 0), 0),
        }
        self.update_problem_summary()

    def update_problem_summary(self):
        self.untranslated_count = sum(
            item.get("untranslated", 0) for item in self.pending_issue_counts.values()
        )
        self.suspect_count = sum(
            item.get("suspects", 0) for item in self.pending_issue_counts.values()
        )
        self.problem_summary_var.set(
            f"Retries: {self.retry_count} | "
            f"Divisões: {self.batch_split_count} | "
            f"Ignoradas: {self.skipped_line_count} | "
            f"Pendentes: {self.untranslated_count} não trad. | "
            f"{self.suspect_count} suspeitos"
        )

    def count_line_numbers(self, line_numbers):
        if not line_numbers:
            return 0
        return len([part for part in str(line_numbers).split(",") if part.strip()])

    def problem_type_for_event(self, event):
        phase = event.get("phase", "")
        if phase == "ollama_attempt":
            attempt = int(event.get("attempt") or 0)
            return "Retry" if attempt > 1 else "Tentativa falhou"
        if phase == "batch_split":
            return "Lote dividido"
        if phase == "item_skipped_after_retries":
            return "Linha ignorada"
        if phase in {"file_retry", "ollama_retry_wait", "ollama_reconnect_attempt"}:
            return "Recuperação"
        if phase in {"file_skipped_after_recovery", "sync_file_skipped_after_recovery"}:
            return "Arquivo ignorado"
        if phase in {"selective_retry", "sync_selective_retry"}:
            return "Revisão automática"
        if phase == "suspects_found":
            return "Não traduzidos/suspeitos"
        if phase == "suspects_remaining":
            return "Pendências de tradução"
        if phase == "suspects_resolved":
            return "Não traduzidos resolvidos"
        return self.human_error_phase(phase)

    def problem_reference_for_event(self, event):
        phase = event.get("phase", "")
        if event.get("line_numbers"):
            return "Linha(s) " + str(event.get("line_numbers"))
        if event.get("context_label"):
            return event.get("context_label")
        if event.get("attempt"):
            return f"Tentativa {event.get('attempt')}/{event.get('retries')}"
        if phase in {"file_skipped_after_recovery", "sync_file_skipped_after_recovery"}:
            return "Falha após recuperação"
        if phase in {"suspects_found", "suspects_remaining", "suspects_resolved"}:
            untranslated = int(event.get("untranslated_count") or 0)
            suspects = int(event.get("suspects_count") or 0)
            return f"{untranslated} não traduzidos | {suspects} suspeitos"
        return ""

    def problem_action_for_event(self, event):
        phase = event.get("phase", "")
        if phase == "ollama_attempt":
            attempt = int(event.get("attempt") or 0)
            retries = int(event.get("retries") or 0)
            transient = is_transient_ollama_failure(event.get("message", ""))
            if attempt < retries:
                if transient:
                    return "Será feita nova tentativa após aguardar o Ollama."
                return "Será feita nova tentativa com feedback do erro."
            if transient:
                return "Se esgotar, o arquivo será reiniciado pela recuperação."
            return "O lote será dividido ou o item será isolado."
        if phase == "batch_split":
            return "Dividindo o lote para encontrar o item problemático."
        if phase == "item_skipped_after_retries":
            return "Texto original mantido; tradução continuou."
        if phase == "file_retry":
            return "O arquivo será reiniciado após erro transitório."
        if phase == "ollama_retry_wait":
            return "Aguardando antes de reenviar o lote ao Ollama."
        if phase == "ollama_reconnect_attempt":
            return "Reenviando o mesmo lote após erro de conexão/Ollama."
        if phase in {"file_skipped_after_recovery", "sync_file_skipped_after_recovery"}:
            return "Arquivo não foi salvo; execução continuou nos próximos arquivos."
        if phase in {"selective_retry", "sync_selective_retry"}:
            return "Traduções válidas mantidas; revisar relatório de pendências."
        if phase == "suspects_found":
            retryable = int(event.get("retryable_count") or 0)
            if retryable:
                return "Reenviando textos claramente não traduzidos; suspeitos ficam para relatório."
            return "Suspeitos registrados para relatório; sem retry automático."
        if phase == "suspects_remaining":
            return "Revisar relatório de não traduzidos/suspeitos após a execução."
        if phase == "suspects_resolved":
            return "Nenhuma ação necessária."
        return "Ver detalhes."

    def apply_progress(self, event):
        phase = event.get("phase")
        input_file = event.get("input_file", "")
        if input_file:
            self.file_status_var.set(Path(input_file).name)

        if phase == "sync_started":
            self.total_files = int(event.get("files_total") or 0)
            self.completed_files = 0
            self.set_translation_total(int(event.get("translation_entries_total") or 0))
            self.status_var.set("Sincronização em andamento")
            self.count_status_var.set(f"0 de {self.total_files} arquivos")
            self.file_progress["value"] = 0
            self.set_last_action("Sincronização iniciada. Comparando original e tradução existente.")
            return

        chunks_total = int(event.get("chunks_total") or 0)
        chunk_number = int(event.get("chunk_number") or 0)

        if phase == "file_started":
            if self.status_var.get() == "Recuperando arquivo":
                self.status_var.set("Em andamento")
            self.current_file_progress_start = self.completed_translation_entries
            self.file_progress["value"] = 0
            self.chunk_status_var.set("0 de 0 lotes")
            self.attempt_status_var.set("Tentativa: -")
            if input_file:
                self.set_last_action(f"Iniciando arquivo: {Path(input_file).name}.")
        elif phase == "chunks_created":
            self.chunk_status_var.set(f"0 de {chunks_total} lotes")
            self.file_progress["value"] = 0
            self.set_last_action(f"Arquivo analisado. {chunks_total} lotes planejados.")
        elif phase == "chunk_started":
            self.chunk_status_var.set(f"{max(chunk_number - 1, 0)} de {chunks_total} lotes")
            if chunks_total:
                self.file_progress["value"] = max(((chunk_number - 1) / chunks_total) * 100, 0)
            self.attempt_status_var.set("Tentativa: aguardando resposta do modelo")
            self.set_last_action(f"Enviando lote {chunk_number}/{chunks_total} ao modelo.")
        elif phase == "attempt_started":
            attempt = int(event.get("attempt") or 0)
            retries = int(event.get("retries") or 0)
            context = event.get("context_label") or "lote"
            self.attempt_status_var.set(f"Tentativa: {attempt}/{retries}")
            if event.get("is_retry"):
                self.retry_count += 1
                self.update_problem_summary()
            self.set_last_action(f"{context}: tentativa {attempt}/{retries} em andamento.")
        elif phase == "ollama_retry_wait":
            wait_seconds = int(event.get("wait_seconds") or 0)
            context = event.get("context_label") or "lote"
            self.set_last_action(f"{context}: aguardando {wait_seconds}s antes de reenviar ao Ollama.")
        elif phase == "ollama_reconnect_attempt":
            context = event.get("context_label") or "lote"
            attempt = int(event.get("attempt") or 0)
            retries = int(event.get("retries") or 0)
            self.set_last_action(f"{context}: reenviando após erro de conexão/Ollama ({attempt}/{retries}).")
        elif phase == "file_retry_wait":
            wait_seconds = int(event.get("wait_seconds") or 0)
            attempt = int(event.get("attempt") or 0)
            retries = int(event.get("retries") or 0)
            self.status_var.set("Recuperando arquivo")
            self.attempt_status_var.set(f"Recuperação: {attempt + 1}/{retries}")
            self.file_progress["value"] = 0
            self.completed_translation_entries = self.current_file_progress_start
            self.update_translation_progress()
            self.set_last_action(f"Erro transitório. Reiniciando o arquivo em {wait_seconds}s.")
        elif phase == "file_failed":
            self.attempt_status_var.set("Tentativa: -")
            self.file_progress["value"] = 100
            self.completed_translation_entries = self.current_file_progress_start
            self.update_translation_progress()
            if event.get("file_index"):
                self.completed_files = int(event.get("file_index") or self.completed_files)
            self.set_last_action("Arquivo ignorado após falha transitória repetida. Continuando.")
        elif phase == "suspects_found":
            untranslated = int(event.get("untranslated_count") or 0)
            suspects = int(event.get("suspects_count") or 0)
            retryable = int(event.get("retryable_count") or 0)
            self.set_pending_issues(event)
            if retryable:
                self.set_last_action(
                    f"{untranslated} textos não traduzidos e {suspects} suspeitos encontrados. "
                    "Revisão automática dos não traduzidos iniciada."
                )
            else:
                self.set_last_action(
                    f"{suspects} suspeitos encontrados. Eles serão reportados sem retry automático."
                )
            self.add_problem_event(event)
        elif phase == "suspects_remaining":
            untranslated = int(event.get("untranslated_count") or 0)
            suspects = int(event.get("suspects_count") or 0)
            self.set_pending_issues(event)
            self.set_last_action(
                f"{untranslated} não traduzidos e {suspects} suspeitos permaneceram após revisão automática."
            )
            self.add_problem_event(event)
        elif phase == "suspects_resolved":
            self.set_pending_issues(event)
            self.set_last_action("Revisão automática resolveu os textos claramente não traduzidos.")
            self.add_problem_event(event)
        elif phase == "chunk_completed":
            self.chunk_status_var.set(f"{chunk_number} de {chunks_total} lotes")
            if chunks_total:
                self.file_progress["value"] = (chunk_number / chunks_total) * 100
            self.add_completed_translation_entries(
                int(event.get("translated_entries_in_chunk") or event.get("items_in_chunk") or 0)
            )
            self.set_last_action(f"Lote {chunk_number}/{chunks_total} concluído.")
        elif phase == "file_saved":
            self.file_progress["value"] = 100
            if event.get("file_index"):
                self.completed_files = int(event.get("file_index") or self.completed_files)
            self.attempt_status_var.set("Tentativa: -")
            self.set_last_action(event.get("completion_message") or "Arquivo salvo.")

        self.update_overall_progress(current_file_index=int(event.get("file_index") or 0))

    def update_overall_progress(self, current_file_index=None):
        if not self.total_files:
            self.count_status_var.set("0 de 0 arquivos")
            return
        done = self.completed_files
        if current_file_index:
            done = max(done, current_file_index - 1)
        self.count_status_var.set(f"{done} de {self.total_files} arquivos")

    def append_log(self, message):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message.rstrip() + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def add_error(self, event):
        if len(self.error_tree.get_children()) == 0:
            self.error_detail.configure(state="normal")
            self.error_detail.delete("1.0", "end")
            self.error_detail.configure(state="disabled")

        values = (
            event.get("time", self.timestamp()),
            self.human_error_phase(event.get("phase", "")),
            event.get("message", ""),
            event.get("debug_path", ""),
        )
        item_id = self.error_tree.insert("", "end", values=values)
        self.error_events[item_id] = dict(event)
        self.error_tree.selection_set(item_id)
        self.error_tree.focus(item_id)
        self.show_error_detail(event)
        self.update_problem_counters_from_error(event)
        self.add_problem_event(event)
        self.set_last_action(self.problem_action_for_event(event))

    def update_problem_counters_from_error(self, event):
        phase = event.get("phase", "")
        if phase == "batch_split":
            self.batch_split_count += 1
        elif phase == "file_retry":
            self.retry_count += 1
        elif phase == "item_skipped_after_retries":
            self.skipped_line_count += max(self.count_line_numbers(event.get("line_numbers")), 1)
        self.update_problem_summary()

    def add_problem_event(self, event):
        if not hasattr(self, "problem_tree"):
            return
        event = dict(event)
        event.setdefault("time", self.timestamp())
        item_id = self.problem_tree.insert(
            "",
            "end",
            values=(
                event.get("time", self.timestamp()),
                self.problem_type_for_event(event),
                Path(event.get("input_file", "")).name if event.get("input_file") else "",
                self.compact_ui_text(self.problem_reference_for_event(event), 70),
                self.compact_ui_text(self.problem_action_for_event(event), 120),
                event.get("debug_path", ""),
            ),
        )
        self.problem_events[item_id] = event
        self.problem_tree.selection_set(item_id)
        self.problem_tree.focus(item_id)
        self.problem_tree.see(item_id)
        self.show_problem_detail(event)

    def add_sync_result(self, event):
        if not hasattr(self, "sync_tree"):
            return
        values = (
            event.get("status", ""),
            event.get("new_or_changed_entries", 0),
            event.get("reused_entries", 0),
            event.get("without_history", 0),
            event.get("source", ""),
            event.get("output", ""),
        )
        self.sync_tree.insert("", "end", values=values)

    def show_selected_problem(self, _event):
        selected = self.problem_tree.selection()
        if not selected:
            return
        detail = self.problem_events.get(selected[0])
        if detail is not None:
            self.show_problem_detail(detail)

    def show_problem_detail(self, event):
        if not hasattr(self, "problem_detail"):
            return
        self.problem_detail.configure(state="normal")
        self.problem_detail.delete("1.0", "end")
        self.problem_detail.insert("end", self.format_problem_detail(event))
        self.problem_detail.configure(state="disabled")

    def format_problem_detail(self, event):
        lines = [
            f"[{event.get('time', self.timestamp())}] {self.problem_type_for_event(event)}",
            f"Ação: {self.problem_action_for_event(event)}",
        ]
        reference = self.problem_reference_for_event(event)
        if reference:
            lines.append(f"Referência: {reference}")
        if event.get("input_file"):
            lines.append(f"Arquivo: {event.get('input_file')}")
        if event.get("message"):
            lines.append(f"Motivo: {event.get('message')}")
        if event.get("debug_path"):
            lines.append(f"Debug: {event.get('debug_path')}")
        return "\n".join(lines)

    def show_selected_error(self, _event):
        selected = self.error_tree.selection()
        if not selected:
            return
        detail = self.error_events.get(selected[0])
        if detail is None:
            values = self.error_tree.item(selected[0], "values")
            detail = {
                "time": values[0],
                "phase": values[1],
                "message": values[2],
                "debug_path": values[3],
            }
        self.show_error_detail(detail)

    def show_error_detail(self, event):
        self.error_detail.configure(state="normal")
        self.error_detail.delete("1.0", "end")
        self.error_detail.insert("end", self.format_error_for_file(event))
        self.error_detail.configure(state="disabled")

    def format_error_for_file(self, event):
        phase = event.get("phase", "")
        lines = [
            f"[{event.get('time', self.timestamp())}] {self.human_error_phase(phase)}",
            f"Motivo: {event.get('message', '')}",
        ]
        if event.get("input_file"):
            lines.append(f"Arquivo: {event.get('input_file')}")
        if event.get("line_numbers"):
            lines.append(f"Linhas afetadas: {event.get('line_numbers')}")
        if event.get("debug_path"):
            lines.append(f"Debug: {event.get('debug_path')}")
        if event.get("attempt"):
            lines.append(f"Tentativa: {event.get('attempt')}/{event.get('retries')}")
        if phase == "item_skipped_after_retries":
            lines.append("Ação: a linha foi mantida no original e a tradução continuou.")
        elif phase == "batch_split":
            lines.append("Ação: o lote foi dividido automaticamente para isolar o item problemático.")
        elif phase in {"selective_retry", "sync_selective_retry"}:
            lines.append("Ação: as traduções válidas foram mantidas e as pendências foram reportadas.")
        if event.get("traceback"):
            lines.append("")
            lines.append(event.get("traceback"))
        return "\n".join(lines)

    def human_error_phase(self, phase):
        labels = {
            "ollama_attempt": "Tentativa do modelo",
            "batch_split": "Lote dividido",
            "item_skipped_after_retries": "Linha ignorada após retries",
            "file_retry": "Recuperação do arquivo",
            "file_skipped_after_recovery": "Arquivo ignorado",
            "sync_file_skipped_after_recovery": "Arquivo ignorado",
            "selective_retry": "Revisão automática",
            "sync_selective_retry": "Revisão automática",
            "processo": "Processo",
            "sincronizacao": "Sincronização",
            "reparo": "Reparo",
        }
        return labels.get(phase, phase or "Erro")

    def timestamp(self):
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def main():
    root = tk.Tk()
    app = TranslatorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
