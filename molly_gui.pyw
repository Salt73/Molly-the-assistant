"""Molly the Assistant — Cheerful Desktop GUI (Voice + Text Chat + Built-In API Key Setup).

Double-click `Start_Molly.bat` (or `molly_gui.pyw`) to chat with Molly:
- Type messages in the bottom box OR click '🎙️ Talk' to speak into your mic.
- Molly replies with streaming text in cheerful chat bubbles AND speaks aloud
  (with a 🔇 Mute toggle whenever you want silent chat).
- Click '🔑 API Key' to save your free Google Gemini key right from the window
  (no manual `.env` editing required!).
"""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser

import speech_recognition as sr
from google import genai

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

import molly as core

# Cheerful Warm-Coral & Soft-Cream Palette
BG_MAIN = "#181a28"        # cozy midnight blue
BG_CARD = "#22253a"        # soft indigo card
BG_CHAT = "#141624"        # deep chat canvas
TEXT_LIGHT = "#f6f7fb"
TEXT_MUTED = "#a3a8c4"
ACCENT_CORAL = "#ff6b6b"   # cheerful Molly coral
ACCENT_TEAL = "#2ec4b6"    # friendly teal
ACCENT_GOLD = "#ffd166"    # warm highlight
BTN_SLATE = "#3b4266"

ENV_PATH = Path(__file__).resolve().parent / ".env"


