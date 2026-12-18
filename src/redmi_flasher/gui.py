"""One-window GUI for humans: plug the speaker in, pick the firmware, press FLASH.

No driver installation, no Zadig, no admin rights. The window polls the speaker state once a second, shows
progress and an ETA while flashing, and keeps the detailed per-packet log in a collapsible panel (the file
itself is opened with the "Open logs folder" button).
"""

import os
import queue
import sys
import threading
import time
import traceback

from . import __version__, firmware_fetch, rename as rename_mod, session, usb_enum
from .errors import FlasherError
from .i18n import detect_lang, get_lang, set_lang, t
from .logbook import Logbook
from .mvax import Firmware

HINT_CODES = (1, 2, 3, 4, 5, 6)


def _source_text(kind):
    return t("fw.source.file") if kind == "file" else t("fw.source.official")


def format_status(st):
    state = st.get("state")
    if state == "app":
        return t("ui.status_app")
    if state == "bootloader":
        tr = st.get("transport")
        if tr == "hid":
            return t("ui.status_boot_hid")
        if tr == "winusb":
            return t("ui.status_boot_winusb")
        return t("ui.status_boot_other", driver=st.get("driver") or "?")
    return t("ui.status_absent")


def main():
    # A windowed executable has no console (stdout/stderr are None); when started from a terminal, make sure
    # error text is never lost to a legacy code page.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError, OSError):
                pass
    if sys.platform != "win32":
        set_lang(detect_lang())
        print(t("err.platform"), file=sys.stderr)
        return 1
    set_lang(detect_lang())
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, simpledialog, ttk
        from tkinter.scrolledtext import ScrolledText
    except Exception as ex:  # noqa: BLE001
        print(t("err.other", detail=f"tkinter: {ex}"), file=sys.stderr)
        return 1

    root = tk.Tk()
    root.title(t("ui.title"))
    root.geometry("840x460")
    root.minsize(720, 400)

    q = queue.Queue()
    logger = Logbook(prefix="gui", sink=lambda line: q.put(("log", line)))
    stop = threading.Event()
    ui = {"busy": False, "device": None, "t0": 0.0, "log_visible": False}

    # ---- text variables (all updated by apply_texts when the language changes) ----------------
    v_header = tk.StringVar()
    v_status_label = tk.StringVar()
    v_status = tk.StringVar()
    v_fw_label = tk.StringVar()
    v_noremind = tk.StringVar()
    v_remind = tk.StringVar()
    v_file = tk.StringVar()
    v_browse = tk.StringVar()
    v_flash = tk.StringVar()
    v_rename = tk.StringVar()
    v_logs = tk.StringVar()
    v_logs_hint = tk.StringVar()
    v_log_toggle = tk.StringVar()
    v_unplug = tk.StringVar()
    v_phase = tk.StringVar()
    v_lang_label = tk.StringVar()

    # ---- layout ---------------------------------------------------------------------------------
    head = ttk.Frame(root, padding=(12, 10, 12, 2))
    head.pack(fill="x")
    ttk.Label(head, textvariable=v_header, font=("Segoe UI", 12, "bold")).pack(anchor="w")

    top = ttk.Frame(root, padding=(12, 8, 12, 4))
    top.pack(fill="x")
    top.columnconfigure(1, weight=1)
    ttk.Label(top, textvariable=v_status_label).grid(row=0, column=0, sticky="w", padx=(0, 8))
    ttk.Label(top, textvariable=v_status, font=("Segoe UI", 10, "bold")).grid(row=0, column=1, columnspan=2, sticky="w")
    ttk.Label(top, textvariable=v_fw_label).grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(10, 2))

    fw_choice = tk.StringVar(value="noremind")
    fw_path = tk.StringVar(value="")
    r1 = ttk.Radiobutton(top, textvariable=v_noremind, value="noremind", variable=fw_choice)
    r2 = ttk.Radiobutton(top, textvariable=v_remind, value="remind", variable=fw_choice)
    r3 = ttk.Radiobutton(top, textvariable=v_file, value="file", variable=fw_choice)
    r1.grid(row=2, column=1, sticky="w", pady=1)
    r2.grid(row=3, column=1, sticky="w", pady=1)
    r3.grid(row=4, column=1, sticky="w", pady=1)
    file_entry = ttk.Entry(top, textvariable=fw_path)
    file_entry.grid(row=5, column=1, sticky="we", pady=(4, 2))
    browse_btn = ttk.Button(top, textvariable=v_browse, command=lambda: browse())
    browse_btn.grid(row=5, column=2, sticky="w", padx=(6, 0), pady=(4, 2))
    file_entry.bind("<FocusIn>", lambda e: fw_choice.set("file"))

    btns = ttk.Frame(root, padding=(12, 6, 12, 2))
    btns.pack(fill="x")
    flash_btn = tk.Button(btns, textvariable=v_flash, command=lambda: do_flash(), bg="#c62828", fg="white",
                          activebackground="#8e0000", activeforeground="white", disabledforeground="#f3c8c8",
                          font=("Segoe UI", 11, "bold"), padx=18, pady=6, relief="flat", cursor="hand2")
    flash_btn.pack(side="left")
    rename_btn = ttk.Button(btns, textvariable=v_rename, command=lambda: do_rename())
    rename_btn.pack(side="left", padx=(10, 0))
    logs_btn = ttk.Button(btns, textvariable=v_logs, command=lambda: open_logs())
    logs_btn.pack(side="left", padx=(6, 0))
    log_btn = ttk.Button(btns, textvariable=v_log_toggle, command=lambda: toggle_log())
    log_btn.pack(side="right")

    prog_frame = ttk.Frame(root, padding=(12, 6, 12, 0))
    prog_frame.pack(fill="x")
    prog = ttk.Progressbar(prog_frame, maximum=1000)
    prog.pack(fill="x")
    ttk.Label(prog_frame, textvariable=v_phase).pack(anchor="w", pady=(4, 0))
    unplug_lbl = tk.Label(prog_frame, textvariable=v_unplug, fg="#b00020", font=("Segoe UI", 9, "bold"))
    unplug_lbl.pack(anchor="w")

    footer = ttk.Frame(root, padding=(12, 4, 12, 8))
    footer.pack(fill="x", side="bottom")
    lang_box = ttk.Combobox(footer, state="readonly", width=8, values=("en", "ru"))
    lang_box.set(get_lang())
    lang_box.pack(side="right")
    ttk.Label(footer, textvariable=v_lang_label).pack(side="right", padx=(0, 6))
    ttk.Label(footer, textvariable=v_logs_hint, foreground="#555555", wraplength=620, justify="left").pack(side="left")

    log_frame = ttk.Frame(root, padding=(12, 0, 12, 0))
    txt = ScrolledText(log_frame, font=("Consolas", 9), height=16, state="disabled")
    txt.pack(fill="both", expand=True)

    # ---- behaviour ------------------------------------------------------------------------------
    def append_log(line):
        txt.configure(state="normal")
        txt.insert("end", line + "\n")
        txt.see("end")
        txt.configure(state="disabled")

    def enable(widget, on):
        if isinstance(widget, ttk.Widget):
            widget.state(["!disabled"] if on else ["disabled"])
        else:
            widget.configure(state="normal" if on else "disabled")

    def set_busy(busy):
        ui["busy"] = busy
        for w in (r1, r2, r3, file_entry, browse_btn, flash_btn, rename_btn):
            enable(w, not busy)
        v_unplug.set(t("ui.dont_unplug") if busy else "")

    def apply_texts():
        root.title(t("ui.title"))
        v_header.set(t("ui.header"))
        v_status_label.set(t("ui.status_label"))
        v_fw_label.set(t("ui.fw_label"))
        v_noremind.set(t("ui.fw_noremind"))
        v_remind.set(t("ui.fw_remind"))
        v_file.set(t("ui.fw_file"))
        v_browse.set(t("ui.browse"))
        v_flash.set(t("ui.flash"))
        v_rename.set(t("ui.rename"))
        v_logs.set(t("ui.open_logs"))
        v_logs_hint.set(t("ui.logs_hint", path=logger.path or "?"))
        v_log_toggle.set(t("ui.hide_log") if ui["log_visible"] else t("ui.show_log"))
        v_lang_label.set(t("ui.lang"))
        if not ui["busy"]:
            v_unplug.set("")
        if ui["device"] is not None:
            v_status.set(format_status(ui["device"]))
        else:
            v_status.set(t("ui.status_checking"))

    def refresh_status():
        try:
            ui["device"] = usb_enum.detect()
        except Exception as ex:  # noqa: BLE001
            ui["device"] = {"state": "absent"}
            v_status.set(t("err.other", detail=str(ex)))
            return
        v_status.set(format_status(ui["device"]))

    def poll_device():
        if not ui["busy"]:
            refresh_status()
        root.after(1000, poll_device)

    def browse():
        p = filedialog.askopenfilename(parent=root, title=t("ui.file_title"),
                                       filetypes=[("MVAX firmware", "*.mvax *.MVAX"), ("All files", "*.*")])
        if p:
            fw_path.set(p)
            fw_choice.set("file")

    def open_logs():
        try:
            if logger.dir:
                os.startfile(logger.dir)
        except Exception as ex:  # noqa: BLE001
            messagebox.showerror(t("ui.error_title"), str(ex), parent=root)

    def toggle_log():
        ui["log_visible"] = not ui["log_visible"]
        if ui["log_visible"]:
            log_frame.pack(fill="both", expand=True, padx=0, pady=(0, 4), before=footer)
            root.geometry("840x680")
        else:
            log_frame.pack_forget()
            root.geometry("840x460")
        v_log_toggle.set(t("ui.hide_log") if ui["log_visible"] else t("ui.show_log"))

    def on_lang(_event=None):
        set_lang(lang_box.get())
        apply_texts()

    lang_box.bind("<<ComboboxSelected>>", on_lang)

    def fmt_eta(seconds):
        seconds = max(0, int(round(seconds)))
        if seconds >= 60:
            return t("ui.time_min", m=seconds // 60, s=seconds % 60)
        return t("ui.time_sec", s=seconds)

    def flash_worker(choice, file_path):
        try:
            logger.info(t("log.run_header", version=__version__, command="gui flash"))
            kind = None if choice == "file" else choice
            q.put(("phase", t("ui.downloading") if kind else t("ui.preparing")))
            path, kind_label = firmware_fetch.resolve(kind=kind, file=file_path if choice == "file" else None,
                                                      log=logger.info, debug=logger.debug)
            fw = Firmware(path)
            logger.info(t("log.fw_source", kind=t(f"fw.kind.{kind_label}"), source=_source_text(kind_label),
                          path=os.path.abspath(path), sha=fw.sha256))

            def prog_cb(frac, text):
                q.put(("progress", (frac, text)))

            res = session.flash(fw, allow_jump=True, log=logger.info, debug=logger.debug, progress=prog_cb, stop=stop)
            q.put(("success" if res.ok else "not_started", res))
        except FlasherError as ex:
            logger.debug(traceback.format_exc())
            logger.note(t("ui.error_line", message=ex.message))
            q.put(("error", ex))
        except Exception as ex:  # noqa: BLE001
            logger.debug(traceback.format_exc())
            err = FlasherError(t("err.other", detail=f"{type(ex).__name__}: {ex}"))
            logger.note(t("ui.error_line", message=err.message))
            q.put(("error", err))
        finally:
            q.put(("done", None))

    def do_flash():
        if ui["busy"]:
            messagebox.showinfo(t("ui.title"), t("ui.busy"), parent=root)
            return
        choice = fw_choice.get()
        file_path = fw_path.get().strip()
        if choice == "file" and not file_path:
            messagebox.showwarning(t("ui.title"), t("ui.choose_file"), parent=root)
            return
        if choice == "file":
            name = os.path.basename(file_path)
        elif choice == "noremind":
            name = t("ui.fw_noremind")
        else:
            name = t("ui.fw_remind")
        refresh_status()
        dev = ui["device"] or {"state": "absent"}
        if dev.get("state") == "absent":
            messagebox.showerror(t("ui.error_title"), t("err.device_not_found"), parent=root)
            return
        text = t("ui.confirm_app", name=name) if dev.get("state") == "app" else t("ui.confirm_boot", name=name)
        if not messagebox.askokcancel(t("ui.confirm_title"), text, parent=root):
            return
        stop.clear()
        ui["t0"] = time.perf_counter()
        prog["value"] = 0
        v_phase.set(t("ui.preparing"))
        set_busy(True)
        threading.Thread(target=flash_worker, args=(choice, file_path), daemon=True).start()

    def rename_worker(new_name):
        try:
            rename_mod.rename(new_name, log=logger.info, debug=logger.debug)
            q.put(("rename_ok", None))
        except FlasherError as ex:
            logger.debug(traceback.format_exc())
            logger.note(t("ui.error_line", message=ex.message))
            q.put(("rename_error", ex))
        except Exception as ex:  # noqa: BLE001
            logger.debug(traceback.format_exc())
            err = FlasherError(t("err.other", detail=f"{type(ex).__name__}: {ex}"))
            logger.note(t("ui.error_line", message=err.message))
            q.put(("rename_error", err))
        finally:
            q.put(("done", None))

    def do_rename():
        if ui["busy"]:
            messagebox.showinfo(t("ui.title"), t("ui.busy"), parent=root)
            return
        refresh_status()
        dev = ui["device"] or {}
        if dev.get("state") == "bootloader":
            messagebox.showinfo(t("ui.rename_title"), t("ui.rename_boot_note"), parent=root)
            return
        current = ""
        try:
            eps = rename_mod.list_endpoints()
            if eps:
                current = eps[0]["name"]
        except FlasherError as ex:
            messagebox.showerror(t("ui.rename_fail_title"), ex.message, parent=root)
            return
        new_name = simpledialog.askstring(t("ui.rename_title"), t("ui.rename_prompt"),
                                          initialvalue=current or "Redmi Speaker", parent=root)
        if new_name is None or not new_name.strip():
            return
        try:
            new_name = rename_mod.validate_name(new_name)
        except FlasherError as ex:
            messagebox.showerror(t("ui.rename_fail_title"), ex.message, parent=root)
            return
        set_busy(True)
        threading.Thread(target=rename_worker, args=(new_name,), daemon=True).start()

    def pump():
        try:
            while True:
                kind, val = q.get_nowait()
                if kind == "log":
                    append_log(val)
                elif kind == "phase":
                    v_phase.set(val)
                elif kind == "progress":
                    frac, text = val
                    frac = max(0.0, min(1.0, frac))
                    prog["value"] = int(frac * 1000)
                    now = time.perf_counter()
                    if frac >= 0.03:
                        elapsed = max(0.001, now - ui["t0"])
                        eta = elapsed * (1.0 - frac) / frac
                        v_phase.set(t("ui.eta", percent=frac * 100, text=text, eta=fmt_eta(eta)))
                    else:
                        v_phase.set(t("ui.eta_unknown", percent=frac * 100, text=text))
                elif kind == "success":
                    prog["value"] = 1000
                    v_phase.set(t("ui.eta_unknown", percent=100.0, text=t("ui.success_title")))
                    messagebox.showinfo(t("ui.success_title"), t("ui.success_text"), parent=root)
                elif kind == "not_started":
                    prog["value"] = 1000
                    v_phase.set(t("ui.replug_title"))
                    messagebox.showinfo(t("ui.replug_title"), t("ui.replug_text"), parent=root)
                elif kind == "error":
                    v_phase.set(t("ui.error_title"))
                    code = getattr(val, "exit_code", 1)
                    hint = t(f"ui.hint.{code}" if code in HINT_CODES else "ui.hint.1")
                    append_log(t("ui.error_line", message=val.message))
                    messagebox.showerror(t("ui.error_title"), f"{val.message}\n\n{hint}", parent=root)
                elif kind == "rename_ok":
                    messagebox.showinfo(t("ui.rename_done_title"), t("ui.rename_done_text"), parent=root)
                elif kind == "rename_error":
                    append_log(t("ui.error_line", message=val.message))
                    messagebox.showerror(t("ui.rename_fail_title"), val.message, parent=root)
                elif kind == "done":
                    set_busy(False)
                    refresh_status()
        except queue.Empty:
            pass
        root.after(60, pump)

    def on_close():
        if ui["busy"]:
            messagebox.showinfo(t("ui.title"), t("ui.busy"), parent=root)
            return
        logger.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    apply_texts()
    logger.info(t("log.run_header", version=__version__, command="gui"))
    refresh_status()
    root.after(60, pump)
    root.after(500, poll_device)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
