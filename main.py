import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from ordo_importer import find_cris_json_files, run_import_to_ordo
from scraper import run_export


class ExportCrisApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Export-CRIS — Backup e Migração para Ordo Realitas")
        self.geometry("720x620")
        self.minsize(650, 560)
        self.configure(bg="#13141f")

        self.stop_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self.last_output_dir: Path | None = None

        default_dir = Path.home() / "Documents" / "Backup_CRIS"
        self.output_dir_var = tk.StringVar(value=str(default_dir))
        self.import_dir_var = tk.StringVar(value=str(default_dir))
        self.import_count_var = tk.StringVar(value="")

        self.save_pdf_var = tk.BooleanVar(value=True)
        self.save_json_var = tk.BooleanVar(value=True)
        self.save_html_var = tk.BooleanVar(value=True)
        self.save_img_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Pronto para começar.")

        self._build_ui()
        self._refresh_import_count()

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
            padding=[14, 7],
            font=("Segoe UI", 10, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", accent)],
            foreground=[("selected", "#ffffff")],
        )

        # Header
        header = tk.Frame(self, bg=bg)
        header.pack(fill="x", padx=20, pady=(16, 8))
        tk.Label(
            header,
            text="Export-CRIS",
            font=("Segoe UI", 18, "bold"),
            fg="#ffffff",
            bg=bg,
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Exporte suas fichas do C.R.I.S. e importe automaticamente para o Ordo Realitas.",
            font=("Segoe UI", 10),
            fg=muted,
            bg=bg,
        ).pack(anchor="w", pady=(2, 0))

        # Tabs
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="x", padx=20, pady=(4, 10))

        tab_export = tk.Frame(self.notebook, bg=bg)
        tab_import = tk.Frame(self.notebook, bg=bg)
        self.notebook.add(tab_export, text="  1. Exportar do C.R.I.S.  ")
        self.notebook.add(tab_import, text="  2. Importar para Ordo Realitas  ")

        # ==================== TAB 1: EXPORTAR DO CRIS ====================
        info1 = tk.Frame(tab_export, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        info1.pack(fill="x", padx=4, pady=(10, 10))
        tk.Label(
            info1,
            text=(
                "Como exportar:\n"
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

        opts = tk.Frame(tab_export, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        opts.pack(fill="x", padx=4, pady=(0, 10))
        tk.Label(opts, text="O que salvar de cada ficha:", font=("Segoe UI", 10, "bold"), fg=fg, bg=card_bg).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        checks_row = tk.Frame(opts, bg=card_bg)
        checks_row.pack(fill="x", padx=12, pady=(0, 8))

        for text, var in [
            ("PDF completo", self.save_pdf_var),
            ("JSON (necessário p/ importar)", self.save_json_var),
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

        # ==================== TAB 2: IMPORTAR PARA ORDO REALITAS ====================
        info2 = tk.Frame(tab_import, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        info2.pack(fill="x", padx=4, pady=(10, 10))
        tk.Label(
            info2,
            text=(
                "Como importar para o Ordo Realitas (ordorealitas.com):\n"
                "1. Selecione a pasta do backup do C.R.I.S. (onde estão os arquivos *_dados.json).\n"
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

        # ==================== SHARED PROGRESS & LOG ====================
        prog_frame = tk.Frame(self, bg=bg)
        prog_frame.pack(fill="x", padx=20, pady=(2, 6))
        tk.Label(prog_frame, textvariable=self.status_var, font=("Segoe UI", 10), fg="#c4b5fd", bg=bg).pack(anchor="w")
        self.progress = ttk.Progressbar(prog_frame, mode="determinate", maximum=100, value=0)
        self.progress.pack(fill="x", pady=(4, 0))

        log_frame = tk.Frame(self, bg=bg)
        log_frame.pack(fill="both", expand=True, padx=20, pady=(4, 16))
        self.log_box = scrolledtext.ScrolledText(
            log_frame,
            height=9,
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

    def _choose_export_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.output_dir_var.get(), title="Escolha onde salvar o backup")
        if chosen:
            self.output_dir_var.set(chosen)
            self.import_dir_var.set(chosen)
            self._refresh_import_count()

    def _choose_import_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.import_dir_var.get(), title="Escolha a pasta do Backup_CRIS")
        if chosen:
            self.import_dir_var.set(chosen)
            self._refresh_import_count()

    def _refresh_import_count(self) -> None:
        folder = Path(self.import_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        files = find_cris_json_files(folder)
        if files:
            self.import_count_var.set(f"Fichas encontradas prontas para importar: {len(files)}")
        else:
            self.import_count_var.set("Nenhuma ficha (*_dados.json) encontrada nesta pasta ainda.")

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
        self.start_import_btn.configure(state=state_idle)
        self.convert_only_btn.configure(state=state_idle)
        self.cancel_btn_1.configure(state=state_run)
        self.cancel_btn_2.configure(state=state_run)

    def _clear_log(self) -> None:
        self.progress["value"] = 0
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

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
            self.after(0, lambda: self._on_export_finished(result, None))
        except Exception as e:
            self._append_log(f"\nERRO: {e}")
            self.after(0, lambda: self._on_export_finished(None, str(e)))

    def _on_export_finished(self, result: dict | None, error: str | None) -> None:
        self._set_running_state(False)
        self.import_dir_var.set(str(self.last_output_dir or self.output_dir_var.get()))
        self._refresh_import_count()

        if error:
            self.status_var.set("Ocorreu um erro durante a exportação.")
            messagebox.showerror("Erro na exportação", error)
            return

        if result and result.get("exported", 0) > 0:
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
            messagebox.showinfo("Aviso", "Nenhuma ficha foi encontrada para exportar.")

    def _start_import(self, convert_only: bool = False) -> None:
        imp_dir = Path(self.import_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        files = find_cris_json_files(imp_dir)
        if not files:
            messagebox.showwarning(
                "Nenhuma ficha encontrada",
                f"Não encontrei arquivos '*_dados.json' em:\n{imp_dir}\n\nExporte suas fichas do C.R.I.S. primeiro na Aba 1 (com JSON marcado).",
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
        self.cancel_btn_2.configure(state="disabled")

    def _open_backup_folder(self) -> None:
        target = self.last_output_dir or Path(self.output_dir_var.get())
        if target.exists():
            os.startfile(str(target))


if __name__ == "__main__":
    app = ExportCrisApp()
    app.mainloop()
