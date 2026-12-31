from html.parser import HTMLParser
from plone.app.contenttypes.indexers import SearchableText
from plone.indexer.decorator import indexer
from plone.restapi import HAS_PLONE_6
from plone.restapi.behaviors import IBlocks
from plone.restapi.blocks import visit_blocks
from plone.restapi.blocks import visit_subblocks
from plone.restapi.interfaces import IBlockSearchableText
from typing import List
from zope.component import adapter
from zope.component import queryMultiAdapter
from zope.globalrequest import getRequest
from zope.interface import implementer
from zope.publisher.interfaces.browser import IBrowserRequest

import re


@implementer(IBlockSearchableText)
@adapter(IBlocks, IBrowserRequest)
class TextBlockSearchableText:
    """Searchable Text indexer for Text (DraftJS) blocks."""

    def __init__(self, context, request):
        self.context = context
        self.request = request

    def __call__(self, value):
        result = ""
        for paragraph in value.get("text", {}).get("blocks", {}):
            text = paragraph["text"]
            result = " ".join((result, text))
        return result


@implementer(IBlockSearchableText)
@adapter(IBlocks, IBrowserRequest)
class TableBlockSearchableText:
    """Searchable Text indexer for Table blocks."""

    def __init__(self, context, request):
        self.context = context
        self.request = request

    def __call__(self, value):
        table = value.get("table", {})
        if not table:
            return ""
        result = ""
        for row in table.get("rows", []):
            for cell in row.get("cells", []):
                for paragraph in cell.get("value", {}).get("blocks", {}):
                    text = paragraph["text"]
                    result = " ".join((result, text))
        return result


@implementer(IBlockSearchableText)
@adapter(IBlocks, IBrowserRequest)
class SlateTextIndexer:
    """Searchable Text indexer for Slate blocks."""

    def __init__(self, context, request):
        self.context = context
        self.request = request

    def __call__(self, block):
        block = block or {}
        # BBB compatibility with slate blocks that used the "plaintext" field
        return block.get("plaintext", "")


@implementer(IBlockSearchableText)
@adapter(IBlocks, IBrowserRequest)
class PlateTextIndexer:
    """Searchable Text indexer for plate blocks."""

    def __init__(self, context, request):
        self.context = context
        self.request = request

    def __call__(self, block) -> str:
        texts = [self.extract_plate_text(block["value"])]
        for subblock in visit_subblocks(self.context, block):
            texts.append(extract_text(subblock, self.context, self.request))
        result = text_strip(texts)
        return result

    def extract_plate_text(self, value) -> str:
        if isinstance(value, list):
            return " ".join(self.extract_plate_text(item) for item in value)
        elif isinstance(value, dict):
            if "@type" in value:
                # sub-block, will be processed via visit_blocks
                return ""
            texts = []
            for key in ("text", "children"):
                if key in value:
                    texts.append(self.extract_plate_text(value[key]))
            return " ".join(texts)
        elif isinstance(value, str):
            return value.strip()
        return ""


# Markup: a tag, an end tag, a comment or a doctype.
MARKUP = re.compile(r"<[a-zA-Z/!]")

# The elements that part words: HTML's block-level elements, and br.
WORD_BREAKS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "br",
        "dd",
        "details",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "summary",
        "table",
        "tbody",
        "td",
        "tfoot",
        "th",
        "thead",
        "tr",
        "ul",
    }
)


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in WORD_BREAKS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in WORD_BREAKS:
            self.parts.append(" ")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_words(html: str) -> str:
    """The words of `html`, as a person reads them: a block element or a line
    break parts words, any other element runs on with the text around it (so
    a bold syllable or a link stays inside its word), entities are decoded,
    and tags and attributes are not words."""
    parser = _HTMLText()
    parser.feed(html)
    parser.close()
    return " ".join("".join(parser.parts).split())


def extract_text(block, obj, request):
    """Extract text information from a block.

    This function tries the following methods, until it finds a result:
        1. searchableText attribute
        2. Server side adapter
        3. Subblocks

    The decision to use the server side adapter before the subblocks traversal
    allows addon developers to choose this implementation when they want a
    more granular control of the indexing.

    :param block: Dictionary with block information.
    :param obj: Context to be used to get a IBlockSearchableText.
    :param request: Current request.
    :returns: A string with text found in the block.
    """
    block_type = block.get("@type", "")
    # searchableText is the conventional way of storing
    # searchable info in a block
    searchableText = block.get("searchableText", "")
    if searchableText:
        # A block may store its searchable text as HTML (for example, marking
        # each field, so the same value can be translated): its words are
        # indexed, not its tags or attributes. Plain text is indexed as it is.
        if MARKUP.search(searchableText):
            return html_to_words(searchableText)
        return searchableText
    # Use server side adapters to extract the text data
    adapter = queryMultiAdapter((obj, request), IBlockSearchableText, name=block_type)
    result = adapter(block) if adapter is not None else ""
    return result


def get_blocks_text(obj) -> List[str]:
    """Extract text to be used by the SearchableText index in the Catalog."""
    request = getRequest()
    texts = []
    for block in visit_blocks(obj, obj.blocks):
        texts.append(extract_text(block, obj, request))
    return texts


def text_strip(text_list):
    return " ".join([text.strip() for text in text_list if text.strip()])


if HAS_PLONE_6:
    # In Plone 6, uses IDynamicTextIndexExtender to index block texts.
    # This ensures that indexing with plone.textindexer continues to work. See:
    # https://github.com/plone/plone.restapi/issues/1744
    from plone.app.dexterity import textindexer

    @implementer(textindexer.IDynamicTextIndexExtender)
    @adapter(IBlocks)
    class BlocksSearchableTextExtender:
        def __init__(self, context):
            self.context = context

        def __call__(self):
            return text_strip(get_blocks_text(self.context))

else:
    # BBB: Plone 5.2 does not have plone.app.dexterity.textindexer.
    # So we need to index with plone.indexer.
    @indexer(IBlocks)
    def SearchableText_blocks(obj):
        blocks_text = get_blocks_text(obj)
        # Extract text using the base plone.app.contenttypes indexer
        std_text = SearchableText(obj)
        return text_strip([std_text] + blocks_text)
