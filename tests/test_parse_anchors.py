"""Anchored units: the first H1 is the document title, not a section.

Regression for the evaluation baseline finding: a ``# 文档名`` unit became
``§ 文档名`` and outranked the real clauses of that document, so citations
pointed at the title instead of the section that answered the question.
"""

from __future__ import annotations

from kb.knowledge.ingest.chunk import chunk_pages
from kb.knowledge.ingest.parse import Page, _markdown_pages


class TestMarkdownTitleHandling:
    def test_first_h1_is_not_a_section(self) -> None:
        text = "# 教师评优办法\n\n## 1 适用范围\n\n适用于全体在编教师。\n"
        pages = _markdown_pages(text)
        anchors = [page.anchor for page in pages]
        assert "§ 教师评优办法" not in anchors
        assert anchors == ["§1 适用范围"]
        assert "适用于全体在编教师" in pages[0].text

    def test_h1_is_dropped_but_later_h1_stays(self) -> None:
        """Only the *first* H1 is the title; a later one is a real section."""
        text = "# 文档标题\n\n## 1 第一节\n\n正文一。\n\n# 附录\n\n附录内容。\n"
        pages = _markdown_pages(text)
        anchors = [page.anchor for page in pages]
        assert anchors == ["§1 第一节", "§ 附录"]

    def test_preamble_before_first_subheading_is_kept(self) -> None:
        text = "# 标题\n\n导语段落。\n\n## 1 第一节\n\n正文。\n"
        pages = _markdown_pages(text)
        assert [page.anchor for page in pages] == ["¶0", "§1 第一节"]
        assert "导语段落" in pages[0].text

    def test_no_h1_keeps_every_heading(self) -> None:
        text = "## 1 第一节\n\n正文一。\n\n## 2 第二节\n\n正文二。\n"
        pages = _markdown_pages(text)
        assert [page.anchor for page in pages] == ["§1 第一节", "§2 第二节"]

    def test_document_with_only_a_title_falls_back_to_one_unit(self) -> None:
        text = "# 只有标题\n"
        pages = _markdown_pages(text)
        assert [page.anchor for page in pages] == ["¶1"]
        assert "只有标题" in pages[0].text

    def test_chunks_from_title_page_never_carry_title_anchor(self) -> None:
        """End-to-end through chunking: no chunk is anchored at the title."""
        text = "# 教师评优办法\n\n## 4 公示与申诉\n\n评审结果公示 5 个工作日。\n"
        chunks = chunk_pages(_markdown_pages(text))
        assert chunks
        assert all(chunk.anchor != "§ 教师评优办法" for chunk in chunks)


class TestPageDataclass:
    def test_page_defaults(self) -> None:
        page = Page(no=None, anchor="§1", text="x")
        assert page.no is None and page.anchor == "§1"
