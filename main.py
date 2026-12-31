import os
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from fichasop_importer import run_import_to_fichasop
from offline_server import OfflineCrisServer
from ordo_importer import (
    find_cris_json_files,
    fix_local_attributes,
    run_fix_attributes_in_ordo,
    run_import_to_ordo,
)
from scraper import parse_cris_links, run_export, run_export_from_links


class ExportCrisApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Export-CRIS — Backup e Migração (FichasOP / Ordo Realitas)")
        self.geometry("820x660")
        self.minsize(740, 600)
        self.configure(bg="#13141f")

        self.stop_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self.last_output_dir: Path | None = None
        self.offline_server: OfflineCrisServer | None = None
        self.offline_url: str = ""

        default_dir = Path.home() / "Documents" / "Backup_CRIS"
        self.output_dir_var = tk.StringVar(value=str(default_dir))
        self.links_dir_var = tk.StringVar(value=str(default_dir))
        self.offline_dir_var = tk.StringVar(value=str(default_dir))
        self.fix_dir_var = tk.StringVar(value=str(default_dir))
        self.offline_status_var = tk.StringVar(value="Servidor offline parado.")
        self.player_name_var = tk.StringVar(value="")
        self.links_count_var = tk.StringVar(value="Cole 1 ou mais links do C.R.I.S. acima (pode colar direto do WhatsApp).")

        self.import_dir_var = tk.StringVar(value=str(default_dir))
        self.import_count_var = tk.StringVar(value="")
        self.fop_dir_var = tk.StringVar(value=str(default_dir))
        self.fop_count_var = tk.StringVar(value="")

        self.save_pdf_var = tk.BooleanVar(value=True)
        self.save_json_var = tk.BooleanVar(value=True)
        self.save_html_var = tk.BooleanVar(value=True)
        self.save_img_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Pronto para começar.")

        self._build_ui()
        self._refresh_import_count()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        bg = "#13141f"
        card_bg = "#1c1e2e"
        fg = "#f3f4f6"
        muted = "#9ca3af"
        accent = "#7c3aed"

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TProgressbar", troughcolor="#222436", background=accent, thickness=14)
        style.configure("TNotebook", background=bg, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background="#1c1e2e",
            foreground="#cbd5e1",
            padding=[12, 7],
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", accent)],
            foreground=[("selected", "#ffffff")],
        )

        # Header
        header = tk.Frame(self, bg=bg)
        header.pack(fill="x", padx=20, pady=(14, 6))
        tk.Label(
            header,
            text="Export-CRIS",
            font=("Segoe UI", 18, "bold"),
            fg="#ffffff",
            bg=bg,
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Exporte fichas do C.R.I.S. (sua conta ou links públicos) e importe para o Ordo Realitas.",
            font=("Segoe UI", 10),
            fg=muted,
            bg=bg,
        ).pack(anchor="w", pady=(2, 0))

        # Tabs
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="x", padx=20, pady=(4, 8))

        tab_export = tk.Frame(self.notebook, bg=bg)
        tab_links = tk.Frame(self.notebook, bg=bg)
        tab_fop = tk.Frame(self.notebook, bg=bg)
        tab_import = tk.Frame(self.notebook, bg=bg)
        tab_offline = tk.Frame(self.notebook, bg=bg)
        tab_fix = tk.Frame(self.notebook, bg=bg)
        self.notebook.add(tab_export, text=" 1. Minha Conta ")
        self.notebook.add(tab_links, text=" 2. Por Links ")
        self.notebook.add(tab_fop, text=" 3. FichasOP ")
        self.notebook.add(tab_import, text=" 4. Ordo Realitas ")
        self.notebook.add(tab_offline, text=" 5. Offline ")
        self.notebook.add(tab_fix, text=" 6. Corrigir ")

        # ==================== TAB 1: EXPORTAR MINHA CONTA ====================
        info1 = tk.Frame(tab_export, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        info1.pack(fill="x", padx=4, pady=(10, 10))
        tk.Label(
            info1,
            text=(
                "Como exportar todas as fichas da sua conta:\n"
                "1. Escolha a pasta onde salvar e clique em \"Iniciar Exportação\".\n"
                "2. Faça login na sua conta do C.R.I.S. na janela do navegador que abrir.\n"
                "3. Aguarde — o programa salva PDF, HTML, JSON e fotos de todas as fichas."
            ),
            font=("Segoe UI", 10),
            fg="#e5e7eb",
            bg=card_bg,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=12, pady=10)

        dest_frame = tk.Frame(tab_export, bg=bg)
        dest_frame.pack(fill="x", padx=4, pady=(0, 10))
        tk.Label(dest_frame, text="Salvar backup em:", font=("Segoe UI", 10, "bold"), fg=fg, bg=bg).pack(anchor="w")
        row1 = tk.Frame(dest_frame, bg=bg)
        row1.pack(fill="x", pady=(4, 0))
        tk.Entry(
            row1,
            textvariable=self.output_dir_var,
            font=("Segoe UI", 10),
            bg=card_bg,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            highlightbackground="#363a57",
            highlightthickness=1,
        ).pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        tk.Button(
            row1,
            text="Escolher pasta...",
            command=self._choose_export_folder,
            font=("Segoe UI", 10),
            bg="#2b2e45",
            fg=fg,
            activebackground="#3b3f5e",
            activeforeground="#ffffff",
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="right")

        self._build_format_checkboxes(tab_export, card_bg, fg)

        btns1 = tk.Frame(tab_export, bg=bg)
        btns1.pack(fill="x", padx=4, pady=(0, 6))
        self.start_export_btn = tk.Button(
            btns1,
            text="Iniciar Exportação",
            command=self._start_export,
            font=("Segoe UI", 11, "bold"),
            bg=accent,
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            relief="flat",
            padx=18,
            pady=8,
            cursor="hand2",
        )
        self.start_export_btn.pack(side="left")

        self.cancel_btn_1 = tk.Button(
            btns1,
            text="Cancelar",
            command=self._cancel_task,
            font=("Segoe UI", 10),
            bg="#3f2230",
            fg="#fca5a5",
            activebackground="#5c2b40",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            state="disabled",
            cursor="hand2",
        )
        self.cancel_btn_1.pack(side="left", padx=(10, 0))

        self.open_folder_btn = tk.Button(
            btns1,
            text="Abrir pasta do Backup",
            command=self._open_backup_folder,
            font=("Segoe UI", 10),
            bg="#1f3b2d",
            fg="#86efac",
            activebackground="#29523d",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            state="disabled",
            cursor="hand2",
        )
        self.open_folder_btn.pack(side="right")

        # ==================== TAB 2: EXPORTAR POR LINKS PÚBLICOS ====================
        top_links = tk.Frame(tab_links, bg=bg)
        top_links.pack(fill="x", padx=4, pady=(10, 6))

        # Player name + Base folder side by side
        player_col = tk.Frame(top_links, bg=bg)
        player_col.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(player_col, text="Nome do jogador (pasta):", font=("Segoe UI", 10, "bold"), fg=fg, bg=bg).pack(
            anchor="w"
        )
        tk.Entry(
            player_col,
            textvariable=self.player_name_var,
            font=("Segoe UI", 10),
            bg=card_bg,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            highlightbackground="#363a57",
            highlightthickness=1,
        ).pack(fill="x", ipady=5, pady=(3, 0))

        dir_col = tk.Frame(top_links, bg=bg)
        dir_col.pack(side="left", fill="x", expand=True)
        tk.Label(dir_col, text="Pasta base:", font=("Segoe UI", 10, "bold"), fg=fg, bg=bg).pack(anchor="w")
        dir_row = tk.Frame(dir_col, bg=bg)
        dir_row.pack(fill="x", pady=(3, 0))
        tk.Entry(
            dir_row,
            textvariable=self.links_dir_var,
            font=("Segoe UI", 10),
            bg=card_bg,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            highlightbackground="#363a57",
            highlightthickness=1,
        ).pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 6))
        tk.Button(
            dir_row,
            text="...",
            command=self._choose_links_folder,
            font=("Segoe UI", 10),
            bg="#2b2e45",
            fg=fg,
            activebackground="#3b3f5e",
            activeforeground="#ffffff",
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="right")

        links_box_frame = tk.Frame(tab_links, bg=bg)
        links_box_frame.pack(fill="x", padx=4, pady=(4, 6))
        tk.Label(
            links_box_frame,
            text="Links das fichas públicas do C.R.I.S. (um por linha ou colados direto do WhatsApp):",
            font=("Segoe UI", 10, "bold"),
            fg=fg,
            bg=bg,
        ).pack(anchor="w")
        self.links_text = scrolledtext.ScrolledText(
            links_box_frame,
            height=5,
            font=("Consolas", 9),
            bg=card_bg,
            fg=fg,
            insertbackground="#ffffff",
            relief="flat",
            highlightbackground="#363a57",
            highlightthickness=1,
        )
        self.links_text.pack(fill="x", pady=(4, 2))
        self.links_text.bind("<KeyRelease>", lambda _e: self._refresh_links_count())
        self.links_text.bind("<<Paste>>", lambda _e: self.after(50, self._refresh_links_count))

        tk.Label(
            links_box_frame,
            textvariable=self.links_count_var,
            font=("Segoe UI", 9),
            fg="#a78bfa",
            bg=bg,
        ).pack(anchor="w")

        self._build_format_checkboxes(tab_links, card_bg, fg)

        btns_links = tk.Frame(tab_links, bg=bg)
        btns_links.pack(fill="x", padx=4, pady=(0, 6))
        self.start_links_btn = tk.Button(
            btns_links,
            text="Exportar Links",
            command=self._start_links_export,
            font=("Segoe UI", 11, "bold"),
            bg=accent,
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            relief="flat",
            padx=18,
            pady=8,
            cursor="hand2",
        )
        self.start_links_btn.pack(side="left")

        self.cancel_btn_links = tk.Button(
            btns_links,
            text="Cancelar",
            command=self._cancel_task,
            font=("Segoe UI", 10),
            bg="#3f2230",
            fg="#fca5a5",
            activebackground="#5c2b40",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            state="disabled",
            cursor="hand2",
        )
        self.cancel_btn_links.pack(side="left", padx=(10, 0))

        self.open_links_folder_btn = tk.Button(
            btns_links,
            text="Abrir pasta do Jogador",
            command=self._open_backup_folder,
            font=("Segoe UI", 10),
            bg="#1f3b2d",
            fg="#86efac",
            activebackground="#29523d",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            state="disabled",
            cursor="hand2",
        )
        self.open_links_folder_btn.pack(side="right")

        # ==================== TAB 3: IMPORTAR PARA FICHASOP ====================
        info_fop = tk.Frame(tab_fop, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        info_fop.pack(fill="x", padx=4, pady=(10, 10))
        tk.Label(
            info_fop,
            text=(
                "Como importar para o FichasOP (fichasop.com):\n"
                "1. Selecione a pasta do backup do C.R.I.S. (ou a pasta de um jogador específico).\n"
                "2. Clique em \"Importar no FichasOP\" e faça login na sua conta na janela que abrir.\n"
                "3. O programa cria cada ficha (foto, atributos, PV/PD/SAN/PE, perícias, ataques, itens,\n"
                "   habilidades, rituais e história/anotações) automaticamente no FichasOP!"
            ),
            font=("Segoe UI", 10),
            fg="#e5e7eb",
            bg=card_bg,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=12, pady=10)

        fop_frame = tk.Frame(tab_fop, bg=bg)
        fop_frame.pack(fill="x", padx=4, pady=(0, 8))
        tk.Label(fop_frame, text="Pasta do Backup do C.R.I.S.:", font=("Segoe UI", 10, "bold"), fg=fg, bg=bg).pack(
            anchor="w"
        )
        row_fop = tk.Frame(fop_frame, bg=bg)
        row_fop.pack(fill="x", pady=(4, 0))
        tk.Entry(
            row_fop,
            textvariable=self.fop_dir_var,
            font=("Segoe UI", 10),
            bg=card_bg,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            highlightbackground="#363a57",
            highlightthickness=1,
        ).pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        tk.Button(
            row_fop,
            text="Escolher pasta...",
            command=self._choose_fop_folder,
            font=("Segoe UI", 10),
            bg="#2b2e45",
            fg=fg,
            activebackground="#3b3f5e",
            activeforeground="#ffffff",
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="right")

        tk.Label(
            fop_frame,
            textvariable=self.fop_count_var,
            font=("Segoe UI", 10),
            fg="#a78bfa",
            bg=bg,
        ).pack(anchor="w", pady=(6, 0))

        btns_fop = tk.Frame(tab_fop, bg=bg)
        btns_fop.pack(fill="x", padx=4, pady=(6, 6))
        self.start_fop_btn = tk.Button(
            btns_fop,
            text="Importar no FichasOP",
            command=self._start_fop_import,
            font=("Segoe UI", 11, "bold"),
            bg=accent,
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            relief="flat",
            padx=18,
            pady=8,
            cursor="hand2",
        )
        self.start_fop_btn.pack(side="left")

        self.cancel_btn_fop = tk.Button(
            btns_fop,
            text="Cancelar",
            command=self._cancel_task,
            font=("Segoe UI", 10),
            bg="#3f2230",
            fg="#fca5a5",
            activebackground="#5c2b40",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            state="disabled",
            cursor="hand2",
        )
        self.cancel_btn_fop.pack(side="right")

        # ==================== TAB 3: IMPORTAR PARA ORDO REALITAS ====================
        info2 = tk.Frame(tab_import, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        info2.pack(fill="x", padx=4, pady=(10, 10))
        tk.Label(
            info2,
            text=(
                "Como importar para o Ordo Realitas (ordorealitas.com):\n"
                "1. Selecione a pasta do backup do C.R.I.S. (ou a pasta de um jogador específico).\n"
                "2. Clique em \"Importar no Ordo Realitas\" e faça login com Google na janela que abrir.\n"
                "3. O programa converte cada ficha e cria automaticamente na sua conta do Ordo Realitas!"
            ),
            font=("Segoe UI", 10),
            fg="#e5e7eb",
            bg=card_bg,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=12, pady=10)

        imp_frame = tk.Frame(tab_import, bg=bg)
        imp_frame.pack(fill="x", padx=4, pady=(0, 8))
        tk.Label(imp_frame, text="Pasta do Backup do C.R.I.S.:", font=("Segoe UI", 10, "bold"), fg=fg, bg=bg).pack(
            anchor="w"
        )
        row2 = tk.Frame(imp_frame, bg=bg)
        row2.pack(fill="x", pady=(4, 0))
        tk.Entry(
            row2,
            textvariable=self.import_dir_var,
            font=("Segoe UI", 10),
            bg=card_bg,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            highlightbackground="#363a57",
            highlightthickness=1,
        ).pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        tk.Button(
            row2,
            text="Escolher pasta...",
            command=self._choose_import_folder,
            font=("Segoe UI", 10),
            bg="#2b2e45",
            fg=fg,
            activebackground="#3b3f5e",
            activeforeground="#ffffff",
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="right")

        tk.Label(
            imp_frame,
            textvariable=self.import_count_var,
            font=("Segoe UI", 10),
            fg="#a78bfa",
            bg=bg,
        ).pack(anchor="w", pady=(6, 0))

        btns2 = tk.Frame(tab_import, bg=bg)
        btns2.pack(fill="x", padx=4, pady=(6, 6))
        self.start_import_btn = tk.Button(
            btns2,
            text="Importar no Ordo Realitas",
            command=lambda: self._start_import(convert_only=False),
            font=("Segoe UI", 11, "bold"),
            bg=accent,
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            relief="flat",
            padx=18,
            pady=8,
            cursor="hand2",
        )
        self.start_import_btn.pack(side="left")

        self.convert_only_btn = tk.Button(
            btns2,
            text="Só converter JSONs",
            command=lambda: self._start_import(convert_only=True),
            font=("Segoe UI", 10),
            bg="#2b2e45",
            fg=fg,
            activebackground="#3b3f5e",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            cursor="hand2",
        )
        self.convert_only_btn.pack(side="left", padx=(10, 0))

        self.cancel_btn_2 = tk.Button(
            btns2,
            text="Cancelar",
            command=self._cancel_task,
            font=("Segoe UI", 10),
            bg="#3f2230",
            fg="#fca5a5",
            activebackground="#5c2b40",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            state="disabled",
            cursor="hand2",
        )
        self.cancel_btn_2.pack(side="right")

        # ==================== TAB 4: C.R.I.S. OFFLINE ====================
        info4 = tk.Frame(tab_offline, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        info4.pack(fill="x", padx=4, pady=(10, 10))
        tk.Label(
            info4,
            text=(
                "C.R.I.S. Offline (100% local, sem internet e sem login):\n"
                "• Abre no seu navegador com o mesmo visual escuro, 3 colunas, pentagrama de atributos,\n"
                "  barras de PV/PE/SAN/PD, perícias com rolagem de dados e as 5 abas editáveis.\n"
                "• Carrega automaticamente todas as fichas do seu Backup_CRIS e salva direto no seu PC!"
            ),
            font=("Segoe UI", 10),
            fg="#e5e7eb",
            bg=card_bg,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=12, pady=10)

        off_frame = tk.Frame(tab_offline, bg=bg)
        off_frame.pack(fill="x", padx=4, pady=(0, 8))
        tk.Label(off_frame, text="Pasta das fichas (Backup_CRIS):", font=("Segoe UI", 10, "bold"), fg=fg, bg=bg).pack(
            anchor="w"
        )
        row4 = tk.Frame(off_frame, bg=bg)
        row4.pack(fill="x", pady=(4, 0))
        tk.Entry(
            row4,
            textvariable=self.offline_dir_var,
            font=("Segoe UI", 10),
            bg=card_bg,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            highlightbackground="#363a57",
            highlightthickness=1,
        ).pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        tk.Button(
            row4,
            text="Escolher pasta...",
            command=self._choose_offline_folder,
            font=("Segoe UI", 10),
            bg="#2b2e45",
            fg=fg,
            activebackground="#3b3f5e",
            activeforeground="#ffffff",
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="right")

        tk.Label(
            off_frame,
            textvariable=self.offline_status_var,
            font=("Segoe UI", 10),
            fg="#86efac",
            bg=bg,
        ).pack(anchor="w", pady=(6, 0))

        btns4 = tk.Frame(tab_offline, bg=bg)
        btns4.pack(fill="x", padx=4, pady=(6, 6))
        self.open_offline_btn = tk.Button(
            btns4,
            text="Abrir C.R.I.S. Offline no Navegador",
            command=self._open_cris_offline,
            font=("Segoe UI", 11, "bold"),
            bg=accent,
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            relief="flat",
            padx=18,
            pady=8,
            cursor="hand2",
        )
        self.open_offline_btn.pack(side="left")

        self.stop_offline_btn = tk.Button(
            btns4,
            text="Parar Servidor",
            command=self._stop_cris_offline,
            font=("Segoe UI", 10),
            bg="#3f2230",
            fg="#fca5a5",
            activebackground="#5c2b40",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            state="disabled",
            cursor="hand2",
        )
        self.stop_offline_btn.pack(side="right")

        # ==================== TAB 5: CORRIGIR ATRIBUTOS ====================
        info5 = tk.Frame(tab_fix, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        info5.pack(fill="x", padx=4, pady=(10, 10))
        tk.Label(
            info5,
            text=(
                "Correção de atributos invertidos (FOR ↔ AGI e PRE ↔ VIG):\n"
                "• Use esta aba para corrigir fichas já convertidas/importadas antes desta atualização.\n"
                "• Arquivos locais (JSONs do Ordo e C.R.I.S. Offline) são protegidos contra dupla inversão.\n"
                "• Novas exportações e importações já saem na ordem correta automaticamente!"
            ),
            font=("Segoe UI", 10),
            fg="#e5e7eb",
            bg=card_bg,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=12, pady=10)

        fix_frame = tk.Frame(tab_fix, bg=bg)
        fix_frame.pack(fill="x", padx=4, pady=(0, 10))
        tk.Label(fix_frame, text="Pasta do Backup_CRIS:", font=("Segoe UI", 10, "bold"), fg=fg, bg=bg).pack(anchor="w")
        row5 = tk.Frame(fix_frame, bg=bg)
        row5.pack(fill="x", pady=(4, 0))
        tk.Entry(
            row5,
            textvariable=self.fix_dir_var,
            font=("Segoe UI", 10),
            bg=card_bg,
            fg=fg,
            insertbackground=fg,
            relief="flat",
            highlightbackground="#363a57",
            highlightthickness=1,
        ).pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        tk.Button(
            row5,
            text="Escolher pasta...",
            command=self._choose_fix_folder,
            font=("Segoe UI", 10),
            bg="#2b2e45",
            fg=fg,
            activebackground="#3b3f5e",
            activeforeground="#ffffff",
            relief="flat",
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="right")

        btns5 = tk.Frame(tab_fix, bg=bg)
        btns5.pack(fill="x", padx=4, pady=(4, 6))
        self.fix_local_btn = tk.Button(
            btns5,
            text="Corrigir Arquivos Locais",
            command=self._start_fix_local,
            font=("Segoe UI", 10, "bold"),
            bg="#2b2e45",
            fg="#ffffff",
            activebackground="#3b3f5e",
            activeforeground="#ffffff",
            relief="flat",
            padx=14,
            pady=8,
            cursor="hand2",
        )
        self.fix_local_btn.pack(side="left")

        self.fix_ordo_btn = tk.Button(
            btns5,
            text="Corrigir no Ordo Realitas (Online)",
            command=self._start_fix_ordo_online,
            font=("Segoe UI", 10, "bold"),
            bg=accent,
            fg="#ffffff",
            activebackground="#6d28d9",
            activeforeground="#ffffff",
            relief="flat",
            padx=16,
            pady=8,
            cursor="hand2",
        )
        self.fix_ordo_btn.pack(side="left", padx=(10, 0))

        self.cancel_btn_fix = tk.Button(
            btns5,
            text="Cancelar",
            command=self._cancel_task,
            font=("Segoe UI", 10),
            bg="#3f2230",
            fg="#fca5a5",
            activebackground="#5c2b40",
            activeforeground="#ffffff",
            relief="flat",
            padx=12,
            pady=8,
            state="disabled",
            cursor="hand2",
        )
        self.cancel_btn_fix.pack(side="right")

        # ==================== SHARED PROGRESS & LOG ====================
        prog_frame = tk.Frame(self, bg=bg)
        prog_frame.pack(fill="x", padx=20, pady=(2, 6))
        tk.Label(prog_frame, textvariable=self.status_var, font=("Segoe UI", 10), fg="#c4b5fd", bg=bg).pack(anchor="w")
        self.progress = ttk.Progressbar(prog_frame, mode="determinate", maximum=100, value=0)
        self.progress.pack(fill="x", pady=(4, 0))

        log_frame = tk.Frame(self, bg=bg)
        log_frame.pack(fill="both", expand=True, padx=20, pady=(4, 14))
        self.log_box = scrolledtext.ScrolledText(
            log_frame,
            height=8,
            font=("Consolas", 9),
            bg="#0d0e16",
            fg="#d1d5db",
            insertbackground="#ffffff",
            relief="flat",
            highlightbackground="#2d3047",
            highlightthickness=1,
            state="disabled",
        )
        self.log_box.pack(fill="both", expand=True)

    def _build_format_checkboxes(self, parent: tk.Frame, card_bg: str, fg: str) -> None:
        opts = tk.Frame(parent, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        opts.pack(fill="x", padx=4, pady=(0, 8))
        tk.Label(opts, text="O que salvar de cada ficha:", font=("Segoe UI", 10, "bold"), fg=fg, bg=card_bg).pack(
            anchor="w", padx=12, pady=(6, 3)
        )
        checks_row = tk.Frame(opts, bg=card_bg)
        checks_row.pack(fill="x", padx=12, pady=(0, 6))

        for text, var in [
            ("PDF completo", self.save_pdf_var),
            ("JSON (p/ importar)", self.save_json_var),
            ("HTML", self.save_html_var),
            ("Retratos", self.save_img_var),
        ]:
            tk.Checkbutton(
                checks_row,
                text=text,
                variable=var,
                font=("Segoe UI", 10),
                fg=fg,
                bg=card_bg,
                selectcolor="#2b2e45",
                activebackground=card_bg,
                activeforeground="#ffffff",
            ).pack(side="left", padx=(0, 12))

    def _choose_export_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.output_dir_var.get(), title="Escolha onde salvar o backup")
        if chosen:
            self.output_dir_var.set(chosen)
            self.links_dir_var.set(chosen)
            self.fop_dir_var.set(chosen)
            self.import_dir_var.set(chosen)
            self.offline_dir_var.set(chosen)
            self.fix_dir_var.set(chosen)
            self._refresh_import_count()

    def _choose_links_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.links_dir_var.get(), title="Escolha a pasta base")
        if chosen:
            self.links_dir_var.set(chosen)

    def _choose_import_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.import_dir_var.get(), title="Escolha a pasta do Backup_CRIS")
        if chosen:
            self.import_dir_var.set(chosen)
            self._refresh_import_count()

    def _choose_fop_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.fop_dir_var.get(), title="Escolha a pasta do Backup_CRIS")
        if chosen:
            self.fop_dir_var.set(chosen)
            self._refresh_import_count()

    def _choose_offline_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.offline_dir_var.get(), title="Escolha a pasta do Backup_CRIS")
        if chosen:
            self.offline_dir_var.set(chosen)
            if self.offline_server:
                self._stop_cris_offline()

    def _open_cris_offline(self) -> None:
        folder = Path(self.offline_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if self.offline_server is None:
                self.offline_server = OfflineCrisServer(folder)
                self.offline_url = self.offline_server.start()
                self._append_log(f"C.R.I.S. Offline iniciado em {self.offline_url} (pasta: {folder})")
            self.offline_status_var.set(f"Rodando localmente em: {self.offline_url} (mantenha esta janela aberta)")
            self.stop_offline_btn.configure(state="normal")
            webbrowser.open(self.offline_url)
        except Exception as e:
            messagebox.showerror("Erro ao iniciar C.R.I.S. Offline", str(e))

    def _stop_cris_offline(self) -> None:
        if self.offline_server:
            try:
                self.offline_server.stop()
            except Exception:
                pass
            self.offline_server = None
            self.offline_url = ""
            self.offline_status_var.set("Servidor offline parado.")
            self.stop_offline_btn.configure(state="disabled")
            self._append_log("Servidor C.R.I.S. Offline encerrado.")

    def _on_close(self) -> None:
        self._stop_cris_offline()
        self.destroy()

    def _refresh_links_count(self) -> None:
        raw = self.links_text.get("1.0", "end")
        links = parse_cris_links(raw)
        if links:
            self.links_count_var.set(f"{len(links)} link(s) válido(s) do C.R.I.S. detectado(s)!")
        else:
            self.links_count_var.set("Cole 1 ou mais links do C.R.I.S. acima (ex.: https://crisordemparanormal.com/agente/...).")

    def _refresh_import_count(self) -> None:
        folder = Path(self.import_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        files = find_cris_json_files(folder)
        if files:
            self.import_count_var.set(f"Fichas encontradas prontas para importar: {len(files)}")
        else:
            self.import_count_var.set("Nenhuma ficha (*_dados.json) encontrada nesta pasta ainda.")

        fop_folder = Path(self.fop_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        fop_files = find_cris_json_files(fop_folder)
        if fop_files:
            self.fop_count_var.set(f"Fichas encontradas prontas para importar: {len(fop_files)}")
        else:
            self.fop_count_var.set("Nenhuma ficha (*_dados.json) encontrada nesta pasta ainda.")

    def _append_log(self, msg: str) -> None:
        def _do() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self.after(0, _do)

    def _update_progress(self, current: int, total: int, text: str) -> None:
        def _do() -> None:
            self.status_var.set(text)
            pct = int((current / total) * 100) if total > 0 else 0
            self.progress["value"] = pct

        self.after(0, _do)

    def _set_running_state(self, running: bool) -> None:
        state_idle = "disabled" if running else "normal"
        state_run = "normal" if running else "disabled"
        self.start_export_btn.configure(state=state_idle)
        self.start_links_btn.configure(state=state_idle)
        self.start_fop_btn.configure(state=state_idle)
        self.start_import_btn.configure(state=state_idle)
        self.convert_only_btn.configure(state=state_idle)
        self.fix_local_btn.configure(state=state_idle)
        self.fix_ordo_btn.configure(state=state_idle)
        self.cancel_btn_1.configure(state=state_run)
        self.cancel_btn_links.configure(state=state_run)
        self.cancel_btn_fop.configure(state=state_run)
        self.cancel_btn_2.configure(state=state_run)
        self.cancel_btn_fix.configure(state=state_run)

    def _clear_log(self) -> None:
        self.progress["value"] = 0
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    # ---- Tab 1: Account Export ----
    def _start_export(self) -> None:
        if not any([self.save_pdf_var.get(), self.save_json_var.get(), self.save_html_var.get(), self.save_img_var.get()]):
            messagebox.showwarning("Nenhuma opção marcada", "Marque pelo menos um formato para exportar.")
            return

        out_dir = Path(self.output_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        self.last_output_dir = out_dir
        self.stop_event.clear()
        self._set_running_state(True)
        self.open_folder_btn.configure(state="disabled")
        self._clear_log()

        self.worker_thread = threading.Thread(target=self._run_export_worker, args=(out_dir,), daemon=True)
        self.worker_thread.start()

    def _run_export_worker(self, out_dir: Path) -> None:
        try:
            result = run_export(
                output_dir=out_dir,
                save_pdf=self.save_pdf_var.get(),
                save_json=self.save_json_var.get(),
                save_html=self.save_html_var.get(),
                save_image=self.save_img_var.get(),
                log=self._append_log,
                on_progress=self._update_progress,
                stop_event=self.stop_event,
            )
            self.after(0, lambda: self._on_export_finished(result, None, from_links=False))
        except Exception as e:
            self._append_log(f"\nERRO: {e}")
            self.after(0, lambda: self._on_export_finished(None, str(e), from_links=False))

    # ---- Tab 2: Public Links Export ----
    def _start_links_export(self) -> None:
        if not any([self.save_pdf_var.get(), self.save_json_var.get(), self.save_html_var.get(), self.save_img_var.get()]):
            messagebox.showwarning("Nenhuma opção marcada", "Marque pelo menos um formato para exportar.")
            return

        raw_text = self.links_text.get("1.0", "end")
        links = parse_cris_links(raw_text)
        if not links:
            messagebox.showwarning(
                "Nenhum link válido",
                "Cole pelo menos um link de ficha do C.R.I.S.\nExemplo: https://crisordemparanormal.com/agente/...",
            )
            return

        base_dir = Path(self.links_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        player_name = self.player_name_var.get().strip()
        self.last_output_dir = base_dir
        self.stop_event.clear()
        self._set_running_state(True)
        self.open_links_folder_btn.configure(state="disabled")
        self._clear_log()

        self.worker_thread = threading.Thread(
            target=self._run_links_worker,
            args=(links, base_dir, player_name),
            daemon=True,
        )
        self.worker_thread.start()

    def _run_links_worker(self, links: list[str], base_dir: Path, player_name: str) -> None:
        try:
            result = run_export_from_links(
                links=links,
                output_dir=base_dir,
                player_name=player_name,
                save_pdf=self.save_pdf_var.get(),
                save_json=self.save_json_var.get(),
                save_html=self.save_html_var.get(),
                save_image=self.save_img_var.get(),
                log=self._append_log,
                on_progress=self._update_progress,
                stop_event=self.stop_event,
            )
            self.after(0, lambda: self._on_export_finished(result, None, from_links=True))
        except Exception as e:
            self._append_log(f"\nERRO: {e}")
            self.after(0, lambda: self._on_export_finished(None, str(e), from_links=True))

    def _on_export_finished(self, result: dict | None, error: str | None, from_links: bool = False) -> None:
        self._set_running_state(False)
        if result and result.get("target_dir"):
            self.last_output_dir = Path(result["target_dir"])
        target_str = str(self.last_output_dir or self.output_dir_var.get())
        self.import_dir_var.set(target_str)
        self.fop_dir_var.set(target_str)
        self._refresh_import_count()

        if error:
            self.status_var.set("Ocorreu um erro durante a exportação.")
            messagebox.showerror("Erro na exportação", error)
            return

        if result and result.get("exported", 0) > 0:
            if from_links:
                self.open_links_folder_btn.configure(state="normal")
            else:
                self.open_folder_btn.configure(state="normal")
            exported = result["exported"]
            total = result["total"]
            errs = len(result.get("errors", []))
            msg = f"Backup concluído!\n\nFichas exportadas: {exported} de {total}"
            if errs:
                msg += f"\nAvisos/erros: {errs}"
            msg += f"\n\nPasta: {self.last_output_dir}\n\nDeseja abrir a pasta do backup agora?"
            if messagebox.askyesno("Backup Concluído", msg):
                self._open_backup_folder()
        elif result and result.get("cancelled"):
            self.status_var.set("Exportação cancelada.")
        else:
            messagebox.showinfo("Aviso", "Nenhuma ficha foi exportada. Verifique os links ou permissões de privacidade.")

    # ---- Tab 3: Ordo Realitas Import ----
    def _start_import(self, convert_only: bool = False) -> None:
        imp_dir = Path(self.import_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        files = find_cris_json_files(imp_dir)
        if not files:
            messagebox.showwarning(
                "Nenhuma ficha encontrada",
                f"Não encontrei arquivos '*_dados.json' em:\n{imp_dir}\n\nExporte suas fichas do C.R.I.S. primeiro (com JSON marcado).",
            )
            return

        self.last_output_dir = imp_dir
        self.stop_event.clear()
        self._set_running_state(True)
        self._clear_log()

        self.worker_thread = threading.Thread(
            target=self._run_import_worker,
            args=(imp_dir, convert_only),
            daemon=True,
        )
        self.worker_thread.start()

    def _run_import_worker(self, imp_dir: Path, convert_only: bool) -> None:
        try:
            result = run_import_to_ordo(
                backup_dir=imp_dir,
                log=self._append_log,
                on_progress=self._update_progress,
                stop_event=self.stop_event,
                convert_only=convert_only,
            )
            self.after(0, lambda: self._on_import_finished(result, convert_only, None))
        except Exception as e:
            self._append_log(f"\nERRO: {e}")
            self.after(0, lambda: self._on_import_finished(None, convert_only, str(e)))

    def _on_import_finished(self, result: dict | None, convert_only: bool, error: str | None) -> None:
        self._set_running_state(False)
        if error:
            self.status_var.set("Ocorreu um erro durante a importação.")
            messagebox.showerror("Erro na importação", error)
            return

        if not result:
            return

        if result.get("cancelled"):
            self.status_var.set("Importação cancelada.")
            return

        if convert_only:
            conv = result.get("converted", 0)
            total = result.get("total", 0)
            msg = (
                f"Conversão concluída!\n\n"
                f"Arquivos gerados (*_ordorealitas.json): {conv} de {total}\n"
                f"Pasta: {self.last_output_dir}\n\n"
                f"Você pode importá-los manualmente no Ordo Realitas clicando em IMPORTAR na ficha.\n"
                f"Deseja abrir a pasta agora?"
            )
            if messagebox.askyesno("Conversão Concluída", msg):
                self._open_backup_folder()
        else:
            imp = result.get("imported", 0)
            total = result.get("total", 0)
            errs = len(result.get("errors", []))
            msg = f"Importação concluída!\n\nFichas importadas no Ordo Realitas: {imp} de {total}"
            if errs:
                msg += f"\nAvisos/erros: {errs}"
            messagebox.showinfo("Importação Concluída", msg)

    def _cancel_task(self) -> None:
        self.stop_event.set()
        self.status_var.set("Cancelando...")
        self.cancel_btn_1.configure(state="disabled")
        self.cancel_btn_links.configure(state="disabled")
        self.cancel_btn_fop.configure(state="disabled")
        self.cancel_btn_2.configure(state="disabled")
        self.cancel_btn_fix.configure(state="disabled")

    # ---- Tab 3: FichasOP Import ----
    def _start_fop_import(self) -> None:
        fop_dir = Path(self.fop_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        files = find_cris_json_files(fop_dir)
        if not files:
            messagebox.showwarning(
                "Nenhuma ficha encontrada",
                f"Não encontrei arquivos '*_dados.json' em:\n{fop_dir}\n\nExporte suas fichas do C.R.I.S. primeiro (com JSON marcado).",
            )
            return

        self.last_output_dir = fop_dir
        self.stop_event.clear()
        self._set_running_state(True)
        self._clear_log()

        self.worker_thread = threading.Thread(target=self._run_fop_worker, args=(fop_dir,), daemon=True)
        self.worker_thread.start()

    def _run_fop_worker(self, fop_dir: Path) -> None:
        try:
            result = run_import_to_fichasop(
                backup_dir=fop_dir,
                log=self._append_log,
                on_progress=self._update_progress,
                stop_event=self.stop_event,
            )
            self.after(0, lambda: self._on_fop_finished(result, None))
        except Exception as e:
            self._append_log(f"\nERRO: {e}")
            self.after(0, lambda: self._on_fop_finished(None, str(e)))

    def _on_fop_finished(self, result: dict | None, error: str | None) -> None:
        self._set_running_state(False)
        if error:
            self.status_var.set("Ocorreu um erro durante a importação no FichasOP.")
            messagebox.showerror("Erro na importação", error)
            return
        if not result:
            return
        if result.get("cancelled"):
            self.status_var.set("Importação no FichasOP cancelada.")
            return
        imp = result.get("imported", 0)
        total = result.get("total", 0)
        errs = len(result.get("errors", []))
        msg = f"Importação concluída!\n\nFichas importadas no FichasOP: {imp} de {total}"
        if errs:
            msg += f"\nAvisos/erros: {errs}"
        messagebox.showinfo("FichasOP — Importação Concluída", msg)

    # ---- Tab 5: Fix Swapped Attributes ----
    def _choose_fix_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.fix_dir_var.get(), title="Escolha a pasta do Backup_CRIS")
        if chosen:
            self.fix_dir_var.set(chosen)

    def _start_fix_local(self) -> None:
        folder = Path(self.fix_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        self._clear_log()
        self._append_log(f"Corrigindo atributos (FOR↔AGI e PRE↔VIG) nos arquivos locais em: {folder}")
        res = fix_local_attributes(folder, log=self._append_log, force=False)
        total_fixed = res["fixed_ordo"] + res["fixed_offline"]
        self.progress["value"] = 100
        self.status_var.set(f"Correção local concluída: {total_fixed} arquivo(s) corrigido(s).")
        messagebox.showinfo(
            "Correção Local Concluída",
            f"Arquivos corrigidos:\n"
            f"• JSONs do Ordo Realitas: {res['fixed_ordo']}\n"
            f"• Fichas C.R.I.S. Offline: {res['fixed_offline']}\n"
            f"• Já estavam corretos (pulados): {res['skipped']}",
        )

    def _start_fix_ordo_online(self) -> None:
        if not messagebox.askyesno(
            "Confirmar correção no Ordo Realitas",
            "Isso vai abrir o Ordo Realitas e inverter FOR↔AGI e PRE↔VIG em TODAS as fichas da conta logada.\n\n"
            "Execute apenas 1 vez por conta (se rodar 2 vezes, os atributos voltam a inverter!).\n\n"
            "Deseja continuar?",
        ):
            return

        self.stop_event.clear()
        self._set_running_state(True)
        self._clear_log()
        self.worker_thread = threading.Thread(target=self._run_fix_ordo_worker, daemon=True)
        self.worker_thread.start()

    def _run_fix_ordo_worker(self) -> None:
        try:
            res = run_fix_attributes_in_ordo(
                log=self._append_log,
                on_progress=self._update_progress,
                stop_event=self.stop_event,
            )
            self.after(0, lambda: self._on_fix_ordo_finished(res, None))
        except Exception as e:
            self._append_log(f"\nERRO: {e}")
            self.after(0, lambda: self._on_fix_ordo_finished(None, str(e)))

    def _on_fix_ordo_finished(self, res: dict | None, error: str | None) -> None:
        self._set_running_state(False)
        if error:
            self.status_var.set("Erro ao corrigir atributos online.")
            messagebox.showerror("Erro", error)
            return
        if not res:
            return
        if res.get("cancelled"):
            self.status_var.set("Correção cancelada.")
            return
        messagebox.showinfo(
            "Correção Concluída",
            f"Fichas corrigidas no Ordo Realitas: {res.get('fixed', 0)} de {res.get('total', 0)}\n"
            f"Erros: {len(res.get('errors', []))}",
        )

    def _open_backup_folder(self) -> None:
        target = self.last_output_dir or Path(self.output_dir_var.get())
        if target.exists():
            os.startfile(str(target))


if __name__ == "__main__":
    app = ExportCrisApp()
    app.mainloop()
