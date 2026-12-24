"""Portable Markdown with evidence IDs and source links."""

from html import escape


def plain(text):
    text = escape(str(text), quote=False)
    for char in "\\[]*_<>#`":
        text = text.replace(char, "\\" + char)
    return " ".join(text.split())


def markdown(r):
    lines = [
        f"# {plain(r['name'])} · {r['code']}",
        "",
        f"研究问题　{plain(r['question'])}",
        "",
        f"截止日　{r['as_of'] or r['created_at'][:10]}　｜　生成时间　{r['created_at']}",
        "",
        "仅作公开数据研究，不构成投资建议。数据日期以各证据为准。",
        "",
    ]
    for msg in r["warnings"]:
        lines.extend([f"> {plain(msg)}", ""])
    if r["analysis"]:
        lines.extend(
            [
                "## 模型解读（需人工核对）",
                "",
                "模型　" + plain(r.get("model_name") or "未记录"),
                "",
                plain(r["analysis"]["text"]),
                "",
                "引用　" + "、".join(r["analysis"]["refs"]),
                "",
            ]
        )
    for c in r["cards"]:
        lines.extend(
            [
                f"## {c['id']} · {plain(c['title'])}　{c['as_of']}（{c['origin']}）",
                "",
                plain(c["summary"]),
                "",
            ]
        )
        for m in c["metrics"]:
            lines.append(f"- {plain(m['label'])}　{plain(m['value'])}")
        for n in c["notes"]:
            lines.append(f"- {plain(n)}")
        lines.extend(["", "来源", ""])
        for s in c["sources"]:
            label, url = plain(s["label"]), s["url"]
            if url.startswith("https://") and not any(x in url for x in ("<", ">", "\n", "\r")):
                lines.append(f"- [{label}](<{url}>)")
            else:
                lines.append(f"- {label}　{plain(url)}")
        lines.append("")
    lines.extend(["## 调用记录", ""])
    for item in r["trace"]:
        lines.append(f"- {plain(item['label'])} · {plain(item['detail'])} · {item['ms']} ms")
    return "\n".join(lines) + "\n"
