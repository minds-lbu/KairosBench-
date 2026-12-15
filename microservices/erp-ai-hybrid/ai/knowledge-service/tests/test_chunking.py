from chunking import chunk


def test_short_text_is_one_chunk():
    assert chunk("just one paragraph") == ["just one paragraph"]


def test_blank_lines_split_paragraphs_and_pack_to_size():
    text = "\n\n".join(["a" * 400, "b" * 400, "c" * 100])
    chunks = chunk(text, size=600)
    # first two 400-char paras don't fit together (800 > 600) -> separate chunks
    assert len(chunks) == 2
    assert chunks[0] == "a" * 400
    assert chunks[1].startswith("b" * 400)


def test_whitespace_only_paragraphs_are_dropped():
    assert chunk("real\n\n   \n\nalso real") == ["real\n\nalso real"]


def test_empty_text_yields_no_chunks():
    assert chunk("") == []
