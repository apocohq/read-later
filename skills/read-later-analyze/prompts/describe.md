# Content type, author, companies and people

`contentType`, one of: `article`, `paper`, `announcement`, `news`, `tutorial`, `opinion`, `reference`, `thread`, `transcript`, `video`, `podcast`, `not-an-article`.

`by`: who stands behind the piece.
- `people`: the authors, at most three, as the page names them. `affiliation` is the company or institution the author works for, only when the page or its address says so; otherwise an empty string. Never fill it from what you remember about a person: people change jobs.
- `publisher`: the company or institution that publishes the piece on its own site (the vendor on its own blog, the university on its own page), by its usual name. Empty for a personal site, and for a platform that hosts other people's writing (Medium, Substack, YouTube, GitHub, arXiv, X).

`about`: the companies and the people the piece is mainly about, at most four of each, the most important first. Not everything it mentions: leave a name out when the piece would say the same without it. Empty lists are normal. Do not repeat an author here only because they wrote it.

`ownProduct`: `true` when the author's company or the publisher writes about something it sells or offers itself. Otherwise `false`.

Names: the short usual form (`Anthropic`, not `Anthropic PBC`), a product's maker instead of the product.
