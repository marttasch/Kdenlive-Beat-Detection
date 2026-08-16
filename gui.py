"""GUI application for Kdenlive BeatSync."""
import datetime
import os
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# Ensure we can import our modules
sys.path.insert(0, os.path.dirname(__file__))

from beat_detection import parse_delta
from kdenlive_project import KdenliveProject, frames_to_timecode
from timeline_map import discover_audio_clips, seconds_to_timecode
from beatsync import (
    analyze_and_build_markers,
    default_output_path,
    unique_output_path,
    fmt_duration
)


class RedirectText:
    """Redirects stdout to a tkinter text widget."""
    def __init__(self, text_widget):
        self.text_widget = text_widget

    def write(self, string):
        self.text_widget.configure(state="normal")
        self.text_widget.insert("end", string)
        self.text_widget.see("end")
        self.text_widget.configure(state="disabled")
        self.text_widget.update_idletasks()

    def flush(self):
        pass


class BeatsyncApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Kdenlive BeatSync")
        self.root.geometry("780x640")
        self.root.minsize(680, 500)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(2, weight=1)

        self.project_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.bpm_var = tk.StringVar(value="")
        self.tightness_var = tk.StringVar(value="100")
        self.offset_var = tk.StringVar(value="0:00:0")
        self.marker_type_var = tk.IntVar(value=0)
        self.dry_run_var = tk.BooleanVar(value=False)
        self.force_var = tk.BooleanVar(value=False)
        
        self.project = None
        self.clips = []
        self.clip_vars = []

        self._build_ui()
        
        # Capture standard output inside the GUI window
        self.std_out_old = sys.stdout
        sys.stdout = RedirectText(self.log)

    def _build_ui(self):
        pad = {"padx": 10, "pady": 5}

        # --- Top: File Selection ---
        file_frame = ttk.LabelFrame(self.root, text="Kdenlive Project", padding=8)
        file_frame.grid(row=0, column=0, sticky="ew", **pad)
        file_frame.columnconfigure(1, weight=1)

        ttk.Label(file_frame, text="Input File:").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(file_frame, textvariable=self.project_path).grid(row=0, column=1, sticky="ew", padx=5)
        ttk.Button(file_frame, text="Browse...", command=self._browse_input).grid(row=0, column=2, sticky="w")

        ttk.Label(file_frame, text="Output File:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(file_frame, textvariable=self.output_path).grid(row=1, column=1, sticky="ew", padx=5)
        ttk.Button(file_frame, text="Browse...", command=self._browse_output).grid(row=1, column=2, sticky="w")
        
        self.project_stats_label = ttk.Label(file_frame, text="No project loaded.", foreground="gray")
        self.project_stats_label.grid(row=2, column=0, columnspan=3, sticky="w", pady=5)

        # --- Middle: Settings & Clips ---
        mid_frame = ttk.Frame(self.root)
        mid_frame.grid(row=1, column=0, sticky="nsew", **pad)
        mid_frame.columnconfigure(1, weight=1)

        # Left: Settings
        settings_frame = ttk.LabelFrame(mid_frame, text="Analyzer Settings", padding=8)
        settings_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        ttk.Label(settings_frame, text="BPM Hint:").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(settings_frame, textvariable=self.bpm_var, width=8).grid(row=0, column=1, sticky="w")
        ttk.Label(settings_frame, text="(empty=auto)", foreground="gray").grid(row=0, column=2, sticky="w", padx=4)

        ttk.Label(settings_frame, text="Tightness:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(settings_frame, textvariable=self.tightness_var, width=8).grid(row=1, column=1, sticky="w")

        ttk.Label(settings_frame, text="Marker Offset:").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Entry(settings_frame, textvariable=self.offset_var, width=8).grid(row=2, column=1, sticky="w")
        ttk.Label(settings_frame, text="(HH:MM:SS)", foreground="gray").grid(row=2, column=2, sticky="w", padx=4)

        ttk.Label(settings_frame, text="Marker Type:").grid(row=3, column=0, sticky="w", pady=2)
        ttk.Spinbox(settings_frame, from_=0, to=8, textvariable=self.marker_type_var, width=6).grid(row=3, column=1, sticky="w")
        
        ttk.Checkbutton(settings_frame, text="Dry Run (do not save)", variable=self.dry_run_var).grid(row=4, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Checkbutton(settings_frame, text="Overwrite output without asking", variable=self.force_var).grid(row=5, column=0, columnspan=3, sticky="w", pady=2)
        
        self.process_btn = ttk.Button(settings_frame, text="Detect Beats & Sync", command=self._start_processing, state="disabled")
        self.process_btn.grid(row=6, column=0, columnspan=3, pady=15, sticky="ew")

        # Right: Clips
        clips_frame = ttk.LabelFrame(mid_frame, text="Discovered Audio Clips (Select to analyze)", padding=8)
        clips_frame.grid(row=0, column=1, sticky="nsew")
        clips_frame.columnconfigure(0, weight=1)
        clips_frame.rowconfigure(1, weight=1)

        btn_row = ttk.Frame(clips_frame)
        btn_row.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        ttk.Button(btn_row, text="Select All", command=self._select_all_clips).pack(side="left", padx=2)
        ttk.Button(btn_row, text="Deselect All", command=self._deselect_all_clips).pack(side="left", padx=2)

        self.clips_canvas = tk.Canvas(clips_frame, highlightthickness=0)
        scrollbar = ttk.Scrollbar(clips_frame, orient="vertical", command=self.clips_canvas.yview)
        self.clips_inner_frame = ttk.Frame(self.clips_canvas)
        
        self.clips_inner_frame.bind(
            "<Configure>",
            lambda e: self.clips_canvas.configure(scrollregion=self.clips_canvas.bbox("all"))
        )
        self.clips_canvas.create_window((0, 0), window=self.clips_inner_frame, anchor="nw")
        self.clips_canvas.configure(yscrollcommand=scrollbar.set)
        
        self.clips_canvas.grid(row=1, column=0, sticky="nsew")
        scrollbar.grid(row=1, column=1, sticky="ns")

        # --- Bottom: Log ---
        log_frame = ttk.LabelFrame(self.root, text="Process Log", padding=5)
        log_frame.grid(row=2, column=0, sticky="nsew", **pad)
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)

        self.log = tk.Text(log_frame, wrap="word", state="disabled", font=("Consolas", 9))
        self.log.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_frame, command=self.log.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=log_scroll.set)

    def _browse_input(self):
        path = filedialog.askopenfilename(
            title="Select Kdenlive Project",
            filetypes=[("Kdenlive matching", "*.kdenlive"), ("All files", "*.*")]
        )
        if path:
            self.project_path.set(path)
            self._load_project(path)

    def _browse_output(self):
        if not self.project:
            messagebox.showwarning("Warning", "Load a project first.")
            return
        path = filedialog.asksaveasfilename(
            title="Save Output Project As",
            defaultextension=".kdenlive",
            filetypes=[("Kdenlive projects", "*.kdenlive")]
        )
        if path:
            self.output_path.set(path)

    def _load_project(self, path):
        self._clear_log()
        print(f"Loading project: {path} ...")
        for widget in self.clips_inner_frame.winfo_children():
            widget.destroy()
        self.clips.clear()
        self.clip_vars.clear()
        self.process_btn.config(state="disabled")

        try:
            self.project = KdenliveProject(path)
            self.clips = discover_audio_clips(self.project, path)
        except Exception as e:
            print(f"ERROR loading project: {e}")
            self.project_stats_label.config(text="Error loading project.")
            return

        fps_s = f"{self.project.fps:.2f} ({self.project.fps_num}/{self.project.fps_den})"
        self.project_stats_label.config(text=f"Doc Version: v{self.project.doc_version}   |   FPS: {fps_s}   |   Clips found: {len(self.clips)}")
        
        # Populate clips
        for c in self.clips:
            var = tk.BooleanVar(value=True if c["source_exists"] else False)
            self.clip_vars.append(var)
            
            p_name = os.path.basename(c["source_path"]) if c["source_path"] else "<Unknown>"
            tl_start = seconds_to_timecode(c["timeline_start_seconds"], self.project.fps)
            dur = fmt_duration(c["timeline_duration_seconds"])
            exists = "OK" if c["source_exists"] else "MISSING RESOURCE"
            text = f"[{c['track_kind'].upper()}] {p_name} | {tl_start} (Duration: {dur}) [{exists}]"

            chk = ttk.Checkbutton(self.clips_inner_frame, text=text, variable=var)
            if not c["source_exists"]:
                chk.state(['disabled'])
            chk.pack(anchor="w", pady=2)
            
            # Sub-label for path
            lbl = ttk.Label(self.clips_inner_frame, text=f"   {c['source_path']}", foreground="gray", font=("Arial", 8))
            lbl.pack(anchor="w", padx=20, pady=(0, 4))
            
        if not self.output_path.get() or self.output_path.get() == default_output_path(path):
            self.output_path.set(default_output_path(path))

        print(f"Successfully loaded. Discovered {len(self.clips)} audio clips.")
        if self.clips:
            self.process_btn.config(state="normal")
            
    def _select_all_clips(self):
        for i, c in enumerate(self.clips):
            if c["source_exists"]:
                self.clip_vars[i].set(True)

    def _deselect_all_clips(self):
        for var in self.clip_vars:
            var.set(False)

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _start_processing(self):
        if not self.project:
            return
            
        selected_clips = [c for c, v in zip(self.clips, self.clip_vars) if v.get()]
        if not selected_clips:
            messagebox.showwarning("Warning", "No clips selected for processing.")
            return
            
        out_path = self.output_path.get().strip()
        if not out_path:
            out_path = default_output_path(self.project.path)
            
        # Refuse to overwrite input
        if os.path.realpath(out_path) == os.path.realpath(self.project.path):
            messagebox.showerror("Error", "Output path cannot be the same as input path.\nTo prevent accidental corruption, saving in-place is blocked.")
            return

        if os.path.exists(out_path) and not self.dry_run_var.get():
            if not self.force_var.get():
                ans = messagebox.askyesno("Output exists", f"The file '{out_path}' already exists.\nDo you want to overwrite it?")
                if not ans:
                    return

        # Prepare args
        class Args: pass
        args = Args()
        args.bpm = None
        if self.bpm_var.get().strip():
            try:
                args.bpm = float(self.bpm_var.get())
            except ValueError:
                messagebox.showerror("Error", "BPM must be a number.")
                return
        
        try:
            args.tightness = float(self.tightness_var.get())
        except ValueError:
            messagebox.showerror("Error", "Tightness must be a number.")
            return
            
        args.offset = self.offset_var.get().strip()
        try:
            parse_delta(args.offset)
        except ValueError as e:
            messagebox.showerror("Error", str(e))
            return
            
        args.marker_type = self.marker_type_var.get()
        args.dry_run = self.dry_run_var.get()
        args.skip_missing = True # handled by UI preventing selection
        
        # Run in thread
        self.process_btn.config(state="disabled")
        print("\n--- Starting Processing ---")
        
        def worker():
            try:
                analyze_and_build_markers(selected_clips, self.project, args, dry_run=args.dry_run)
                
                if args.dry_run:
                    print("\nAll done! (Dry Run: No file written.)")
                else:
                    self.project.write(out_path)
                    print(f"\nSaved successfully to: {out_path}")
                    print("Open the generated project in Kdenlive 26.04+.")
            except Exception as e:
                import traceback
                traceback.print_exc()
                print(f"\nERROR: {e}")
            finally:
                self.root.after(0, lambda: self.process_btn.config(state="normal"))

        threading.Thread(target=worker, daemon=True).start()

    def on_closing(self):
        sys.stdout = self.std_out_old
        self.root.destroy()


def main():
    root = tk.Tk()
    app = BeatsyncApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    root.mainloop()

if __name__ == "__main__":
    main()