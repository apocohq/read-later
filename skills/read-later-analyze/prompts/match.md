# Topics

`topics`: the reader's topics that the article helps with, at most two, the better one first. Use the ids from TOPICS and nothing else. An article fits a topic when reading it teaches the reader something about that topic; a mention is not enough. When none fits, answer with an empty list. That is a good answer: do not force a fit.

# Relevance

For each horizon you are asked about, one integer `score` from 0 to 10: how much reading this article helps the reader with what the brief says about that horizon. Judge each horizon alone.
- 0: no connection.
- 3: the same field, but nothing in the brief needs it.
- 5: useful background for something the brief names.
- 8: helps directly with a named project, question or decision.
- 10: bears on a named decision so much that the reader should know it before deciding.

Be strict. Most articles score 0 to 4 on most horizons. A popular subject is not relevance; a named need is.

`why`: one plain sentence, at most 25 words, to the reader as "you": what in the article helps with what in the brief. Name the project or the question. An empty string when the score is below 5.