def _load_key() -> str:
    if load_dotenv is not None and ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=True)
    key = (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()
    return "" if (not key or "your-" in key.lower()) else key


def _save_keys(google_key: str, openai_key: str = "") -> None:
    lines = [
        "# Molly the Assistant API Keys (auto-saved by molly_gui.pyw)",
        f"GOOGLE_API_KEY={google_key.strip()}",
        f"OPENAI_API_KEY={openai_key.strip()}",
    ]
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.environ["GOOGLE_API_KEY"] = google_key.strip()
    os.environ["OPENAI_API_KEY"] = openai_key.strip()


class MollyGUI:
    """Thread-safe cheerful Tkinter desktop GUI for Molly the Assistant."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("🤖 Molly the Assistant — Cheerful Voice & Chat Companion")
        self.root.geometry("820x620")
        self.root.minsize(700, 520)
        self.root.configure(bg=BG_MAIN)

        self.ui_queue: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self.brain: core.MollyBrain | None = None
        self.speaker: core.Speaker | None = None
        self.muted = False
        self.busy = False
        self.listening = False
        self.stop_voice_event = threading.Event()

        self._build_ui()
        self._init_backend()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_queue)

    def _build_ui(self) -> None:
        # ---- Header ----
        header = tk.Frame(self.root, bg=BG_MAIN, padx=18, pady=12)
        header.pack(fill=tk.X)

        left = tk.Frame(header, bg=BG_MAIN)
        left.pack(side=tk.LEFT)

        tk.Label(left, text="🤖 Molly the Assistant", font=("Segoe UI", 20, "bold"), fg=ACCENT_GOLD, bg=BG_MAIN).pack(anchor="w")
        tk.Label(
            left,
            text="“Hello! I'm Molly — ready to chat, listen, and spark up bright ideas!”",
            font=("Segoe UI", 9, "italic"),
            fg=TEXT_MUTED,
            bg=BG_MAIN,
        ).pack(anchor="w")

        right = tk.Frame(header, bg=BG_MAIN)
        right.pack(side=tk.RIGHT)

        self.status_badge = tk.Label(
            right, text="✨ Ready", font=("Segoe UI", 9, "bold"), fg="#141624", bg=ACCENT_TEAL, padx=10, pady=5
        )
        self.status_badge.pack(side=tk.LEFT, padx=(0, 8))

        self._btn(right, "🔑 API Key", BTN_SLATE, "#2d3250", self._open_key_dialog).pack(side=tk.LEFT, padx=4)
        self._btn(right, "🧹 New Chat", BTN_SLATE, "#2d3250", self._reset_chat).pack(side=tk.LEFT, padx=4)

        # ---- Chat Area ----
        chat_card = tk.Frame(self.root, bg=BG_CARD, padx=10, pady=10)
        chat_card.pack(fill=tk.BOTH, expand=True, padx=18, pady=(0, 10))

        scroll = ttk.Scrollbar(chat_card)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.chat_box = tk.Text(
            chat_card,
            wrap=tk.WORD,
            font=("Segoe UI", 11),
            bg=BG_CHAT,
            fg=TEXT_LIGHT,
            relief=tk.FLAT,
            padx=14,
            pady=12,
            yscrollcommand=scroll.set,
            state=tk.DISABLED,
        )
        self.chat_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.config(command=self.chat_box.yview)

        self.chat_box.tag_configure("user_name", foreground=ACCENT_GOLD, font=("Segoe UI", 10, "bold"))
        self.chat_box.tag_configure("molly_name", foreground=ACCENT_TEAL, font=("Segoe UI", 10, "bold"))
        self.chat_box.tag_configure("system_msg", foreground=TEXT_MUTED, font=("Segoe UI", 9, "italic"))

        # ---- Input & Voice Controls ----
        bottom = tk.Frame(self.root, bg=BG_MAIN, padx=18, pady=10)
        bottom.pack(fill=tk.X)

        self.input_entry = tk.Entry(
            bottom,
            font=("Segoe UI", 11),
            bg=BG_CARD,
            fg=TEXT_LIGHT,
            insertbackground=ACCENT_GOLD,
            relief=tk.FLAT,
        )
        self.input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=8, padx=(0, 8))
        self.input_entry.bind("<Return>", lambda _e: self._send_text())

        self.send_btn = self._btn(bottom, "💬 Send", ACCENT_TEAL, "#22a396", self._send_text, fg="#141624")
        self.send_btn.pack(side=tk.LEFT, padx=4)

        self.talk_btn = self._btn(bottom, "🎙️ Talk", ACCENT_CORAL, "#e05252", self._toggle_voice)
        self.talk_btn.pack(side=tk.LEFT, padx=4)

        self.mute_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            bottom,
            text="🔇 Mute",
            variable=self.mute_var,
            command=self._toggle_mute,
            font=("Segoe UI", 9, "bold"),
            fg=TEXT_LIGHT,
            bg=BG_MAIN,
            selectcolor=BG_CARD,
            activebackground=BG_MAIN,
            activeforeground=ACCENT_GOLD,
        ).pack(side=tk.LEFT, padx=(8, 0))

    @staticmethod
    def _btn(parent, text, bg, active, cmd, fg="white"):
        return tk.Button(
            parent,
            text=text,
            bg=bg,
            activebackground=active,
            fg=fg,
            activeforeground=fg,
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=12,
            pady=7,
            cursor="hand2",
            command=cmd,
        )

    def _init_backend(self) -> None:
        key = _load_key()
        use_openai = core.USE_OPENAI_TTS and bool(os.getenv("OPENAI_API_KEY", "").strip())
        try:
            self.speaker = core.Speaker(use_openai)
        except Exception:
            self.speaker = core.Speaker(False)

        if key:
            model = os.getenv("GEMINI_MODEL", core.GEMINI_MODEL_DEFAULT)
            self.brain = core.MollyBrain(genai.Client(api_key=key), model)
            self.status_badge.config(text="✨ Ready", bg=ACCENT_TEAL)
            self._append_system("Molly is awake and ready! Type a message below or click 🎙️ Talk.")
        else:
            self.brain = None
            self.status_badge.config(text="🔑 Set API Key", bg=ACCENT_GOLD)
            self._append_system("Welcome! Click '🔑 API Key' in the top-right to paste your free Google Gemini key.")

    def _append_chat(self, who: str, tag: str, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M")
        self.chat_box.config(state=tk.NORMAL)
        self.chat_box.insert(tk.END, f"{who} ({stamp}): ", tag)
        self.chat_box.insert(tk.END, text.strip() + "\n\n")
        self.chat_box.see(tk.END)
        self.chat_box.config(state=tk.DISABLED)

    def _append_system(self, msg: str) -> None:
        self.chat_box.config(state=tk.NORMAL)
        self.chat_box.insert(tk.END, f"• {msg}\n\n", "system_msg")
        self.chat_box.see(tk.END)
        self.chat_box.config(state=tk.DISABLED)

    def _toggle_mute(self) -> None:
        self.muted = self.mute_var.get()

    def _reset_chat(self) -> None:
        if self.brain:
            self.brain.reset()
        self.chat_box.config(state=tk.NORMAL)
        self.chat_box.delete("1.0", tk.END)
        self.chat_box.config(state=tk.DISABLED)
        self._append_system("Started a fresh conversation with Molly!")

    def _send_text(self) -> None:
        msg = self.input_entry.get().strip()
        if not msg or self.busy:
            return
        self.input_entry.delete(0, tk.END)
        self._dispatch_prompt(msg)

    def _dispatch_prompt(self, user_text: str) -> None:
        if self.brain is None:
            messagebox.showinfo("Molly — API Key Needed", "Please click '🔑 API Key' first to connect Molly to Google Gemini!")
            return
        self.busy = True
        self.send_btn.config(state=tk.DISABLED)
        self.status_badge.config(text="💭 Thinking...", bg=ACCENT_GOLD)
        self._append_chat("You", "user_name", user_text)
        core.log(f"You: {user_text}")

        def _worker():
            try:
                parts: list[str] = []
                for chunk in self.brain.stream(user_text):
                    parts.append(core.clean_markdown(chunk))
                reply = "".join(parts).strip() or "I'm here! Could you say that again?"
                self.brain.trim_history()
                core.log(f"AI: {reply}")
                self.ui_queue.put(("reply", reply))
                if not self.muted and self.speaker is not None:
                    self.speaker.say(reply)
            except Exception as exc:
                self.ui_queue.put(("error", str(exc)))
            finally:
                self.ui_queue.put(("idle", ""))

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_voice(self) -> None:
        if self.listening:
            self.stop_voice_event.set()
            self.talk_btn.config(text="🎙️ Talk", bg=ACCENT_CORAL)
            self.status_badge.config(text="✨ Ready", bg=ACCENT_TEAL)
            return

        if self.brain is None:
            messagebox.showinfo("Molly — API Key Needed", "Please click '🔑 API Key' first so Molly can answer you!")
            return

        self.listening = True
        self.stop_voice_event.clear()
        self.talk_btn.config(text="⏹️ Stop Mic", bg="#d64545")
        self.status_badge.config(text="🎙️ Listening...", bg=ACCENT_CORAL)

        def _mic_worker():
            try:
                rec = sr.Recognizer()
                rec.dynamic_energy_threshold = True
                with sr.Microphone() as source:
                    rec.adjust_for_ambient_noise(source, duration=0.5)
                    audio = rec.listen(source, timeout=8, phrase_time_limit=15)
                if not self.stop_voice_event.is_set():
                    heard = rec.recognize_google(audio).strip()
                    if heard:
                        self.ui_queue.put(("heard", heard))
            except sr.WaitTimeoutError:
                self.ui_queue.put(("status_note", "Didn't hear speech — click 🎙️ Talk to try again."))
            except sr.UnknownValueError:
                self.ui_queue.put(("status_note", "Couldn't quite catch that — try speaking a little closer!"))
            except Exception as exc:
                self.ui_queue.put(("error", f"Microphone error: {exc}"))
            finally:
                self.ui_queue.put(("voice_done", ""))

        threading.Thread(target=_mic_worker, daemon=True).start()

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "reply":
                    self._append_chat("🤖 Molly", "molly_name", payload)
                elif kind == "heard":
                    self._dispatch_prompt(payload)
                elif kind == "status_note":
                    self._append_system(payload)
                elif kind == "error":
                    self._append_system(f"Error: {payload}")
                elif kind == "voice_done":
                    self.listening = False
                    self.talk_btn.config(text="🎙️ Talk", bg=ACCENT_CORAL)
                    if not self.busy:
                        self.status_badge.config(text="✨ Ready", bg=ACCENT_TEAL)
                elif kind == "idle":
                    self.busy = False
                    self.send_btn.config(state=tk.NORMAL)
                    if not self.listening:
                        self.status_badge.config(text="✨ Ready", bg=ACCENT_TEAL)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _open_key_dialog(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("🔑 Molly — API Key Setup")
        win.geometry("480x285")
        win.configure(bg=BG_CARD)
        win.transient(self.root)
        win.grab_set()

        tk.Label(win, text="Connect Molly to Google Gemini", font=("Segoe UI", 12, "bold"), fg=ACCENT_GOLD, bg=BG_CARD).pack(pady=(14, 4))

        tk.Label(win, text="Google Gemini API Key (Required):", font=("Segoe UI", 9, "bold"), fg=TEXT_LIGHT, bg=BG_CARD).pack(anchor="w", padx=24, pady=(6, 2))
        g_var = tk.StringVar(value=_load_key())
        tk.Entry(win, textvariable=g_var, width=52, show="•", bg=BG_CHAT, fg=TEXT_LIGHT, insertbackground=ACCENT_GOLD, relief=tk.FLAT).pack(padx=24, ipady=5)

        tk.Label(win, text="OpenAI API Key (Optional — for cloud 'nova' voice):", font=("Segoe UI", 9), fg=TEXT_MUTED, bg=BG_CARD).pack(anchor="w", padx=24, pady=(10, 2))
        o_var = tk.StringVar(value=os.getenv("OPENAI_API_KEY", ""))
        tk.Entry(win, textvariable=o_var, width=52, show="•", bg=BG_CHAT, fg=TEXT_LIGHT, insertbackground=ACCENT_GOLD, relief=tk.FLAT).pack(padx=24, ipady=5)

        link = tk.Label(win, text="🌐 Get a free Gemini API key from Google AI Studio", font=("Segoe UI", 9, "underline"), fg="#6ec1e4", bg=BG_CARD, cursor="hand2")
        link.pack(pady=(10, 12))
        link.bind("<Button-1>", lambda _e: webbrowser.open("https://aistudio.google.com/apikey"))

        row = tk.Frame(win, bg=BG_CARD)
        row.pack()

        def _save():
            _save_keys(g_var.get(), o_var.get())
            self._init_backend()
            win.destroy()

        self._btn(row, "💾 Save & Connect", ACCENT_TEAL, "#22a396", _save, fg="#141624").pack(side=tk.LEFT, padx=6)
        self._btn(row, "Cancel", BTN_SLATE, "#2d3250", win.destroy).pack(side=tk.LEFT, padx=6)

    def _on_close(self) -> None:
        self.stop_voice_event.set()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    MollyGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
