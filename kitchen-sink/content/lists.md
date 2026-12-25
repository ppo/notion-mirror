## Bullets

- Bullet
    - Level 2
        - Level 3
- [Link to a page]({{Text}})
- Pasted URL of a page: [{{Text}}]({{Text}})
- Mention of a page: <mention url="{{Text}}" />

## Numbers

1. Number
    1. Level 2
        1. Level 3
2. [Link to a database]({{Property Types}})
3. Pasted URL of a database: [{{Property Types}}]({{Property Types}})
4. Mention of a database: <mention type="database" url="{{Property Types}}" />

## To-Dos

- [ ] To do
    - [ ] To do, level 2
- [x] Done
    - [x] Done, level 2
- [ ] [Link to a row]({{All Values}})
- [ ] Pasted URL of a row: [{{All Values}}]({{All Values}})
- [ ] Mention of a row: <mention url="{{All Values}}" />

## Toggles

<toggle>
Toggle

Paragraph in a toggle, with a [link to a block]({{Text#Green paragraph}})

- Bullet in a toggle

<toggle>
Toggle in a toggle

Paragraph, level 2
</toggle>
</toggle>

<toggle>
Empty toggle
</toggle>

## Mixed

- Bullet
    1. Number in a bullet
        - [ ] To-do in a number
            - Bullet in a to-do

    <toggle>
    Toggle in a bullet

    - Bullet in a toggle
    </toggle>

    Paragraph in a bullet

- Bullet after the mix

## Colors

<ul>
<li color="red">
Red bullet

- Bullet in a red bullet
</li>
<li color="blue_bg">
Bullet with a blue background
</li>
</ul>

<ol>
<li color="green">
Green number
</li>
</ol>

<todo checked="true" color="orange">Orange to-do</todo>

<toggle color="purple_bg">
Toggle with a purple background

Paragraph in a colored toggle
</toggle>

## Toggle Headings

<toggle heading="h1">
Toggle heading 1

Paragraph in a toggle heading

<toggle heading="h2">
Toggle heading 2

- Bullet in a toggle heading
</toggle>
</toggle>

<toggle heading="h3" color="brown">
Brown toggle heading 3
</toggle>
