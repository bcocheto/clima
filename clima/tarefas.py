"""Entrega na thread principal o resultado de trabalho feito em outra (só GLib, sem GTK)."""
from gi.repository import GLib


def main_thread(fn, *args):
    GLib.idle_add(lambda: (fn(*args), False)[1])
