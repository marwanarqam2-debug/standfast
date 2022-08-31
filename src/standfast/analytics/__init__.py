"""Analytics: read-only reporting over the operational data.

One package for every report -- operational, purchasing, workshop,
yard, safety, maintenance, metrics and the revenue/utilisation
analytics -- replacing the scattered ``*_reports`` modules. Reports
derive everything from the tables the write paths maintain; there
are no cached counters to drift.
"""
