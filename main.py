import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from scraper import run_export


class ExportCrisApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Export-CRIS — Backup Automático de Fichas")
        self.geometry("680x560")
        self.minsize(620, 500)
        self.configure(bg="#13141f")

        self.stop_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self.last_output_dir: Path | None = None

        default_dir = Path.home() / "Documents" / "Backup_CRIS"
        self.output_dir_var = tk.StringVar(value=str(default_dir))
        self.save_pdf_var = tk.BooleanVar(value=True)
        self.save_json_var = tk.BooleanVar(value=True)
        self.save_html_var = tk.BooleanVar(value=True)
        self.save_img_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Pronto para começar.")

        self._build_ui()

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TProgressbar", troughcolor="#222436", background="#7c3aed", thickness=14)

        bg = "#13141f"
        card_bg = "#1c1e2e"
        fg = "#f3f4f6"
        muted = "#9ca3af"
        accent = "#7c3aed"

        # Header
        header = tk.Frame(self, bg=bg)
        header.pack(fill="x", padx=20, pady=(18, 10))
        tk.Label(
            header,
            text="Export-CRIS — Backup de Fichas",
            font=("Segoe UI", 17, "bold"),
            fg="#ffffff",
            bg=bg,
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Salve todas as suas fichas do C.R.I.S. (Ordem Paranormal) automaticamente no seu PC.",
            font=("Segoe UI", 10),
            fg=muted,
            bg=bg,
        ).pack(anchor="w", pady=(2, 0))

        # Instructions box
        info = tk.Frame(self, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        info.pack(fill="x", padx=20, pady=(0, 12))
        tk.Label(
            info,
            text=(
                "Como funciona:\n"
                "1. Escolha a pasta onde salvar e clique em \"Iniciar Exportação\".\n"
                "2. Uma janela do navegador vai abrir no C.R.I.S. — faça login na sua conta normalmente.\n"
                "3. Assim que suas fichas aparecerem, o programa baixa tudo sozinho!"
            ),
            font=("Segoe UI", 10),
            fg="#e5e7eb",
            bg=card_bg,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=12, pady=10)

        # Destination folder
        dest_frame = tk.Frame(self, bg=bg)
        dest_frame.pack(fill="x", padx=20, pady=(0, 10))
        tk.Label(dest_frame, text="Salvar backup em:", font=("Segoe UI", 10, "bold"), fg=fg, bg=bg).pack(anchor="w")
        row = tk.Frame(dest_frame, bg=bg)
        row.pack(fill="x", pady=(4, 0))
        tk.Entry(
            row,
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
            row,
            text="Escolher pasta...",
            command=self._choose_folder,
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

        # Options checkboxes
        opts = tk.Frame(self, bg=card_bg, highlightbackground="#2d3047", highlightthickness=1)
        opts.pack(fill="x", padx=20, pady=(0, 12))
        tk.Label(opts, text="O que salvar de cada ficha:", font=("Segoe UI", 10, "bold"), fg=fg, bg=card_bg).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        checks_row = tk.Frame(opts, bg=card_bg)
        checks_row.pack(fill="x", padx=12, pady=(0, 8))

        for text, var in [
            ("PDF completo", self.save_pdf_var),
            ("JSON (dados brutos)", self.save_json_var),
            ("HTML (navegador)", self.save_html_var),
            ("Imagens / Retratos", self.save_img_var),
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
            ).pack(side="left", padx=(0, 14))

        # Action buttons
        btns = tk.Frame(self, bg=bg)
        btns.pack(fill="x", padx=20, pady=(0, 10))
        self.start_btn = tk.Button(
            btns,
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
        self.start_btn.pack(side="left")

        self.cancel_btn = tk.Button(
            btns,
            text="Cancelar",
            command=self._cancel_export,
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
        self.cancel_btn.pack(side="left", padx=(10, 0))

        self.open_folder_btn = tk.Button(
            btns,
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

        # Progress bar + status
        prog_frame = tk.Frame(self, bg=bg)
        prog_frame.pack(fill="x", padx=20, pady=(0, 6))
        tk.Label(prog_frame, textvariable=self.status_var, font=("Segoe UI", 10), fg="#c4b5fd", bg=bg).pack(anchor="w")
        self.progress = ttk.Progressbar(prog_frame, mode="determinate", maximum=100, value=0)
        self.progress.pack(fill="x", pady=(4, 0))

        # Log area
        log_frame = tk.Frame(self, bg=bg)
        log_frame.pack(fill="both", expand=True, padx=20, pady=(4, 16))
        self.log_box = scrolledtext.ScrolledText(
            log_frame,
            height=10,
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

    def _choose_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.output_dir_var.get(), title="Escolha onde salvar o backup")
        if chosen:
            self.output_dir_var.set(chosen)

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

    def _start_export(self) -> None:
        if not any([self.save_pdf_var.get(), self.save_json_var.get(), self.save_html_var.get(), self.save_img_var.get()]):
            messagebox.showwarning("Nenhuma opção marcada", "Marque pelo menos um formato para exportar.")
            return

        out_dir = Path(self.output_dir_var.get().strip() or (Path.home() / "Documents" / "Backup_CRIS"))
        self.last_output_dir = out_dir
        self.stop_event.clear()

        self.start_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.open_folder_btn.configure(state="disabled")
        self.progress["value"] = 0

        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

        self.worker_thread = threading.Thread(
            target=self._run_worker,
            args=(out_dir,),
            daemon=True,
        )
        self.worker_thread.start()

    def _run_worker(self, out_dir: Path) -> None:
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
            self.after(0, lambda: self._on_finished(result, None))
        except Exception as e:
            self._append_log(f"\nERRO: {e}")
            self.after(0, lambda: self._on_finished(None, str(e)))

    def _on_finished(self, result: dict | None, error: str | None) -> None:
        self.start_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")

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

    def _cancel_export(self) -> None:
        self.stop_event.set()
        self.status_var.set("Cancelando...")
        self.cancel_btn.configure(state="disabled")

    def _open_backup_folder(self) -> None:
        target = self.last_output_dir or Path(self.output_dir_var.get())
        if target.exists():
            os.startfile(str(target))


if __name__ == "__main__":
    app = ExportCrisApp()
    app.mainloop()
