import httpx
import pytest
from conftest import WORKSPACE, in_block, in_page, in_source, make_id, short_id, url

from notion_mirror.notion.client import FatalNotionError
from notion_mirror.notion.tree import Walk


def page_tag(number: int) -> str:
    """Return the tag of a sub-page."""
    return f'<page url="{url(number)}">P</page>\n'


def database_tag(number: int) -> str:
    """Return the tag of a database."""
    return f'<database url="{url(number)}">D</database>\n'


@pytest.fixture
def read(client):
    """Return a function that walks and gives back the entries, by number."""

    def run(*numbers: int, exclude: tuple[int, ...] = ()) -> tuple[Walk, dict[int, dict]]:
        """Read the given items, or everything. Return the walk and the entries."""
        entries = {}
        walk = Walk(
            client,
            exclude=[short_id(number) for number in exclude],
            on_entry=lambda entry: entries.update({int(entry["id"][:8], 16): entry}),
        )
        if numbers:
            walk.read_only([short_id(number) for number in numbers])
        else:
            walk.read_everything()
        assert walk.seen == {entry["id"] for entry in entries.values()}
        return walk, entries

    return run


def test_everything_below_the_top_pages(notion, read):
    """Search only returns the top page. The walk finds all others."""
    notion.page(1, WORKSPACE, page_tag(2) + database_tag(10), search=True)
    notion.page(2, in_page(1), page_tag(3))
    notion.page(3, in_page(2))
    notion.database(10, in_page(1), rows=[notion.page(20, in_source(11), page_tag(21))])
    notion.page(21, in_page(20))
    notion.page(30, in_source(11))
    notion.objects[f"/data_sources/{short_id(11)}/templates"]["templates"] = [{"id": make_id(30)}]

    walk, entries = read()

    assert walk.errors == []
    assert walk.counts == {"page": 4, "database": 1, "row": 1, "template": 1}
    parents = {number: entry["parent_item"] for number, entry in entries.items()}
    assert parents == {
        1: None,
        2: short_id(1),
        3: short_id(2),
        11: short_id(1),
        20: short_id(11),
        21: short_id(20),
        30: short_id(11),
    }
    assert entries[11]["rows"] == [short_id(20)]
    assert entries[11]["database"]["id"] == make_id(10)


def test_each_item_is_read_once(notion, read):
    """Also when several tags, or a loop, lead to it."""
    notion.page(1, WORKSPACE, page_tag(2) * 2, search=True)
    notion.page(2, in_page(1), page_tag(1), search=True)
    read()
    assert notion.requests.count(f"/pages/{short_id(1)}/markdown") == 1
    assert notion.requests.count(f"/pages/{short_id(2)}/markdown") == 1


def test_rows_are_not_retrieved_again(notion, read):
    """The query already returned the properties of the rows."""
    notion.database(10, WORKSPACE, rows=[notion.page(20, in_source(11))], search=True)
    _, entries = read()
    assert set(entries) == {11, 20}
    assert f"/pages/{short_id(20)}" not in notion.requests


def test_items_that_only_search_knows(notion, read):
    """The parent of page 5 isn't shared. Page 6 is below it, and Search knows both."""
    notion.page(5, in_page(4), page_tag(6), search=True)
    notion.page(6, in_page(5), search=True)
    _, entries = read()
    assert {number: entry["parent_item"] for number, entry in entries.items()} == {
        5: short_id(4),
        6: short_id(5),
    }


@pytest.mark.parametrize("numbers", [(), (20, 30)])
def test_template_that_its_database_did_not_lead_to(notion, read, numbers):
    """Search and `PAGE` give a template before its database. It looks like a row."""
    row = notion.page(20, in_source(11), search=True)
    notion.page(30, in_source(11), search=True)
    notion.database(10, in_page(4), rows=[row], search=True)
    notion.objects[f"/data_sources/{short_id(11)}/templates"]["templates"] = [{"id": make_id(30)}]
    walk, entries = read(*numbers)
    assert walk.errors == []
    assert entries[20]["kind"] == "row"
    assert entries[30]["kind"] == "template"
    assert notion.requests.count(f"/data_sources/{short_id(11)}") == 1
    assert notion.requests.count(f"/data_sources/{short_id(11)}/templates") == 1


def test_query(notion, read):
    """All properties, in the order of the first view that shows this data source."""
    sorts = [{"property": "Done", "direction": "descending"}]
    notion.database(10, WORKSPACE, search=True)
    notion.view(10, 40, source=99, sorts=[{"property": "Other"}])
    notion.view(10, 41, source=11, sorts=sorts)
    _, entries = read()
    assert notion.queries == [{"page_size": 100, "sorts": sorts, "properties": ["title", "a%3Ab"]}]
    assert entries[11]["view"]["id"] == make_id(41)


