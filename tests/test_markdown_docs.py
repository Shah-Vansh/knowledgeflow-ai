from mcp_server import markdown_docs as md


def test_markdown_is_parsed_into_blocks():
    blocks = md.to_blocks("# Title\n\nSome **bold** and *italic* text\ncontinued.\n\n- one\n- two\n\n1. first\n\n"
                          "| Name | Score |\n|---|---|\n| Ana | 9 |\n| Ben |\n")
    assert [b.kind for b in blocks] == ["heading", "paragraph", "bullet", "bullet", "numbered", "table"]
    assert blocks[0].level == 1 and blocks[0].text == "Title"
    assert blocks[1].text == "Some bold and italic text continued."
    bold, italic = blocks[1].spans
    assert (bold.start, bold.end, bold.bold) == (5, 9, True)
    assert (italic.start, italic.end, italic.italic) == (14, 20, True)
    assert blocks[5].rows == [["Name", "Score"], ["Ana", "9"], ["Ben", ""]]


def test_links_and_utf16_offsets():
    text, spans = md.parse_inline("😀 see [docs](https://example.com) now")
    assert text == "😀 see docs now"
    assert spans[0].link == "https://example.com"
    assert (spans[0].start, spans[0].end) == (7, 11)        # the emoji is 2 UTF-16 units


def test_text_requests_insert_in_order_and_style_paragraphs():
    blocks = md.to_blocks("## Plan\n\n- **Ship** it")
    requests, end = md.text_requests(blocks, 1)
    inserts = [r["insertText"] for r in requests if "insertText" in r]
    assert inserts == [{"location": {"index": 1}, "text": "Plan\n"}, {"location": {"index": 6}, "text": "Ship it\n"}]
    assert end == 14
    styles = [r["updateParagraphStyle"]["paragraphStyle"]["namedStyleType"] for r in requests if "updateParagraphStyle" in r]
    assert styles == ["HEADING_2", "NORMAL_TEXT"]
    assert any("createParagraphBullets" in r for r in requests)
    bold = [r["updateTextStyle"] for r in requests if "updateTextStyle" in r and r["updateTextStyle"]["textStyle"].get("bold")]
    assert bold[0]["range"] == {"startIndex": 6, "endIndex": 10}


def test_table_cells_are_filled_last_to_first_with_a_bold_header():
    table = {"startIndex": 10, "table": {"tableRows": [
        {"tableCells": [{"content": [{"startIndex": 12}]}, {"content": [{"startIndex": 14}]}]},
        {"tableCells": [{"content": [{"startIndex": 17}]}, {"content": [{"startIndex": 19}]}]},
    ]}}
    requests = md.table_fill_requests(table, [["Name", "Score"], ["Ana", "9"]])
    inserts = [r["insertText"]["location"]["index"] for r in requests if "insertText" in r]
    assert inserts == [19, 17, 14, 12]
    bold_ranges = [r["updateTextStyle"]["range"] for r in requests
                   if "updateTextStyle" in r and r["updateTextStyle"]["textStyle"].get("bold")]
    assert {"startIndex": 12, "endIndex": 16} in bold_ranges and {"startIndex": 14, "endIndex": 19} in bold_ranges


def test_a_google_doc_reads_back_as_markdown():
    document = {"lists": {"l1": {"listProperties": {"nestingLevels": [{"glyphSymbol": "●"}]}}}, "body": {"content": [
        {"paragraph": {"paragraphStyle": {"namedStyleType": "HEADING_1"}, "elements": [{"textRun": {"content": "Plan\n"}}]}},
        {"paragraph": {"bullet": {"listId": "l1"}, "elements": [{"textRun": {"content": "Ship\n", "textStyle": {"bold": True}}}]}},
        {"table": {"tableRows": [
            {"tableCells": [{"content": [{"paragraph": {"elements": [{"textRun": {"content": "A\n"}}]}}]}]},
            {"tableCells": [{"content": [{"paragraph": {"elements": [{"textRun": {"content": "1|2\n"}}]}}]}]}]}},
    ]}}
    assert md.doc_to_markdown(document) == "# Plan\n\n- **Ship**\n\n| A |\n|---|\n| 1\\|2 |"
