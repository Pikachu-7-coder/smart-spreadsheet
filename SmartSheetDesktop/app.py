"""SmartSheet Desktop — a standalone spreadsheet with AI and web research."""

import csv
import json
import os
import queue
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import ai
from engine import Sheet, index_to_column

HERE = os.path.dirname(os.path.abspath(__file__))

LIGHT = {
    "app": "#F8FAFC", "surface": "#FFFFFF", "muted": "#F1F5F9", "hover": "#E2E8F0",
    "border": "#CBD5E1", "border_subtle": "#E2E8F0", "text": "#0F172A",
    "text2": "#475569", "muted_text": "#94A3B8", "emerald": "#059669",
    "emerald_soft": "#ECFDF5", "indigo": "#4F46E5", "indigo_soft": "#EEF2FF",
    "indigo_border": "#C7D2FE", "amber": "#D97706", "amber_soft": "#FFFBEB",
}

DARK = {
    "app": "#0B1120", "surface": "#111827", "muted": "#1E293B", "hover": "#334155",
    "border": "#334155", "border_subtle": "#1E293B", "text": "#F8FAFC",
    "text2": "#94A3B8", "muted_text": "#64748B", "emerald": "#10B981",
    "emerald_soft": "#1E293B", "indigo": "#818CF8", "indigo_soft": "#1E293B",
    "indigo_border": "#3A4250", "amber": "#F59E0B", "amber_soft": "#1E293B",
}


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("SmartSheet Desktop — AI Spreadsheet & Automation Engine")
        self.root.geometry("1450x880")
        self.theme = dict(LIGHT)
        self.dark = False
        self.sheet = Sheet()
        self.min_rows = 12
        self.min_cols = 6
        self.rows = self.min_rows
        self.cols = self.min_cols
        self.cells = {}
        self.headers = []
        self.categories = []
        self.active_category = "All"
        self.status_var = tk.StringVar(value="Ready")
        self.cell_var = tk.StringVar(value="A1")
        self.formula_var = tk.StringVar(value="")
        self.jobs = queue.Queue()
        self.busy = False
        self.sheet_states = {}
        self.current_sheet = "✦ Enriched_Data"
        self.build_ui()
        self.refresh_grid()
        self.after_poll()

    def build_ui(self):
        s = self.theme
        menubar = tk.Menu(self.root)
        self.root.config(menu=menubar)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="New", command=self.new_sheet)
        file_menu.add_command(label="Open…", command=self.open_file)
        file_menu.add_command(label="Save…", command=self.save_file)
        file_menu.add_separator()
        file_menu.add_command(label="Import CSV…", command=self.import_csv)
        file_menu.add_command(label="Export CSV…", command=self.export_csv)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.quit)
        menubar.add_cascade(label="File", menu=file_menu)
        tools_menu = tk.Menu(menubar, tearoff=0)
        tools_menu.add_command(label="Auto columns", command=self.auto_columns)
        tools_menu.add_command(label="AI enrich rows", command=self.enrich)
        tools_menu.add_command(label="Fill sheet automatically", command=self.auto_fill_sheet)
        tools_menu.add_command(label="AI fill selected cell", command=self.fill_cell_ai)
        tools_menu.add_separator()
        tools_menu.add_command(label="Settings…", command=self.open_settings)
        tools_menu.add_command(label="Recalc (F5)", command=self.recalculate)
        tools_menu.add_command(label="Refresh AI cells", command=self.refresh_ai_cells)
        tools_menu.add_command(label="Clear AI cache", command=self.clear_ai_cache)
        menubar.add_cascade(label="Tools", menu=tools_menu)

        header = tk.Frame(self.root, bg=s["surface"], height=44)
        header.pack(fill="x")
        tk.Label(header, text="S", width=3, bg=s["indigo"], fg="white",
                 font=("Segoe UI", 12, "bold")).pack(side="left", padx=10, pady=7)
        self.workbook_var = tk.StringVar(value="SmartSheetDesktop — AI Workflow Sheet")
        tk.Entry(header, textvariable=self.workbook_var, bd=0, bg=s["surface"],
                 fg=s["text"], font=("Segoe UI", 13, "bold"), width=40).pack(side="left")
        self.status_pill = tk.Label(header, textvariable=self.status_var,
                                    bg=s["emerald_soft"], fg=s["emerald"],
                                    font=("Segoe UI", 10, "bold"), padx=10, pady=3)
        self.status_pill.pack(side="left", padx=10)
        self.model_var = tk.StringVar(value="Groq • openai/gpt-oss-120b")
        ttk.Combobox(header, textvariable=self.model_var, state="readonly", width=26,
                     values=["Groq • openai/gpt-oss-120b", "Groq • llama-3.3-70b",
                             "Local • Ollama", "Custom OpenAI-compatible"]).pack(side="left", padx=4)
        tk.Button(header, text="+ Row", command=self.add_row, bg=s["surface"],
                  fg=s["text"], relief="flat").pack(side="left", padx=3)
        tk.Button(header, text="▶ Run Cell", command=self.run_cell, bg=s["emerald"],
                  fg="white", relief="flat", padx=8).pack(side="left", padx=3)
        tk.Button(header, text="✦ AI Co-Pilot", command=self.toggle_sidebar, bg=s["indigo"],
                  fg="white", relief="flat", padx=8).pack(side="left", padx=3)
        tk.Button(header, text="⚙", command=self.open_settings, bg=s["surface"],
                  fg=s["text"], relief="flat").pack(side="left", padx=3)

        ribbon = tk.Frame(self.root, bg=s["app"], height=36)
        ribbon.pack(fill="x")
        tk.Button(ribbon, text="◐", command=self.toggle_theme, bg=s["app"],
                  fg=s["text2"], relief="flat", width=3).pack(side="left", padx=3)
        tk.Button(ribbon, text="⤓", command=self.export_csv, bg=s["app"],
                  fg=s["text2"], relief="flat", width=3).pack(side="left", padx=3)
        tk.Label(ribbon, text="Insert AI Formula:", bg=s["app"], fg=s["text2"]).pack(side="left", padx=6)
        chips = [
            ("=ASK()", '=ASK(A2,"Summarize in 6 words")'),
            ("=RESEARCH()", '=RESEARCH(A2,"Latest news")'),
            ("=SEARCH()", '=SEARCH(A2,"Recent web results")'),
            ("=ENRICH()", '=ENRICH(A2,"category, key facts")'),
        ]
        for label, formula in chips:
            tk.Button(ribbon, text=label, command=lambda f=formula: self.apply_preset(f),
                      bg=s["indigo_soft"], fg=s["indigo"], relief="flat",
                      font=("Consolas", 9, "bold"), padx=6).pack(side="left", padx=2)
        tk.Label(ribbon, text="Task:", bg=s["app"], fg=s["text2"]).pack(side="left", padx=(12, 3))
        cfg = ai.load_config()
        self.prompt_var = tk.StringVar(value=cfg.get("task", ""))
        tk.Entry(ribbon, textvariable=self.prompt_var, bg=s["surface"], fg=s["text"],
                 relief="flat", width=34).pack(side="left", padx=2)
        tk.Label(ribbon, text="Category by:", bg=s["app"], fg=s["text2"]).pack(side="left", padx=(8, 3))
        self.category_var = tk.StringVar(value=cfg.get("category_rule", ""))
        tk.Entry(ribbon, textvariable=self.category_var, bg=s["surface"], fg=s["text"],
                 relief="flat", width=22).pack(side="left", padx=2)
        tk.Button(ribbon, text="Fill sheet", command=self.auto_fill_sheet, bg=s["emerald"],
                  fg="white", relief="flat", padx=8).pack(side="left", padx=4)
        self.auto_var = tk.BooleanVar(value=True)

        fbar = tk.Frame(self.root, bg=s["surface"], height=36)
        fbar.pack(fill="x")
        tk.Entry(fbar, textvariable=self.cell_var, width=8, bg=s["muted"], fg=s["text2"],
                 relief="flat", justify="center", font=("Consolas", 10, "bold")).pack(side="left", padx=9)
        tk.Label(fbar, text="fx", bg=s["surface"], fg=s["indigo"],
                 font=("Georgia", 13, "italic", "bold")).pack(side="left")
        tk.Entry(fbar, textvariable=self.formula_var, bg=s["surface"], fg=s["text"],
                 relief="flat", font=("Consolas", 11)).pack(side="left", fill="x", expand=True, padx=6)
        self.progress = ttk.Progressbar(fbar, mode="indeterminate", length=90)
        self.progress.pack(side="right", padx=6)
        tk.Label(fbar, textvariable=self.status_var, bg=s["surface"], fg=s["muted_text"],
                 width=28, anchor="e").pack(side="right", padx=4)

        workspace = tk.PanedWindow(self.root, orient="horizontal", bg=s["app"])
        workspace.pack(fill="both", expand=True, padx=8, pady=6)

        sheet_frame = tk.Frame(workspace, bg=s["surface"])
        workspace.add(sheet_frame, stretch="always")

        self.header_canvas = tk.Canvas(sheet_frame, height=28, highlightthickness=0,
                                       background=s["indigo"])
        self.header_canvas.pack(fill="x")
        self.header_frame = tk.Frame(self.header_canvas, bg=s["indigo"])
        self.header_canvas.create_window((0, 0), window=self.header_frame, anchor="nw")
        self.header_frame.bind("<Configure>", lambda e: self.header_canvas.configure(
            scrollregion=self.header_canvas.bbox("all")))

        self.canvas = tk.Canvas(sheet_frame, background=s["surface"], highlightthickness=0)
        scroll_y = ttk.Scrollbar(sheet_frame, orient="vertical", command=self.canvas.yview)
        scroll_x = ttk.Scrollbar(sheet_frame, orient="horizontal", command=self.scroll_both)

        def set_scroll(*args):
            scroll_x.set(*args)
            self.header_canvas.xview_moveto(float(args[0]))

        self.canvas.configure(yscrollcommand=scroll_y.set, xscrollcommand=set_scroll)
        scroll_y.pack(side="right", fill="y")
        scroll_x.pack(side="bottom", fill="x")
        self.canvas.pack(fill="both", expand=True)
        self.grid_frame = tk.Frame(self.canvas, bg=s["surface"])
        self.canvas.create_window((0, 0), window=self.grid_frame, anchor="nw")
        self.grid_frame.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))

        self.sidebar = tk.Frame(workspace, width=350, bg=s["app"])
        workspace.add(self.sidebar, stretch="never")
        self.notebook = ttk.Notebook(self.sidebar)
        self.notebook.pack(fill="both", expand=True, padx=6, pady=4)

        copilot = tk.Frame(self.notebook, bg=s["app"])
        tk.Label(copilot, text="Prompt Selected Cell", bg=s["app"], fg=s["text2"],
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=(10, 4))
        tk.Label(copilot, text="POST /api/ask · uses web", bg=s["app"],
                 fg=s["indigo"]).pack(anchor="w", padx=10)
        self.ask_box = tk.Text(copilot, height=5, wrap="word", bg=s["surface"],
                               fg=s["text"], relief="flat")
        self.ask_box.pack(fill="x", padx=10, pady=6)
        self.ask_box.bind("<Control-Return>", lambda event: self.ask())
        tk.Button(copilot, text="✦ Run on selected cell", command=self.ask,
                  bg=s["indigo"], fg="white", relief="flat").pack(fill="x", padx=10)
        tk.Label(copilot, text="Filled rows preview", bg=s["app"], fg=s["text2"],
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=(12, 4))
        self.answer = tk.Text(copilot, height=10, wrap="word", bg=s["muted"],
                              fg=s["text2"], relief="flat")
        self.answer.pack(fill="both", expand=True, padx=10)
        self.inspector_var = tk.StringVar(value="Select a cell to inspect its formula.")
        tk.Label(copilot, textvariable=self.inspector_var, bg=s["muted"], fg=s["text2"],
                 wraplength=320, justify="left").pack(fill="x", padx=10, pady=8)
        tk.Label(copilot, text="Categories", bg=s["app"], fg=s["text2"],
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10)
        self.cat_list = tk.Listbox(copilot, height=4, bg=s["surface"], fg=s["text"],
                                   relief="flat")
        self.cat_list.pack(fill="x", padx=10, pady=6)
        self.cat_list.bind("<<ListboxSelect>>", self.on_category)
        self.notebook.add(copilot, text="✦ AI Co-Pilot")

        dag = tk.Frame(self.notebook, bg=s["app"])
        tk.Label(dag, text="Reactive Dependency Graph", bg=s["app"], fg=s["text2"],
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=10, pady=(12, 8))
        steps = [
            ("1. Base Data (Item / Category)", "Clean", s["emerald_soft"]),
            ("2. =ASK() / =RESEARCH() → AI cells", "Cached", s["indigo_soft"]),
            ("3. Fill sheet → atomic rows", "Reactive", s["indigo_soft"]),
            ("4. Category tabs → filtered view", "Live", s["emerald_soft"]),
        ]
        for text, tag, color in steps:
            box = tk.Frame(dag, bg=color)
            box.pack(fill="x", padx=10, pady=3)
            tk.Label(box, text=text, bg=color, fg=s["text"], font=("Consolas", 10)).pack(
                side="left", padx=8, pady=6)
            tk.Label(box, text=tag, bg=color, fg=s["indigo"],
                     font=("Segoe UI", 9, "bold")).pack(side="right", padx=8)
            tk.Label(dag, text="↓ triggers", bg=s["app"], fg=s["muted_text"]).pack()
        self.notebook.add(dag, text="☍ Dependency DAG")

        footer = tk.Frame(self.root, bg=s["surface"], height=32)
        footer.pack(fill="x")
        self.sheet_tabs = {}
        for name in ("✦ Enriched_Data", "📥 Raw_Inbox", "⚙ Control_Config"):
            button = tk.Label(footer, text=name, bg=s["surface"], fg=s["text2"],
                              padx=14, cursor="hand2")
            button.pack(side="left", fill="y")
            button.bind("<Button-1>", lambda event, tab=name: self.switch_sheet(tab))
            self.sheet_tabs[name] = button
        self.set_active_tab("✦ Enriched_Data")
        self.telemetry_var = tk.StringVar(value="⚡ Workers: Idle · Engine: engine.js · API: localhost:8766")
        tk.Label(footer, textvariable=self.telemetry_var, bg=s["surface"],
                 fg=s["muted_text"], font=("Consolas", 10)).pack(side="right", padx=10)

        self.root.bind("<F5>", lambda event: self.recalculate())
        self.root.bind("<Control-Return>", lambda event: self.ask())
        self.root.bind("<Control-s>", lambda event: self.save_file())
        self.root.bind("<Control-o>", lambda event: self.open_file())
        self.root.bind("<Control-n>", lambda event: self.new_sheet())
        self.root.bind("<Control-r>", lambda event: self.refresh_ai_cells())

    def run_cell(self):
        raw = self.formula_var.get().strip()
        if not raw:
            return
        match = re.match(r"^([A-Za-z]{1,3})([0-9]+)$", self.cell_var.get())
        if not match:
            return
        name = match.group(1).upper()
        col = 0
        for char in name:
            col = col * 26 + ord(char) - 64
        col -= 1
        row = int(match.group(2)) - 1
        if re.match(r"^=(ASK|AI|AIWEB|RESEARCH|SEARCH|ENRICH|WEB)\s*\(", raw, re.I):
            self.sheet.set(row, col, raw)
            self.resolve_ai_cell(row, col)
            self.update_cell(row, col)
            self.inspector_var.set("Executed: " + raw[:160])
            self.telemetry_var.set("⚡ Workers: 1 active → completed")
        else:
            self.sheet.set(row, col, raw)
            self.update_cell(row, col)
            self.inspector_var.set("Value written: " + raw[:160])
        self.persist()

    def apply_preset(self, formula):
        self.formula_var.set(formula)
        self.inspector_var.set("Preset loaded: " + formula)

    def toggle_theme(self):
        self.dark = not self.dark
        self.theme = dict(DARK if self.dark else LIGHT)
        self.root.configure(bg=self.theme["app"])
        style = ttk.Style()
        style.configure("TFrame", background=self.theme["app"])
        style.configure("TLabel", background=self.theme["app"], foreground=self.theme["text"])
        self.header_canvas.configure(background=self.theme["indigo"])
        self.header_frame.configure(bg=self.theme["indigo"])
        self.canvas.configure(background=self.theme["surface"])
        self.grid_frame.configure(bg=self.theme["surface"])
        self.sidebar.configure(bg=self.theme["app"])
        self.refresh_grid()

    def toggle_sidebar(self):
        if self.sidebar.winfo_width() <= 1:
            self.sidebar.configure(width=350)
        else:
            self.sidebar.configure(width=0)

    def switch_sheet(self, name):
        if name == self.current_sheet:
            return
        self.sheet_states[self.current_sheet] = {
            "sheet": self.sheet, "headers": list(self.headers),
            "categories": list(self.categories), "active": self.active_category,
            "rows": self.rows, "cols": self.cols,
            "min_rows": self.min_rows, "min_cols": self.min_cols,
        }
        state = self.sheet_states.get(name)
        if state is None:
            state = {
                "sheet": Sheet(), "headers": [], "categories": [], "active": "All",
                "rows": 12, "cols": 6, "min_rows": 12, "min_cols": 6,
            }
            self.sheet_states[name] = state
        self.sheet = state["sheet"]
        self.headers = list(state["headers"])
        self.categories = list(state["categories"])
        self.active_category = state["active"]
        self.rows, self.cols = state["rows"], state["cols"]
        self.min_rows, self.min_cols = state["min_rows"], state["min_cols"]
        self.current_sheet = name
        self.set_active_tab(name)
        self.refresh_grid()
        self.status_var.set("Sheet: " + name)
        self.telemetry_var.set("⚡ Workers: Idle · Sheet: " + name)

    def set_active_tab(self, name):
        for key, label in self.sheet_tabs.items():
            active = key == name
            label.configure(bg=self.theme["emerald_soft"] if active else self.theme["surface"],
                            fg=self.theme["emerald"] if active else self.theme["text2"],
                            font=("Segoe UI", 10, "bold" if active else "normal"))

    def scroll_both(self, *args):
        self.canvas.xview(*args)
        self.header_canvas.xview(*args)

    def edit_header(self, col):
        current = self.sheet.raw(0, col)
        value = simpledialog.askstring("Column header", "Header name:",
                                       initialvalue=current, parent=self.root)
        if value is not None:
            self.sheet.set(0, col, value[:60])
            if col == self.category_column():
                self.categories = []
            self.refresh_grid()

    def sync_dimensions(self):
        used_rows, used_cols = self.sheet.bounds()
        self.rows = max(self.min_rows, used_rows + 3)
        self.cols = max(self.min_cols, used_cols + 2)

    def column_widths(self):
        widths = []
        for col in range(self.cols):
            longest = len(self.sheet.raw(0, col))
            for row in range(min(self.rows, 80)):
                text = self.sheet.display(row, col).replace("\n", " ")
                if len(text) > longest:
                    longest = len(text)
            widths.append(max(12, min(58, longest + 2)))
        return widths

    def refresh_grid(self):
        self.sync_dimensions()
        widths = self.column_widths()
        for widget in self.grid_frame.winfo_children():
            widget.destroy()
        for widget in self.header_frame.winfo_children():
            widget.destroy()
        self.cells = {}
        s = self.theme
        tk.Label(self.header_frame, text="#", width=5, bg=s["indigo"], fg="white",
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="nsew")
        for c in range(self.cols):
            title = self.sheet.raw(0, c).strip()
            text = "%s · %s" % (index_to_column(c), title) if title else index_to_column(c)
            label = tk.Label(self.header_frame, text=text, width=widths[c], bg=s["indigo"],
                             fg="white", font=("Segoe UI", 9, "bold"), cursor="hand2")
            label.grid(row=0, column=c + 1, sticky="nsew")
            label.bind("<Double-1>", lambda e, c=c: self.edit_header(c))

        cat_col = self.category_column()
        item_col = self.item_column()
        for r in range(1, self.rows):
            grid_row = r - 1
            tk.Label(self.grid_frame, text=str(r + 1), width=5, bg=s["muted"],
                     fg=s["text2"], font=("Segoe UI", 9, "bold"),
                     relief="flat").grid(row=grid_row, column=0, sticky="nsew")
            for c in range(self.cols):
                width = widths[c]
                background = s["muted"] if r % 2 == 0 else s["surface"]
                foreground = s["indigo"] if c == cat_col else s["text"]
                font = ("Segoe UI", 9, "bold") if c == item_col or c == cat_col else ("Segoe UI", 9)
                entry = tk.Entry(self.grid_frame, width=width, relief="flat", bd=1,
                                 bg=background, fg=foreground, font=font,
                                 insertbackground=s["text"])
                value = self.sheet.display(r, c).replace("\n", " • ")
                if self.active_category != "All" and self.sheet.display(
                        r, cat_col) != self.active_category:
                    value = ""
                entry.insert(0, value)
                entry.grid(row=grid_row, column=c + 1, sticky="nsew")
                entry.bind("<FocusIn>", lambda e, r=r, c=c: self.show_raw(e, r, c))
                entry.bind("<FocusOut>", lambda e, r=r, c=c: self.commit_entry(e, r, c))
                entry.bind("<Return>", lambda e, r=r, c=c: self.commit_and_move(e, r, c))
                self.cells[(r, c)] = entry
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.header_canvas.configure(scrollregion=self.header_canvas.bbox("all"))
        self.refresh_categories()

    def category_column(self):
        for c in range(self.cols):
            if re.search("categor", self.sheet.raw(0, c), re.I):
                return c
        return 1

    def refresh_categories(self):
        names = ["All"]
        if self.categories:
            for item in self.categories:
                if item.get("name") not in names:
                    names.append(item.get("name"))
        else:
            col = self.category_column()
            for r in range(1, self.rows):
                name = self.sheet.display(r, col)
                if name and name not in names:
                    names.append(name)
        if self.active_category not in names:
            self.active_category = "All"
        self.cat_list.delete(0, "end")
        for name in names:
            self.cat_list.insert("end", name)

    def on_category(self, event):
        selection = self.cat_list.curselection()
        if selection:
            self.active_category = self.cat_list.get(selection[0])
            self.refresh_grid()

    def show_raw(self, event, row, col):
        entry = event.widget
        entry.delete(0, "end")
        entry.insert(0, self.sheet.raw(row, col).replace("\n", " • "))
        address = "%s%d" % (index_to_column(col), row + 1)
        self.cell_var.set(address)
        self.formula_var.set(self.sheet.raw(row, col))
        self.inspector_var.set("Cell: %s\nFormula: %s\nModel: %s" % (
            address, self.sheet.raw(row, col)[:180], self.model_var.get()))
        self.telemetry_var.set("⚡ Workers: Idle · Selected: " + address)

    def commit_entry(self, event, row, col):
        value = event.widget.get()
        if value != self.sheet.raw(row, col).replace("\n", " • "):
            self.sheet.set(row, col, value)
            if re.match(r"^=(AIWEB|AI|ASK|RESEARCH|SEARCH|ENRICH|WEB)\s*\(", value.strip(), re.I):
                self.resolve_ai_cell(row, col)
            elif col == 0 and row > 0 and value.strip() and self.auto_var.get():
                self.auto_fill_row(row)
        event.widget.delete(0, "end")
        event.widget.insert(0, self.sheet.display(row, col))

    def commit_and_move(self, event, row, col):
        self.commit_entry(event, row, col)
        target = self.cells.get((min(row + 1, self.rows - 1), col))
        if target:
            target.focus_set()
        return "break"

    def commit_formula(self, event):
        match = re.match(r"^([A-Za-z]{1,3})([0-9]+)$", self.cell_var.get())
        if not match:
            return
        col = 0
        for char in match.group(1).upper():
            col = col * 26 + ord(char) - 64
        col -= 1
        row = int(match.group(2)) - 1
        value = self.formula_var.get()
        if value != self.sheet.raw(row, col).replace("\n", " • "):
            self.sheet.set(row, col, value)
            if re.match(r"^=(AIWEB|AI|ASK|RESEARCH|SEARCH|ENRICH|WEB)\s*\(", value.strip(), re.I):
                self.resolve_ai_cell(row, col)
            self.refresh_grid()

    def resolve_ai_cell(self, row, col):
        raw = self.sheet.raw(row, col).strip()
        match = re.match(r'^=(AIWEB|AI|ASK|RESEARCH|SEARCH|ENRICH|WEB)\s*\((.*)\)\s*$',
                         raw, re.I | re.S)
        if not match:
            return
        kind, text = match.group(1).upper(), match.group(2).strip()
        if text.startswith('"') and text.endswith('"'):
            text = text[1:-1].replace('""', '"')

        def expand(ref):
            letters, number = ref.group(1).upper(), int(ref.group(2))
            col = 0
            for char in letters:
                col = col * 26 + ord(char) - 64
            return self.sheet.display(number - 1, col - 1) or ref.group(0)

        text = re.sub(r"\b([A-Za-z]{1,3})([0-9]+)\b", expand, text)
        parts = [part.strip().strip('"') for part in text.split(",")]
        if len(parts) > 1:
            text = "%s — %s" % (parts[0], ", ".join(parts[1:]))
        try:
            cfg = ai.load_config()
            if kind in ("WEB", "SEARCH"):
                results = ai.web_search(text, cfg)
                answer = "\n".join("%s — %s" % (i["title"], i["url"]) for i in results[:3]) or "No web results"
            else:
                sources = ai.web_search(text, cfg) if kind not in ("AI",) else None
                answer = ai.answer_question(text, cfg, sources)
            self.sheet.set_dynamic(row, col, answer)
        except Exception as exc:
            self.sheet.set_dynamic(row, col, "Error: " + str(exc)[:160])

    def refresh_ai_cells(self):
        count = 0
        for row in range(self.rows):
            for col in range(self.cols):
                if re.match(r"^=(AIWEB|AI|ASK|RESEARCH|SEARCH|ENRICH|WEB)\s*\(", self.sheet.raw(row, col).strip(), re.I):
                    self.resolve_ai_cell(row, col)
                    count += 1
        self.refresh_grid()
        self.status_var.set("Refreshed %d AI cells" % count)

    def clear_ai_cache(self):
        ai.clear_cache()
        self.status_var.set("AI cache cleared")

    def update_cell(self, row, col):
        entry = self.cells.get((row, col))
        if entry is None:
            return
        entry.delete(0, "end")
        entry.insert(0, self.sheet.display(row, col).replace("\n", " • "))
        self.refresh_categories()

    def recalculate(self):
        self.sheet.recalc()
        self.refresh_grid()
        self.status_var.set("Recalculated")

    def add_row(self):
        self.min_rows += 1
        self.refresh_grid()

    def add_column(self):
        self.min_cols += 1
        self.refresh_grid()

    def clear_row(self):
        match = re.match(r"^([A-Za-z]{1,3})([0-9]+)$", self.cell_var.get())
        if not match:
            return
        row = int(match.group(2)) - 1
        for col in range(self.cols):
            self.sheet.set(row, col, "")
        self.refresh_grid()

    def clear_column(self):
        match = re.match(r"^([A-Za-z]{1,3})([0-9]+)$", self.cell_var.get())
        if not match:
            return
        name = match.group(1).upper()
        col = 0
        for char in name:
            col = col * 26 + ord(char) - 64
        col -= 1
        for row in range(self.rows):
            self.sheet.set(row, col, "")
        self.refresh_grid()

    def item_column(self):
        for col, header in enumerate(self.headers):
            if re.search("item|record|name", header, re.I):
                return col
        return 0

    def records_from_sheet(self):
        col = self.item_column()
        return [self.sheet.raw(r, col).strip() for r in range(1, 2000)
                if self.sheet.raw(r, col).strip()]

    def write_headers(self, headers):
        self.headers = ai.ensure_category(list(headers))
        for index, header in enumerate(self.headers):
            self.sheet.set(0, index, header)
        self.sheet.set(0, len(self.headers), "Sources")
        self.cols = max(self.cols, len(self.headers) + 2)

    def clear_records(self):
        for row in range(1, 2000):
            self.sheet.set(row, 0, "")
        self.refresh_grid()
        self.status_var.set("Records cleared")

    def run_background(self, task, payload=None):
        if self.busy:
            self.status_var.set("Busy — previous task still running")
            return
        self.busy = True
        self.status_var.set("Working…")
        self.progress.start(12)

        def worker():
            try:
                result = task(payload or {})
                self.jobs.put(("done", result))
            except Exception as exc:
                self.jobs.put(("error", str(exc)[:400]))

        threading.Thread(target=worker, daemon=True).start()

    def after_poll(self):
        try:
            kind, value = self.jobs.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            self.progress.stop()
            if kind == "error":
                self.status_var.set("Error")
                messagebox.showerror("SmartSheet", value)
            else:
                self.handle_result(value)
        self.root.after(200, self.after_poll)

    def handle_result(self, result):
        kind = result.get("kind")
        if kind == "headers":
            self.write_headers(result["headers"])
            self.refresh_grid()
            self.status_var.set("Columns ready")
        elif kind == "enrich":
            if result.get("headers"):
                self.write_headers(result["headers"])
            self.write_results(result["results"], result.get("categories", []),
                               result.get("start_row", 1))
            if result.get("preview"):
                self.answer.delete("1.0", "end")
                self.answer.insert("end", result["preview"])
            self.status_var.set("Filled %d rows" % len(result["results"]))
        elif kind == "cell":
            self.sheet.set_dynamic(result["row"], result["col"], result["text"])
            self.update_cell(result["row"], result["col"])
            self.status_var.set("Cell filled by AI")
        elif kind == "ask":
            self.answer.delete("1.0", "end")
            self.answer.insert("end", result["text"])
            self.sheet.set_dynamic(result["row"], result["col"], result["text"])
            self.update_cell(result["row"], result["col"])
            self.status_var.set("Answer filled into %s%d" % (
                index_to_column(result["col"]), result["row"] + 1))

    def auto_columns(self):
        records = self.records_from_sheet()
        if not records:
            messagebox.showinfo("Records", "Load rows into column A first.")
            return
        cfg = ai.load_config()
        task = self.prompt_var.get() or cfg.get("task", "")
        self.run_background(lambda p: {"kind": "headers",
                                       "headers": ai.generate_headers(
                                           records, task, cfg, self.category_var.get())})

    def enrich(self):
        records = self.records_from_sheet()
        if not records:
            messagebox.showinfo("Records", "Load rows into column A first.")
            return
        if not self.headers:
            self.write_headers(["Category", "Item", "Field", "Value", "Source"])
        cfg = ai.load_config()
        task = self.prompt_var.get() or cfg.get("task", "")
        headers = list(self.headers)
        self.run_background(lambda p: self.do_enrich(
            records, headers, task, cfg, category_rule=self.category_var.get()))

    def do_enrich(self, records, headers, task, cfg, start_row=1, category_rule="", existing_rows=None):
        results = []
        if records:
            try:
                results = ai.research_batch(
                    records, headers, task, cfg, category_rule, existing_rows)
            except Exception:
                results = []
        if not results:
            for record in records:
                try:
                    results.extend(ai.research_record(record, headers, task, cfg, category_rule))
                except Exception as exc:
                    results.append({"record": record,
                                    "values": {h: "error" for h in headers},
                                    "sources": [], "error": str(exc)[:200]})
        categories = ai.describe_categories(results, headers, cfg)
        return {"kind": "enrich", "results": results, "categories": categories,
                "start_row": start_row}

    def auto_process(self, records):
        if not self.headers:
            self.write_headers(["Category", "Item", "Field", "Value", "Source"])
        cfg = ai.load_config()
        task = self.prompt_var.get() or cfg.get("task", "")
        headers = list(self.headers)

        def work(payload):
            rule = self.category_var.get()
            generated = ai.ensure_category(ai.generate_headers(records, task, cfg, rule))
            result = self.do_enrich(records, generated, task, cfg, category_rule=rule)
            result["headers"] = generated
            return result

        self.run_background(work)

    def auto_fill_sheet(self):
        records = self.records_from_sheet()
        if not records:
            messagebox.showinfo("Auto-fill", "Type records into column A first.")
            return
        cfg = ai.load_config()
        task = self.prompt_var.get() or cfg.get("task", "")
        rule = self.category_var.get()
        headers = list(self.headers) if self.headers else ["Category", "Item", "Field", "Value", "Source"]
        existing = []
        for index in range(len(records)):
            row = index + 1
            known = {}
            for col, header in enumerate(headers):
                value = self.sheet.raw(row, col).strip()
                if value:
                    known[header] = value
            existing.append(known)

        def work(payload):
            generated = ai.ensure_category(
                ai.generate_headers(records, task, cfg, rule)) if not self.headers else headers
            result = self.do_enrich(records, generated, task, cfg, category_rule=rule,
                                    existing_rows=existing)
            result["headers"] = generated
            return result

        self.run_background(work)

    def auto_fill_row(self, row):
        record = self.sheet.raw(row, 0).strip()
        if not record:
            return
        if not self.headers:
            self.write_headers(["Category", "Item", "Field", "Value", "Source"])
        cfg = ai.load_config()
        task = self.prompt_var.get() or cfg.get("task", "")
        headers = list(self.headers)

        def work(payload):
            known = {}
            for col, header in enumerate(headers):
                value = self.sheet.raw(row, col).strip()
                if value:
                    known[header] = value
            return self.do_enrich([record], headers, task, cfg, start_row=row + 1,
                                  category_rule=self.category_var.get(), existing_rows=[known])

        self.run_background(work)

    def fill_cell_ai(self):
        match = re.match(r"^([A-Za-z]{1,3})([0-9]+)$", self.cell_var.get())
        if not match:
            messagebox.showinfo("AI fill", "Select a cell first.")
            return
        name = match.group(1).upper()
        col = 0
        for char in name:
            col = col * 26 + ord(char) - 64
        col -= 1
        row = int(match.group(2)) - 1
        record = self.sheet.raw(row, 0).strip() or "the sheet"
        header = self.sheet.raw(0, col).strip() or name
        cfg = ai.load_config()
        task = self.prompt_var.get() or cfg.get("task", "")

        def work(payload):
            rule = self.category_var.get()
            category_note = ("\nCategory rule: " + rule) if rule and re.search("categor", header, re.I) else ""
            question = ("Record: %s\nFill the spreadsheet column '%s' with a short, "
                        "factual value. If the record asks for a list, give bullet points. "
                        "Plain text only.%s" % (record, header, category_note))
            sources = ai.web_search(record, cfg)
            try:
                text = ai.answer_question(question, cfg, sources)
            except Exception as exc:
                text = "Error: " + str(exc)[:200]
            return {"kind": "cell", "row": row, "col": col, "text": text}

        self.run_background(work)

    def write_results(self, results, categories, start_row=1):
        headers = self.headers or ["Category", "Item", "Field", "Value", "Source"]
        for index, result in enumerate(results):
            row = index + start_row
            for offset, header in enumerate(headers):
                value = (result.get("values") or {}).get(header, "")
                if re.search("item|record|name", header, re.I) and not str(value).strip():
                    value = result.get("record", "")
                current = self.sheet.raw(row, offset).strip()
                if current and (not str(value).strip() or str(value).strip().lower() == "uncertain"):
                    value = current
                self.sheet.set(row, offset, value)
            self.sheet.set(row, len(headers),
                           " | ".join(s.get("url", "") for s in result.get("sources", [])))
        self.categories = categories
        self.active_category = "All"
        self.refresh_grid()

    def ask(self):
        question = self.ask_box.get("1.0", "end").strip()
        if not question:
            messagebox.showinfo("Ask", "Type a question first.")
            return
        match = re.match(r"^([A-Za-z]{1,3})([0-9]+)$", self.cell_var.get())
        if not match:
            messagebox.showinfo("Ask", "Select a cell to fill first.")
            return
        name = match.group(1).upper()
        col = 0
        for char in name:
            col = col * 26 + ord(char) - 64
        col -= 1
        row = int(match.group(2)) - 1
        start_row = row if row > 0 else 1
        cfg = ai.load_config()
        rule = self.category_var.get()
        task = self.prompt_var.get() or cfg.get("task", "")
        generated = list(self.headers) if self.headers else None

        def work(payload):
            try:
                headers = generated or ai.ensure_category(
                    ai.generate_headers([question], task, cfg, rule))
                rows = ai.research_batch([question], headers, task, cfg, rule)
                categories = ai.describe_categories(rows, headers, cfg)
                preview = "\n".join(
                    "%s | %s | %s" % (
                        item["values"].get("Category", ""),
                        item["values"].get("Item", ""),
                        item["values"].get("Value", ""),
                    )
                    for item in rows[:12]
                )
                return {"kind": "enrich", "results": rows, "categories": categories,
                        "headers": headers, "start_row": start_row,
                        "preview": preview, "count": len(rows)}
            except Exception as exc:
                return {"kind": "ask", "text": "Error: " + str(exc)[:300],
                        "row": row, "col": col}

        self.run_background(work)

    def new_sheet(self):
        if messagebox.askyesno("New", "Clear the current sheet?"):
            self.sheet = Sheet()
            self.min_rows, self.min_cols = 12, 6
            self.headers, self.categories, self.active_category = [], [], "All"
            self.refresh_grid()

    def save_file(self):
        path = filedialog.asksaveasfilename(defaultextension=".json",
                                            filetypes=[("SmartSheet", "*.json")])
        if not path:
            return
        data = {
            "cells": {str(key): value for key, value in self.sheet.cells.items()},
            "rows": self.rows, "cols": self.cols,
            "headers": self.headers, "categories": self.categories,
        }
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
        self.status_var.set("Saved " + os.path.basename(path))

    def open_file(self):
        path = filedialog.askopenfilename(filetypes=[("SmartSheet", "*.json")])
        if not path:
            return
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        self.sheet = Sheet()
        for key, value in data.get("cells", {}).items():
            row, col = (int(part) for part in key.split(","))
            self.sheet.set(row, col, value)
        used_rows, used_cols = self.sheet.bounds()
        self.min_rows = max(12, used_rows + 3)
        self.min_cols = max(6, used_cols + 2)
        self.headers = data.get("headers", [])
        self.categories = data.get("categories", [])
        self.active_category = "All"
        self.refresh_grid()
        self.status_var.set("Opened " + os.path.basename(path))

    def export_csv(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")])
        if not path:
            return
        used_rows, used_cols = self.sheet.bounds()
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            for row in range(max(self.rows, used_rows)):
                writer.writerow([self.sheet.display(row, col)
                                 for col in range(max(self.cols, used_cols))])
        self.status_var.set("Exported CSV")

    def import_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
        if not path:
            return
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.sheet = Sheet()
        for row, values in enumerate(rows):
            for col, value in enumerate(values):
                self.sheet.set(row, col, value)
        self.min_rows = max(12, len(rows) + 3)
        self.min_cols = max(6, max((len(row) for row in rows), default=6) + 2)
        self.headers = rows[0] if rows else []
        self.categories, self.active_category = [], "All"
        self.refresh_grid()
        self.status_var.set("Imported CSV")

    def open_settings(self):
        cfg = ai.load_config()
        window = tk.Toplevel(self.root)
        window.title("Settings")
        window.geometry("520x430")
        fields = [
            ("AI base URL", "base_url"), ("API key", "api_key"), ("Model", "model"),
            ("Search provider", "search_provider"), ("Search API key", "search_api_key"),
            ("Default task", "task"), ("Category rule", "category_rule"),
        ]
        entries = {}
        for index, (label, key) in enumerate(fields):
            ttk.Label(window, text=label).grid(row=index, column=0, sticky="w", padx=10, pady=6)
            widget = ttk.Entry(window, width=52, show="*" if "key" in key.lower() else "")
            widget.grid(row=index, column=1, padx=10, pady=6)
            widget.insert(0, cfg.get(key, ""))
            entries[key] = widget

        def save():
            for key, widget in entries.items():
                cfg[key] = widget.get().strip()
            ai.save_config(cfg)
            self.prompt_var.set(cfg.get("task", ""))
            self.category_var.set(cfg.get("category_rule", ""))
            window.destroy()
            self.status_var.set("Settings saved")

        ttk.Button(window, text="Save", command=save).grid(row=len(fields), column=1,
                                                            sticky="e", padx=10, pady=12)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
