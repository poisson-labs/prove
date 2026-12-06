# What `sweep --try` printed before named cases

`printed.json` holds what three plain trials printed with the code of main at 35606d3: `--json`,
the text, and a design the power check refuses under `--json`. `test_lr_m5_one_conversation.py`
holds this build's output to it: the document gains `in_spec` and nothing else, the text is
the same bytes but for the duration, the refusal is the same document.

The folder the commands ran in is written `{root}`. `print_main.py` printed it:

    PYTHONPATH=src:tests python tests/fixtures/try-main-35606d3/print_main.py
