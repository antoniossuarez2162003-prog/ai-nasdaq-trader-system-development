"""JARVIS Research HQ: one worker registry, task store, message bus and approval inbox for both research
departments (Kraken Perpetuals and AI NASDAQ Trader).

The HQ keeps its own SQLite database. It never writes to the live JARVIS ``jarvis.db``; that database is only ever
opened read-only to read the shared emergency stop. Departments are run as subprocesses with their own interpreters,
so the two trading engines stay independent: this package imports neither department.
"""
