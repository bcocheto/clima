"""Trabalho em thread com o resultado entregue na thread principal (só GLib, sem GTK)."""
import threading

from gi.repository import GLib


def main_thread(fn, *args):
    GLib.idle_add(lambda: (fn(*args), False)[1])


def em_thread(trabalho, ok, erro):
    def run():
        try:
            resultado = trabalho()
        except Exception as e:  # rede, JSON, etc.
            main_thread(erro, e)
            return
        main_thread(ok, resultado)

    threading.Thread(target=run, daemon=True).start()
