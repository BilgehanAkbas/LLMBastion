# Word lists

`tr_50k.txt` and `en_50k.txt` are the 50,000 most frequent Turkish and English
word forms (`word count` per line) from FrequencyWords by Hermit Dave
(https://github.com/hermitdave/FrequencyWords, `content/2018/`), built from the
OpenSubtitles 2018 corpus (http://opus.nlpl.eu/OpenSubtitles2018.php).

License: CC BY-SA 4.0 (https://creativecommons.org/licenses/by-sa/4.0/), as
stated for the content in the FrequencyWords README. These two files are
distributed unchanged under that license; the rest of LLMBastion is not.

Used at runtime by the `unsupported_input` rule when `UNSUPPORTED_WORD_LIST` is
on (the default): a message whose words are all, but at most one, in the model
vocabulary or these lists (4+ letters) is not refused as unsupported. Scores
are not affected. The files are pinned by sha256 in
`app/guards/input/word_list.py`; see docs/UNSUPPORTED_WORD_LIST_ACCEPTANCE.md.
They are not training data.
