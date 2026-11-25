"""Native desktop UI. No server, no network on startup, no polling timer."""
import queue
import re
import sys
import threading
import tkinter as tk
from datetime import date, datetime
from tkinter import filedialog, messagebox, ttk

from . import analytics, api, credentials
from .store import START, Store, number

BG = "#151c23"
PANEL = "#202b35"
FG = "#e8eef2"
MUTED = "#a6b6c3"
GREEN = "#77c8a5"

def fmt(v, n=1):
    return "—" if v is None else f"{v:,.{n}f}"

def subtotal(v, unknown, count, n=2):
    if not count:
        return "—"
    if unknown == count:
        return "unknown"
    return fmt(v, n) + (" *" if unknown else "")

class App:
    def __init__(self, root, store=None):
        self.root = root
        self.store = store or Store()
        self.vin = self.key = ""
        self.busy = False
        self.out = queue.Queue()
        root.title("OctaviBro | Private fuel analytics")
        root.geometry("1250x780")
        root.minsize(960, 620)
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.dark = tk.BooleanVar(value=self.store.get("dark", "1") == "1")
        self.apply_theme()
        header = ttk.Frame(root, padding=(20, 15))
        header.pack(fill="x")
        ttk.Label(header, text="OctaviBro", font=("Segoe UI", 24, "bold")).pack(side="left")
        ttk.Label(header, text="PRIVATE FUEL LEDGER  /  READ ONLY", padding=(18, 0)).pack(side="left")
        self.sync_button = ttk.Button(header, text="Synchronise vehicle", command=self.sync)
        self.sync_button.pack(side="right")
        self.status = tk.StringVar(value="Offline • no vehicle request has been made this session")
        ttk.Label(root, textvariable=self.status, padding=(20, 3), wraplength=1120).pack(fill="x")
        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=18, pady=(8, 16))
        self.overview, self.stats, self.refuels, self.history, self.suggestions, self.settings = [
            ttk.Frame(self.tabs, padding=12) for _ in range(6)]
        for tab, title in zip((self.overview, self.stats, self.refuels, self.history, self.suggestions, self.settings),
                              ("Overview", "Statistics", "Refuelling", "History", "Suggestions", "Settings")):
            self.tabs.add(tab, text=title)
        self.make_overview()
        self.make_stats()
        self.make_ledger(self.refuels, "refuel")
        self.make_ledger(self.history, None)
        self.make_suggestions()
        self.make_settings()
        self.refresh()

    def apply_theme(self):
        bg, panel, fg = (BG, PANEL, FG) if self.dark.get() else ("#eef2f4", "#ffffff", "#26333d")
        self.root.configure(bg=bg)
        self.style.configure(".", background=bg, foreground=fg, font=("Segoe UI", 10))
        self.style.configure("TNotebook", background=bg, borderwidth=0)
        self.style.configure("TNotebook.Tab", padding=(14, 8), background=panel, foreground=fg)
        self.style.map("TNotebook.Tab", background=[("selected", "#386b5b")], foreground=[("selected", "white")])
        self.style.configure("TButton", padding=(10, 6), background=panel, foreground=fg)
        self.style.map("TButton", background=[("active", "#386b5b")], foreground=[("active", "white")])
        for name in ("TEntry", "TCombobox", "Treeview"):
            self.style.configure(name, fieldbackground=panel, background=panel, foreground=fg, insertcolor=fg)
        self.style.configure("Treeview", rowheight=29)
        self.style.configure("Treeview.Heading", background=bg, foreground=fg, font=("Segoe UI", 10, "bold"))
        self.style.map("Treeview", background=[("selected", "#386b5b")], foreground=[("selected", "white")])
        self.style.configure("Card.TFrame", background=panel)
        self.style.configure("Card.TLabel", background=panel, foreground=fg)
        self.style.configure("Metric.TLabel", background=panel, foreground=fg, font=("Segoe UI", 20, "bold"))

    def make_overview(self):
        ttk.Label(self.overview, text="Fuel & mileage", font=("Segoe UI", 19, "bold")).pack(anchor="w")
        self.latest = tk.StringVar()
        ttk.Label(self.overview, textvariable=self.latest, padding=(0, 10), wraplength=1000).pack(anchor="w")
        cards = ttk.Frame(self.overview)
        cards.pack(fill="x")
        self.metrics = {}
        titles = ("Distance (covered)", "Recorded fuel spend", "Recorded fuel purchased",
                  "Consumed fuel (covered)", "Consumption (L/100 km)", "Estimated cost / km",
                  "Estimated cost / 100 km", "Mean recorded spend / week", "Mean recorded spend / month",
                  "Mean purchased L / week", "Mean purchased L / month", "Mean price / litre")
        for i, title in enumerate(titles):
            f = ttk.Frame(cards, style="Card.TFrame", padding=12)
            f.grid(row=i//3, column=i%3, padx=4, pady=4, sticky="nsew")
            cards.columnconfigure(i%3, weight=1)
            ttk.Label(f, text=title, style="Card.TLabel").pack(anchor="w")
            self.metrics[title] = tk.StringVar(value="—")
            ttk.Label(f, textvariable=self.metrics[title], style="Metric.TLabel").pack(anchor="w")
        ttk.Label(self.overview, text="Monthly recorded fuel expenditure (EUR)", padding=(0, 10),
                  font=("Segoe UI", 12, "bold")).pack(anchor="w")
        self.canvas = tk.Canvas(self.overview, height=160, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.draw_chart())
        self.over_note = tk.StringVar()
        ttk.Label(self.overview, textvariable=self.over_note, wraplength=1100, padding=(0, 5)).pack(anchor="w")

    def make_stats(self):
        bar = ttk.Frame(self.stats)
        bar.pack(fill="x", pady=(0, 10))
        self.start = tk.StringVar(value=START)
        self.end = tk.StringVar(value=date.today().isoformat())
        self.mode = tk.StringVar(value="month")
        self.basis = tk.StringVar(value=self.store.get("basis", "odometer"))
        for label, var in (("From", self.start), ("To", self.end)):
            ttk.Label(bar, text=label).pack(side="left", padx=(0, 4))
            ttk.Entry(bar, textvariable=var, width=12).pack(side="left", padx=(0, 12))
        ttk.Combobox(bar, textvariable=self.mode, values=("week", "month", "total"), state="readonly", width=9).pack(side="left", padx=4)
        ttk.Combobox(bar, textvariable=self.basis, values=("odometer", "trips"), state="readonly", width=12).pack(side="left", padx=4)
        ttk.Button(bar, text="Apply filters", command=self.apply_filters).pack(side="left", padx=6)
        self.stats_table = self.tree(self.stats, ("Period", "km", "Purchased L", "Spent €", "Consumed L",
                    "L/100km", "€/km est.", "€/100km est.", "Matched km", "Mean €/L"), (110, 100, 100, 100, 100, 90, 90, 105, 100, 95))
        ttk.Label(self.stats, text="Odometer mode: full-to-full receipts estimate fuel consumed; intervals are allocated uniformly across calendar days. "
                  "Trip mode: imported/manual trip totals only; replacement cost estimated using the selected period's recorded mean purchase price. "
                  "Matched km = distance with estimated fuel costs. Missing data stays unknown; * = incomplete recorded subtotal. "
                  "Neither mode assumes that every journey or receipt has been captured.",
                  wraplength=1080, padding=(0, 10)).pack(fill="x")

    def tree(self, parent, cols, widths):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        t = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse")
        sy = ttk.Scrollbar(frame, orient="vertical", command=t.yview)
        sx = ttk.Scrollbar(frame, orient="horizontal", command=t.xview)
        t.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        t.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        for col, width in zip(cols, widths):
            t.heading(col, text=col)
            t.column(col, width=width, minwidth=65, stretch=True, anchor="w")
        return t

    def make_ledger(self, parent, kind):
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill="x", pady=(0, 9))
        if kind is None:
            ttk.Button(toolbar, text="+ Reading", command=lambda: self.editor("reading")).pack(side="left", padx=3)
            ttk.Button(toolbar, text="+ Trip", command=lambda: self.editor("trip")).pack(side="left", padx=3)
        ttk.Button(toolbar, text="+ Refuelling", command=lambda: self.editor("refuel")).pack(side="left", padx=3)
        table = self.tree(parent, ("Date/time", "Kind", "Odometer km", "Fuel %", "Litres", "€/L", "Total €",
                                     "Full", "Trip km", "Source", "Note"), (145, 80, 100, 75, 75, 75, 85, 65, 75, 75, 180))
        ttk.Button(toolbar, text="Edit", command=lambda: self.edit_selected(table)).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Delete", command=lambda: self.delete_selected(table)).pack(side="left", padx=3)
        ttk.Button(toolbar, text="Import CSV", command=self.import_csv).pack(side="right", padx=3)
        ttk.Button(toolbar, text="Export CSV", command=self.export_csv).pack(side="right", padx=3)
        table.bind("<Double-1>", lambda _: self.edit_selected(table))
        if kind:
            self.refuel_table = table
        else:
            self.history_table = table

    def make_suggestions(self):
        ttk.Label(self.suggestions, text="Possible refuelling events", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        ttk.Label(self.suggestions, text="Fuel level rose by at least 10 percentage points between readings. "
                  "The exact time and litres are unknown. Review your receipt before confirming; "
                  "net litres ignore fuel consumed between observations. Multiple or missed refuels are possible.",
                  wraplength=1050, padding=(0, 8)).pack(fill="x")
        self.candidate_table = self.tree(self.suggestions, ("From", "To", "Increase pp", "Net litres est."),
                                         (200, 200, 140, 160))
        ttk.Button(self.suggestions, text="Review selected suggestion", command=self.confirm_candidate).pack(anchor="w", pady=8)
        self.candidate_table.bind("<Double-1>", lambda _: self.confirm_candidate())

    def make_settings(self):
        ttk.Label(self.settings, text="Connection & privacy", font=("Segoe UI", 17, "bold")).pack(anchor="w")
        ttk.Label(self.settings, text="Offline by default. Only the Synchronise button can send one GET. "
                  "Minimum 15 minutes between attempts; maximum six per rolling 24 hours. "
                  "No write endpoints, redirects, proxies, retries, GPS or background vehicle requests.",
                  wraplength=1050, padding=(0, 10)).pack(fill="x")
        bar = ttk.Frame(self.settings)
        bar.pack(fill="x", pady=8)
        ttk.Button(bar, text="Enter credentials", command=self.credential_dialog).pack(side="left", padx=4)
        ttk.Button(bar, text="Forget credentials", command=self.forget_credentials).pack(side="left", padx=4)
        ttk.Button(bar, text="Unlock API after review", command=self.unlock).pack(side="left", padx=4)
        self.connection_info = tk.StringVar()
        ttk.Label(self.settings, textvariable=self.connection_info, wraplength=1050).pack(anchor="w", pady=8)
        tankbar = ttk.Frame(self.settings)
        tankbar.pack(fill="x", pady=12)
        ttk.Label(tankbar, text="Verified tank capacity (litres; optional)").pack(side="left")
        self.tank = tk.StringVar(value=self.store.get("tank", ""))
        ttk.Entry(tankbar, textvariable=self.tank, width=12).pack(side="left", padx=8)
        ttk.Button(tankbar, text="Save", command=self.save_tank).pack(side="left")
        ttk.Checkbutton(self.settings, text="Dark theme", variable=self.dark, command=self.toggle_theme).pack(anchor="w")
        ttk.Label(self.settings, text=f"Local database: {self.store.path}\n"
                  "Database is not encrypted by OctaviBro. Protect your Windows account and use disk encryption; "
                  "exported CSVs may contain private vehicle usage data. VIN and API key are never stored in SQLite.",
                  wraplength=1050, padding=(0, 12)).pack(anchor="w")

    def toggle_theme(self):
        self.store.set("dark", int(self.dark.get()))
        self.apply_theme()
        self.draw_chart()

    def save_tank(self):
        try:
            v = number(self.tank.get(), "Tank capacity")
            if v is not None and not 0 < v <= 150:
                raise ValueError("Tank capacity must be between 0 and 150 litres.")
            self.store.set("tank", "" if v is None else v)
            self.refresh()
        except ValueError as e:
            messagebox.showerror("Invalid value", str(e), parent=self.root)

    def apply_filters(self):
        try:
            a, b = date.fromisoformat(self.start.get()), date.fromisoformat(self.end.get())
            if a < date.fromisoformat(START) or b < a or b > date.today():
                raise ValueError("Select a valid date range from July 2026 to today.")
            self.store.set("basis", self.basis.get())
            self.refresh()
        except ValueError as e:
            messagebox.showerror("Date range", str(e), parent=self.root)

    def refresh(self):
        self.rows = self.store.rows()
        self.row_map = {r["id"]: r for r in self.rows}
        for table, filt in ((self.history_table, None), (self.refuel_table, "refuel")):
            table.delete(*table.get_children())
            for r in reversed(self.rows):
                if filt and r["kind"] != filt:
                    continue
                table.insert("", "end", iid=str(r["id"]), values=(r["at"].replace("T", " "), r["kind"],
                    fmt(r["odometer"], 0), fmt(r["fuel_pct"]), fmt(r["litres"], 2), fmt(r["unit_price"], 3),
                    fmt(r["total"], 2), "Yes" if r["full"] else "", fmt(r["distance"], 1), r["source"], r["note"]))
        tank = number(self.store.get("tank"), "tank")
        self.candidate_rows = analytics.candidates(self.rows, tank)
        self.candidate_table.delete(*self.candidate_table.get_children())
        for i, r in enumerate(self.candidate_rows):
            self.candidate_table.insert("", "end", iid=str(i), values=(r["from"], r["to"], fmt(r["delta"]), fmt(r["net_litres"])))
        self.update_connection_info()
        try:
            a, b = date.fromisoformat(self.start.get()), date.fromisoformat(self.end.get())
            if a < date.fromisoformat(START) or b < a or b > date.today():
                return
        except ValueError:
            return
        args = dict(basis=self.basis.get(), start=a.isoformat(), end=b.isoformat())
        self.stats_table.delete(*self.stats_table.get_children())
        for p, r in analytics.calculate(self.rows, mode=self.mode.get(), **args).items():
            self.stats_table.insert("", "end", values=(p, fmt(r["km"], 0),
                subtotal(r["purchased"], r["unknown_qty"], r["refuels"], 2),
                subtotal(r["spent"], r["unknown_cost"], r["refuels"]),
                fmt(r["consumed"], 2), fmt(r["l100"], 2), fmt(r["cost_km"], 3), fmt(r["cost100"], 2),
                fmt(r["matched_km"], 0), fmt(r["avg_price"], 3)))
        total = analytics.calculate(self.rows, mode="total", **args).get("Total", {})
        self.months = analytics.calculate(self.rows, mode="month", **args)
        lastodo = next((r for r in reversed(self.rows) if r["odometer"] is not None), None)
        lastfuel = next((r for r in reversed(self.rows) if r["fuel_pct"] is not None), None)
        self.latest.set(("Mileage: " + fmt(lastodo["odometer"], 0) + " km (" + lastodo["at"][:10] + ")" if lastodo else "Mileage: unknown") +
                        ("   |   Fuel: " + fmt(lastfuel["fuel_pct"]) + "% (" + lastfuel["at"][:10] + ")" if lastfuel else "   |   Fuel: unknown"))
        t = total
        days = (b-a).days+1
        def mean(key, span):
            unknown = t.get("unknown_cost" if key == "spent" else "unknown_qty", 0)
            count = t.get("refuels", 0)
            if not count or unknown == count:
                return "—"
            return fmt(t[key]/days*span, 2) + (" *" if unknown else "")
        vals = [fmt(t.get("km"), 0)+" km" if t.get("km") is not None else "—",
                subtotal(t.get("spent", 0), t.get("unknown_cost", 0), t.get("refuels", 0)),
                subtotal(t.get("purchased", 0), t.get("unknown_qty", 0), t.get("refuels", 0)),
                fmt(t.get("consumed"), 2), fmt(t.get("l100"), 2), fmt(t.get("cost_km"), 3),
                fmt(t.get("cost100"), 2), mean("spent", 7), mean("spent", 365.2425/12),
                mean("purchased", 7), mean("purchased", 365.2425/12), fmt(t.get("avg_price"), 3)]
        for var, val in zip(self.metrics.values(), vals):
            var.set(val)
        self.over_note.set(f"Selected period: {a} – {b} | {self.basis.get()} basis. "
                           f"Cost-matched distance: {fmt(t.get('matched_km'), 0)} km. "
                           "Weekly/monthly means are calendar-normalised recorded purchases, not forecasts. "
                           "Unknown coverage is not zero; * denotes incomplete subtotal.")
        self.draw_chart()

    def draw_chart(self):
        if not hasattr(self, "months"):
            return
        c = self.canvas
        bg, fg = (PANEL, FG) if self.dark.get() else ("#ffffff", "#26333d")
        c.configure(bg=bg)
        c.delete("all")
        pairs = [(p, r["spent"], r["unknown_cost"]) for p, r in self.months.items()
                 if r["refuels"] > r["unknown_cost"]]
        pairs = pairs[-18:]
        w, h = max(c.winfo_width(), 500), max(c.winfo_height(), 120)
        if not pairs:
            c.create_text(w/2, h/2, text="No priced receipts in the selected period", fill=fg)
            return
        peak = max(max(v for _, v, _ in pairs), 1)
        slot = (w-40)/len(pairs)
        for i, (p, value, missing) in enumerate(pairs):
            x = 20 + i*slot
            top = h-30-(h-55)*value/peak
            c.create_rectangle(x+slot*.18, top, x+slot*.82, h-30, fill=GREEN, outline="")
            c.create_text(x+slot/2, max(9, top-9), text=fmt(value, 0)+("*" if missing else ""), fill=fg)
            c.create_text(x+slot/2, h-14, text=p[2:], fill=fg)

    def edit_selected(self, table):
        if table.selection():
            row = self.row_map[int(table.selection()[0])]
            self.editor(row["kind"], row)

    def delete_selected(self, table):
        if table.selection() and messagebox.askyesno("Delete event", "Permanently delete this local event?", parent=self.root):
            self.store.delete(int(table.selection()[0]))
            self.refresh()

    def confirm_candidate(self):
        if self.candidate_table.selection():
            s = self.candidate_rows[int(self.candidate_table.selection()[0])]
            self.editor("refuel", {"at": s["to"], "note": "Fuel-level suggestion; verify time and litres."})

    def editor(self, kind, row=None):
        row = row or {}
        win = tk.Toplevel(self.root)
        win.title("Edit " + kind if row.get("id") else "Add " + kind)
        win.transient(self.root)
        win.grab_set()
        f = ttk.Frame(win, padding=18)
        f.pack(fill="both", expand=True)
        fields = [("at", "Date/time (YYYY-MM-DD HH:MM)")]
        if kind in ("reading", "refuel"):
            fields += [("odometer", "Odometer (km)"), ("fuel_pct", "Fuel level (%)")]
        if kind in ("refuel", "trip"):
            fields += [("litres", "Litres purchased" if kind == "refuel" else "Litres consumed")]
        if kind == "refuel":
            fields += [("unit_price", "Price per litre (€)"), ("total", "Total paid (€)")]
        if kind == "trip":
            fields += [("distance", "Distance (km)")]
        fields += [("note", "Note (optional)")]
        variables = {}
        for i, (key, label) in enumerate(fields):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky="w", padx=(0, 12), pady=5)
            v = row.get(key)
            if key == "at" and not v:
                v = datetime.now().isoformat(timespec="minutes")
            variables[key] = tk.StringVar(value="" if v is None else str(v).replace("T", " ") if key == "at" else str(v))
            ttk.Entry(f, textvariable=variables[key], width=34).grid(row=i, column=1, sticky="ew", pady=5)
        i = len(fields)
        full = tk.BooleanVar(value=bool(row.get("full")))
        if kind == "refuel":
            ttk.Checkbutton(f, text="Tank completely filled (verified)", variable=full).grid(row=i, columnspan=2, sticky="w", pady=5)
            ttk.Label(f, text="Enter litres and either price/L or total. Clear the other price field when editing.\n"
                      "Leave prices empty if unknown; mark full only for verified full tanks.", wraplength=470).grid(row=i+1, columnspan=2, sticky="w")
        def save():
            try:
                item = {k:v.get() for k,v in variables.items()}
                item.update(kind=kind, full=full.get(), source="manual")
                if not self.store.save(item, row.get("id")):
                    messagebox.showinfo("Duplicate", "An identical event already exists.", parent=win)
                    return
                win.destroy()
                self.refresh()
            except ValueError as e:
                messagebox.showerror("Invalid entry", str(e), parent=win)
        ttk.Button(f, text="Save locally", command=save).grid(row=i+2, column=1, sticky="e", pady=10)

    def import_csv(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        try:
            added, duplicate = self.store.import_csv(path)
            self.refresh()
            messagebox.showinfo("Import", f"{added} added; {duplicate} exact duplicates skipped.", parent=self.root)
        except Exception as e:
            messagebox.showerror("Import failed", str(e), parent=self.root)

    def export_csv(self):
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".csv", filetypes=[("CSV files", "*.csv")])
        if path:
            try:
                self.store.export_csv(path)
                messagebox.showinfo("Export", "Private CSV saved locally.", parent=self.root)
            except OSError:
                messagebox.showerror("Export", "Could not write file.", parent=self.root)

    def credential_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Local API credentials")
        win.transient(self.root)
        win.grab_set()
        f = ttk.Frame(win, padding=16)
        f.pack(fill="both", expand=True)
        vin = tk.StringVar(value=self.vin)
        key = tk.StringVar(value=self.key)
        remember = tk.BooleanVar(value=False)
        ttk.Label(f, text="VIN").pack(anchor="w")
        ttk.Entry(f, textvariable=vin, width=45).pack(fill="x", pady=5)
        ttk.Label(f, text="MyŠkoda API key").pack(anchor="w")
        ttk.Entry(f, textvariable=key, show="*", width=45).pack(fill="x", pady=5)
        if sys.platform == "win32":
            ttk.Checkbutton(f, text="Remember in Windows Credential Manager", variable=remember).pack(anchor="w")
            def load_saved():
                try:
                    v, k = credentials.load()
                    vin.set(v)
                    key.set(k)
                    remember.set(bool(k))
                except Exception:
                    messagebox.showerror("Credential Manager", "Could not retrieve saved credentials.", parent=win)
            ttk.Button(f, text="Load saved credentials", command=load_saved).pack(anchor="w", pady=5)
        def save():
            v, k = vin.get().strip().upper(), key.get().strip()
            if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", v) or not k or "\r" in k or "\n" in k:
                messagebox.showerror("Invalid credentials", "Enter a valid VIN and key.", parent=win)
                return
            if remember.get():
                try:
                    credentials.save(v, k)
                except Exception:
                    messagebox.showerror("Credential Manager", "Secure storage failed; nothing saved by OctaviBro.", parent=win)
                    return
            self.vin, self.key = v, k
            win.destroy()
            self.update_connection_info()
        ttk.Button(f, text="Use credentials (no request)", command=save).pack(anchor="e", pady=10)

    def forget_credentials(self):
        if self.busy:
            return
        if not messagebox.askyesno("Forget credentials", "Remove session credentials and any saved Windows credential? "
                                    "To revoke the API key itself, use MyŠkoda.", parent=self.root):
            return
        self.vin = self.key = ""
        if sys.platform == "win32":
            try:
                credentials.forget()
            except Exception:
                messagebox.showerror("Credential Manager", "Could not remove the stored credential; remove it in Windows Credential Manager.", parent=self.root)
        self.update_connection_info()

    def unlock(self):
        if self.busy:
            return
        if messagebox.askyesno("Unlock API", "Only unlock after reviewing consent/subscription or replacing a rejected key. "
                              "This does not send a request or clear safety/server cooldowns.", parent=self.root):
            self.store.set("api_blocked", "")
            self.update_connection_info()

    def update_connection_info(self):
        block = self.store.get("api_blocked")
        self.connection_info.set(("Session credentials loaded" if self.key else "No session credentials loaded") +
            "\nAPI: " + ("Paused — "+block if block else "Manual-only / ready") +
            "\nLast successful HTTP response: " + self.store.get("last_api_status", "None") +
            "\nKey expiry: " + self.store.get("key_expiry", "Unknown"))

    def sync(self):
        if self.busy:
            return
        if self.store.get("api_blocked"):
            messagebox.showwarning("API paused", "Review the cause under Settings before unlocking. No request made.", parent=self.root)
            return
        if not self.key:
            self.credential_dialog()
            return
        if not messagebox.askyesno("Synchronise vehicle", "Send one read-only request to Škoda? No automatic follow-up. "
                                    "Vehicle wake-up behaviour is not guaranteed.", parent=self.root):
            return
        self.busy = True
        self.sync_button.configure(state="disabled")
        self.status.set("Manual request in progress…")
        vin, key = self.vin, self.key
        def worker():
            try:
                self.out.put((True, api.sync(self.store, vin, key)))
            except ValueError as e:
                self.out.put((False, str(e)))
            except Exception:
                self.out.put((False, "Unexpected local error. No automatic retry."))
        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, self.finish_sync)

    def finish_sync(self):
        try:
            ok, text = self.out.get_nowait()
        except queue.Empty:
            self.root.after(100, self.finish_sync)
            return
        self.busy = False
        self.sync_button.configure(state="normal")
        self.status.set(text)
        self.refresh()
        if not ok or self.store.get("api_blocked"):
            messagebox.showwarning("Vehicle sync", text, parent=self.root)

def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
