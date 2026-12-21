"""DryAlex — self-hosted OpenAlex subset for sovereign literature discovery.

Invariant: DryAlex is a discovery *proposer*, never an identity authority.
Every served record carries explicit ``data_provenance``; ledger admission
still requires the Stage 0 live fact-check gate (Crossref/PubMed/arXiv).
"""

__all__ = ["__version__"]
__version__ = "0.1.0"
