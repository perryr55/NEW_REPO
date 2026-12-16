# Saving notes to Notion (use Hermes's Notion skill)

Setup (once, by the user): a Notion integration token in `~/.hermes/.env` as
`NOTION_API_KEY`, and one Notion page shared with the integration (page menu ...
-> Connect to -> the integration). Without sharing, Notion answers 404.

Database "Reading Notes" (create it once under the shared page, then reuse it;
its URL is returned by record_note_export as notion_database):
- Name: title (the article title)
- Source: select (the newsletter)
- Link: url (the article link)
- Date: date (the newsletter's date)
- Topics: multi_select (1-3 topics)
- Kind: select (full, fetched, teaser, partial)

One page per article. Page body: the clean_notes from check_notes, as headings
and bulleted lists. If read_item shows notion_page, update that page.
After creating or updating: record_note_export(item_id, notion_url, notes,
database_url). Never paste the whole article.