<synced-block>
Original of a synced block, with a reference in another page
</synced-block>

# Heading 1

Text with <b>bold</b>, <i>italic</i>, <u>underline</u> and <s>strikethrough</s>.

Text with <b><i>bold italic</i></b> and `inline code`.

First line\
Second line of the same paragraph

Escaped characters: \<page> \*not italic\* \[not a link\] \# 1 < 2 & 3 > 2

## Heading 2

### Heading 3

#### Heading 4

## Links

[Link to a page]({{Titles}}) and <b>[bold link to a database]({{Property Types}})</b>

[Link to a row]({{All Values}}) and [link to a page that isn't shared]({{Not Shared}})

[External link](https://example.com/) and plain URL: https://example.com/?a=1&b=2#part

[External link with \[brackets\]](https://example.com/page_\(1\))

### Heading With a [Link to a Page]({{Titles}})

## Colors

<span color="red">Red text</span> and <span color="yellow_bg">yellow background</span>

<span color="blue"><b>Bold blue text</b></span>

<span color="green">[Green link to a page]({{Titles}})</span>

<p color="green">Green paragraph</p>

<p color="purple_bg">Paragraph with a purple background</p>

<h2 color="orange">Orange Heading</h2>

## Code

Inline code: `<page url="https://www.notion.so/00000000000000000000000000000000">Tag</page>`

```html
<page url="https://www.notion.so/00000000000000000000000000000000">Tag in a code block</page>
<unknown url="https://www.notion.so/00000000000000000000000000000000" alt="bookmark"/>
```

````md
```python
print("Code block in a code block")
```

# Heading in a code block

[Link in a code block](https://www.notion.so/00000000000000000000000000000000)
````

## Equations

Inline equation: $a^2 + b^2 = c^2$

$$
x = \frac{-b \pm \sqrt{b^2 - 4 a c}}{2 a}
$$

## Tables

| Plain table | Column 2                         |
| ----------- | -------------------------------- |
| Link        | [Link to a row]({{All Values}})  |
| Mention     | <mention url="{{All Values}}" /> |

<table header-row="true" header-column="true">
<colgroup>
<col width="180" />
<col width="240" color="gray_bg" />
</colgroup>
<tr>
<td>Styled table</td>
<td>Column with a gray background</td>
</tr>
<tr color="blue_bg">
<td>Row with a blue background</td>
<td>First line<br />Second line</td>
</tr>
</table>
