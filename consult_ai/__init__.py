"""Consultancy workflow assistant.

Two jobs a solo consultant does every week, turned into repeatable workflows:

* intake form -> structured client brief -> draft proposal
* meeting notes -> action items, decisions, open questions -> follow-up email draft

Everything works offline with rule-based extraction. Set LLM_PROVIDER=anthropic
or LLM_PROVIDER=openai (with your own key) to let a model read free-form text.
"""

__version__ = "0.1.0"
