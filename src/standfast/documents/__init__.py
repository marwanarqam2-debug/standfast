"""Document generation: contracts, invoices, quotes, notes, certificates.

Documents are derived from the records every time they are rendered,
so they can never disagree with the system of record. Rendering is
deterministic for a given record, company profile and issue date;
HTML output escapes every interpolated value.
"""
