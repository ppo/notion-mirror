<table-of-contents color="gray" />

## Callouts

<callout icon="🙂" color="yellow_bg">
Callout with an icon, a yellow background and a [link to a page]({{Lists}})
</callout>

<callout icon="💡">
Callout with more content

- Bullet in a callout, with a mention: <mention type="database" url="{{Relations}}" />

Last paragraph in a callout
</callout>

## Quotes

> Plain quote, with a mention of a page that isn't shared: <mention url="{{Not Shared}}" />

<quote color="purple_bg">
Quote with a purple background

- Bullet in a quote
</quote>

## Columns

<columns>
<column ratio="30">
Left column, with a [link to the parent page]({{Shared}})
</column>
<column ratio="70">
Right column

- Bullet in a column
</column>
</columns>

## Divider

---

## Synced Blocks

Reference to a block of another page:

<synced-block-reference url="{{Text#1}}"></synced-block-reference>

Reference to a block of a page that isn't shared:

<synced-block-reference url="{{Not Shared#1}}"></synced-block-reference>

## Bookmarks and Embed

<bookmark source="https://example.com/">Bookmark with a caption</bookmark>

<bookmark source="https://example.org/" />

<embed source="https://example.com/">Embed with a caption</embed>

## Files

![External image](https://placehold.co/600x400.png)

Two uploaded images with the same name, and a PDF:

[[image.png]]
[[other/image.png]]
[[document.pdf]]
