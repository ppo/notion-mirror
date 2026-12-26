Test page of notion-mirror, created by a script. It contains all that must be done by hand.

## 1. Before You Run the Tool

Do this each time that the script ran.

### Access

Give the “Dev data repo” [connection access](https://app.notion.com/developers/connections/) to this page, if it doesn't have it yet.

### Link Preview

Copy the link of an issue: [Claude Code issues](https://github.com/anthropics/claude-code/issues)

- [ ] Paste it below, and choose the preview.

<p />

### Callout Icon

- [ ] Change the icon of this callout: upload `kitchen-sink/files/other/image.png`.

<callout icon="🖼️">
Callout with an uploaded icon
</callout>

### Database

- [ ]  Add a template with a line of text.
- [ ]  Add a Button property.

[[manual-database.yaml]]

---

## 2. After You Ran the Tool

Do this, then run the tool again and check `files/`.

### Replaced Image

- [ ] Replace this image by `kitchen-sink/files/replacement/image.png`. The old file must be gone.

[[to-replace.png]]

### Deleted Image

- [ ] Delete this image. Its file must be gone.

[[to-delete.png]]

### Replaced Image That Other Pages Use

- [ ] Replace this image by `kitchen-sink/files/replacement/image.png`, which has the same name. The old file must stay.

[[image.png]]
