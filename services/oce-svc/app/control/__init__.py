"""The control API `/v1` (R91): what any service may configure and start in oce-svc. docs/OCE-API.md is its document.

auth.py and errors.py guard and shape every call; the other modules hold one part of the API each, with functions
that the bootstrap file (bootstrap.py) uses too.
"""