@pytest.mark.parametrize("is_shared", [True, False])
def test_linked_database(notion, read, is_shared):
    """A linked database doesn't replace the original, and is skipped if that one isn't shared."""
    notion.page(1, WORKSPACE, database_tag(10) + database_tag(12), search=True)
    notion.database(10, in_page(1), rows=[notion.page(20, in_source(11))])
    notion.database(12, in_page(1))
    notion.objects[f"/databases/{short_id(12)}"]["data_sources"] = [{"id": make_id(11)}]
    if not is_shared:
        del notion.objects[f"/databases/{short_id(10)}"]
        del notion.objects[f"/data_sources/{short_id(11)}"]
    walk, entries = read()
    assert walk.errors == []
    assert set(entries) == ({1, 11, 20} if is_shared else {1})
    assert walk.counts["database"] == (1 if is_shared else 0)
    if is_shared:
        assert entries[11]["database"]["id"] == make_id(10)


def test_query_without_sort(notion, read):
    """Without a sort in the view, rows are sorted by title, then by creation time."""
    notion.database(10, WORKSPACE, search=True)
    read()
    assert [sort.get("property") or sort["timestamp"] for sort in notion.queries[0]["sorts"]] == [
        "Name",
        "created_time",
    ]


def test_failed_item(notion, read):
    """An error in one item doesn't stop the others, but it's reported."""
    notion.page(1, WORKSPACE, page_tag(2) + page_tag(3), search=True)
    notion.page(2, in_page(1))
    notion.page(3, in_page(1))
    notion.objects[f"/pages/{short_id(2)}/markdown"] = httpx.Response(400, json={"code": "bad"})
    walk, entries = read()
    assert set(entries) == {1, 3}
    assert len(walk.errors) == 1
    assert short_id(2) in walk.errors[0]


def test_not_shared_or_deleted(notion, read):
    """Items that aren't shared or are in the trash are skipped, without error."""
    notion.page(1, WORKSPACE, page_tag(2) + database_tag(10) + page_tag(3), search=True)
    notion.page(3, in_page(1), in_trash=True)
    walk, entries = read()
    assert set(entries) == {1}
    assert walk.errors == []


def test_refused_token_stops_the_run(notion, read):
    """A fatal error in a worker thread ends the whole walk."""
    notion.page(1, WORKSPACE, search=True)
    notion.objects[f"/pages/{short_id(1)}/markdown"] = httpx.Response(401, json={})
    with pytest.raises(FatalNotionError):
        read()


def test_page_in_a_block(notion, read):
    """No extra call to know where the page is."""
    notion.page(1, WORKSPACE, page_tag(2), search=True)
    notion.page(2, in_block(50))
    walk, entries = read()
    assert entries[2]["parent_item"] == short_id(1)
    assert walk.moved == {}
    assert not [path for path in notion.requests if path.startswith("/blocks")]


def test_page_in_a_synced_block(notion, read):
    """Both pages contain the block. It belongs to page 3."""
    notion.page(1, WORKSPACE, page_tag(2), search=True)
    notion.page(3, WORKSPACE, page_tag(2), search=True)
    notion.page(2, in_block(50))
    notion.block(50, "column", in_block(51))
    notion.block(51, "synced_block", in_page(3))
    walk, _ = read()
    assert walk.moved == {short_id(2): short_id(3)}


def test_only_some_pages(notion, read):
    """Only the given page and what's really below it."""
    notion.page(1, WORKSPACE, page_tag(2) + page_tag(3), search=True)
    notion.page(2, in_page(1), page_tag(4) + database_tag(10))
    notion.page(3, in_page(1))
    notion.page(4, in_page(2))
    notion.database(10, in_page(3))  # Page 2 only shows a view of it.
    _, entries = read(2)
    assert set(entries) == {2, 4}


@pytest.mark.parametrize("number", [10, 11])
def test_only_one_database(notion, read, number):
    """With the ID of the database or of its data source."""
    notion.database(10, in_page(1), rows=[notion.page(20, in_source(11))])
    notion.objects[f"/pages/{short_id(number)}"] = httpx.Response(400, json={})
    _, entries = read(number)
    assert set(entries) == {11, 20}


def test_only_one_row(notion, read):
    """A page in a database is read as a row."""
    notion.database(10, in_page(1))
    notion.page(20, in_source(11))
    _, entries = read(20)
    assert entries[20]["kind"] == "row"


def test_unknown_page(notion, read):
    """A given page that can't be found stops the run."""
    with pytest.raises(FatalNotionError, match="isn't shared"):
        read(1)


@pytest.mark.parametrize("excluded_database", [10, 11])
def test_exclude(notion, read, excluded_database):
    """Also when Search or a linked view leads to an item below an excluded one."""
    notion.page(1, WORKSPACE, page_tag(2) + database_tag(10) + database_tag(12), search=True)
    notion.page(2, in_page(1), page_tag(3))
    notion.page(3, in_page(2), page_tag(4))
    notion.page(4, in_page(3), search=True)
    notion.database(10, in_page(1), rows=[notion.page(20, in_source(11), search=True)])
    notion.database(12, in_page(3))
    walk, entries = read(exclude=(2, excluded_database))
    assert set(entries) == {1}
    assert walk.errors == []
