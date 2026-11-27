"""Instalador visual do ChronoSnap (Windows e Linux)."""
import os
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

IS_WIN = os.name == "nt"
SRC = Path(__file__).resolve().parent.parent
BLUE, BLUE_DEEP, INK, SOFT, BG = "#0d6efd", "#0756a6", "#102a43", "#607486", "#f4f8fc"


def default_dir():
    if IS_WIN:
        return str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ChronoSnap")
    return str(Path.home() / "ChronoSnap")


def ignore(_dir, names):
    return [n for n in names if n in {"__pycache__", "downloads", "logs"} or n.endswith(".pyc")]


class Installer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ChronoSnap - Instalador")
        self.geometry("620x470")
        self.resizable(False, False)
        self.configure(bg=BG)
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("TFrame", background=BG)
        s.configure("TLabel", background=BG, foreground=INK, font=("Segoe UI", 10))
        s.configure("TCheckbutton", background=BG, foreground=INK, font=("Segoe UI", 10))
        s.configure("Title.TLabel", font=("Segoe UI", 16, "bold"), foreground=BLUE_DEEP)
        s.configure("Sub.TLabel", foreground=SOFT)
        s.configure("TButton", font=("Segoe UI", 10), padding=8)
        s.configure("Accent.TButton", background=BLUE, foreground="white")
        s.map("Accent.TButton", background=[("active", BLUE_DEEP), ("disabled", "#9ec5fe")])
        s.configure("Horizontal.TProgressbar", background=BLUE)

        self.dir_var = tk.StringVar(value=default_dir())
        self.shortcut_var = tk.BooleanVar(value=True)
        self.accept_var = tk.BooleanVar(value=False)
        self.page = None
        self.show_license()

    def show_license(self):
        p = self.clear()
        ttk.Label(p, text="Termos de licença — leia e aceite para continuar", style="Sub.TLabel").pack(anchor="w", pady=(0, 8))
        bar = ttk.Frame(p)
        bar.pack(side="bottom", fill="x")
        ttk.Button(bar, text="Cancelar", command=self.destroy).pack(side="right")
        nxt = ttk.Button(bar, text="Avançar", style="Accent.TButton", state="disabled", command=self.show_options)
        nxt.pack(side="right", padx=8)
        ttk.Checkbutton(
            p, text="Li e aceito os termos da licença", variable=self.accept_var,
            command=lambda: nxt.configure(state="normal" if self.accept_var.get() else "disabled"),
        ).pack(side="bottom", anchor="w", pady=8)
        box = ttk.Frame(p)
        box.pack(fill="both", expand=True)
        txt = tk.Text(box, wrap="word", font=("Segoe UI", 9), bg="white", fg=INK, relief="solid", bd=1)
        sb = ttk.Scrollbar(box, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        try:
            content = (SRC / "LICENSE").read_text(encoding="utf-8", errors="replace")
        except OSError:
            content = "Arquivo LICENSE não encontrado. Não é possível continuar."
            self.accept_var.set(False)
            for w in p.winfo_children():
                if isinstance(w, ttk.Checkbutton):
                    w.configure(state="disabled")
        txt.insert("1.0", content)
        txt.configure(state="disabled")
        self.accept_var.set(False)

    def clear(self):
        if self.page:
            self.page.destroy()
        self.page = ttk.Frame(self, padding=24)
        self.page.pack(fill="both", expand=True)
        ttk.Label(self.page, text="ChronoSnap", style="Title.TLabel").pack(anchor="w")
        return self.page

    def show_options(self):
        p = self.clear()
        ttk.Label(p, text="Instalação do sistema de gestão de ponto", style="Sub.TLabel").pack(anchor="w", pady=(0, 18))
        ttk.Label(p, text="Local de instalação:").pack(anchor="w")
        row = ttk.Frame(p)
        row.pack(fill="x", pady=(4, 12))
        ttk.Entry(row, textvariable=self.dir_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Procurar...", command=self.browse).pack(side="left", padx=(8, 0))
        ttk.Checkbutton(p, text="Criar atalho do Manager na área de trabalho", variable=self.shortcut_var).pack(anchor="w")
        ttk.Label(
            p,
            text="Serão instalados: arquivos do sistema, ambiente Python isolado\n"
                 "e todas as dependências (FastAPI, Uvicorn, SQLAlchemy, etc.).\n"
                 "É necessário acesso à internet.",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=18)
        bar = ttk.Frame(p)
        bar.pack(side="bottom", fill="x")
        ttk.Button(bar, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Instalar", style="Accent.TButton", command=self.start_install).pack(side="right", padx=8)

    def browse(self):
        cur = Path(self.dir_var.get())
        d = filedialog.askdirectory(initialdir=str(cur if cur.exists() else Path.home()))
        if d:
            p = Path(d)
            self.dir_var.set(str(p / "ChronoSnap") if any(p.iterdir()) and p.name != "ChronoSnap" else d)

    def start_install(self):
        raw = self.dir_var.get().strip()
        if not raw:
            return
        self.target = Path(raw).expanduser()
        if self.target.resolve() == SRC.resolve():
            messagebox.showerror("ChronoSnap", "Escolha um local diferente da pasta de origem.")
            return
        if (self.target / "server").exists() and not messagebox.askyesno(
            "ChronoSnap", "Já existe uma instalação neste local. Atualizar os arquivos (o banco de dados é preservado)?"
        ):
            return
        p = self.clear()
        self.status = ttk.Label(p, text="Preparando...", style="Sub.TLabel")
        self.status.pack(anchor="w", pady=(0, 8))
        self.progress = ttk.Progressbar(p, mode="determinate", maximum=100)
        self.progress.pack(fill="x")
        self.close_btn = ttk.Button(p, text="Aguarde...", state="disabled", command=self.destroy)
        self.close_btn.pack(side="bottom", anchor="e")
        box = ttk.Frame(p)
        box.pack(fill="both", expand=True, pady=12)
        self.log = tk.Text(box, state="disabled", font=("Consolas", 9), bg="white", fg=INK, relief="solid", bd=1)
        self.log.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", lambda: None)
        threading.Thread(target=self.run_install, daemon=True).start()

    def ui(self, text=None, pct=None, line=None):
        def apply():
            if text:
                self.status.configure(text=text)
            if pct is not None:
                self.progress.configure(value=pct)
            if line:
                self.log.configure(state="normal")
                self.log.insert("end", line if line.endswith("\n") else line + "\n")
                self.log.see("end")
                self.log.configure(state="disabled")
        self.after(0, apply)

    def run_cmd(self, cmd):
        flags = subprocess.CREATE_NO_WINDOW if IS_WIN else 0
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", creationflags=flags)
        for line in proc.stdout:
            self.ui(line=line.rstrip())
        if proc.wait() != 0:
            raise RuntimeError(f"Comando falhou: {' '.join(map(str, cmd))}")

    def run_install(self):
        try:
            t = self.target
            self.ui("Copiando arquivos...", 5, f"Destino: {t}")
            t.mkdir(parents=True, exist_ok=True)
            shutil.copytree(SRC / "server", t / "server", ignore=ignore, dirs_exist_ok=True)
            (t / "server" / "downloads").mkdir(exist_ok=True)
            (t / "server" / "logs").mkdir(exist_ok=True)
            (t / "banco").mkdir(exist_ok=True)
            shutil.copy2(SRC / "installer" / "manager.py", t / "manager.py")
            for extra in ("LICENSE", "README.md", "AUTENTICACAO.md"):
                if (SRC / extra).exists():
                    shutil.copy2(SRC / extra, t / extra)

            venv = t / ".venv"
            py = venv / ("Scripts/python.exe" if IS_WIN else "bin/python")
            if not py.exists():
                self.ui("Criando ambiente Python...", 25, "Criando ambiente virtual")
                self.run_cmd([sys.executable, "-m", "venv", str(venv)])
            self.ui("Instalando dependências...", 45)
            self.run_cmd([str(py), "-m", "pip", "install", "--upgrade", "pip"])
            self.run_cmd([str(py), "-m", "pip", "install", "-r", str(t / "server" / "requirements.txt")])

            self.ui("Criando atalhos...", 90)
            self.make_shortcuts(t, py)
            self.ui("Instalação concluída.", 100, "Concluído com sucesso.")
            self.after(0, lambda: self.finish(True))
        except Exception as exc:
            self.ui("Falha na instalação.", line=f"ERRO: {exc}")
            self.after(0, lambda: self.finish(False))

    def make_shortcuts(self, t, py):
        manager = t / "manager.py"
        if IS_WIN:
            pyw = py.with_name("pythonw.exe")
            targets = [os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")]
            if self.shortcut_var.get():
                targets.append(str(Path.home() / "Desktop"))
            for folder in targets:
                if not folder or not Path(folder).exists():
                    continue
                lnk = Path(folder) / "ChronoSnap Manager.lnk"
                ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
                      "$s.TargetPath='%s';$s.Arguments='\"%s\"';$s.WorkingDirectory='%s';$s.Save()"
                      % (lnk, pyw, manager, t))
                subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            launcher = t / "chronosnap-manager.sh"
            launcher.write_text(f'#!/bin/sh\ncd "{t}"\nexec "{py}" "{manager}"\n', encoding="utf-8")
            launcher.chmod(0o755)
            entry = ("[Desktop Entry]\nType=Application\nName=ChronoSnap Manager\n"
                     f"Exec=\"{launcher}\"\nPath={t}\nTerminal=false\nCategories=Utility;\n")
            apps = Path.home() / ".local" / "share" / "applications"
            apps.mkdir(parents=True, exist_ok=True)
            (apps / "chronosnap-manager.desktop").write_text(entry, encoding="utf-8")
            if self.shortcut_var.get():
                desk = Path.home() / "Desktop"
                if desk.exists():
                    f = desk / "chronosnap-manager.desktop"
                    f.write_text(entry, encoding="utf-8")
                    f.chmod(0o755)

    def finish(self, ok):
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.close_btn.configure(text="Fechar", state="normal")
        if ok and messagebox.askyesno("ChronoSnap", "Instalação concluída. Abrir o Manager agora?"):
            py = self.target / ".venv" / ("Scripts/pythonw.exe" if IS_WIN else "bin/python")
            subprocess.Popen([str(py), str(self.target / "manager.py")], cwd=self.target)
            self.destroy()
        elif not ok:
            messagebox.showerror("ChronoSnap", "A instalação falhou. Verifique o log.")


if __name__ == "__main__":
    Installer().mainloop()
