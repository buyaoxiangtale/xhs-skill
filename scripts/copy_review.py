"""Editorial review of audience-facing copy. Metadata is never treated as artwork."""
import re
import unicodedata


CN = "零〇一二两三四五六七八九十百千万亿点"
# Ordinary phrasing such as 一句话 and 第一章 is intentionally left to the editor.
NUMBER = re.compile(
    rf"\d+(?:[.,:/-]\d+)*(?:\s*[%‰])?|"
    rf"百分之[{CN}]+|[{CN}]+点[{CN}]+分(?:钟)?|"
    rf"第[{CN}]+(?=条|号)|负[{CN}]+(?=只|个|分)|"
    rf"[{CN}]*[百千万亿][{CN}]*(?=次|遍|人|名|秒|分钟|小时|天|分|本|页|字)|"
    rf"(?:[{CN}]*十[{CN}]*|[二两三四五六七八九])(?=分钟|小时|学分|次|遍|秒|只脚|个头)"
)
INTERNAL = re.compile(
    r"(?:(?<![A-Za-z0-9])(?:scene|asset|project|release|pack|seed|pid|pcid|paragraph)[_-](?:id[_-]?)?"
    r"[0-9a-f]*\d[0-9a-f-]*(?![A-Za-z0-9])|(?:项目|素材|情景|段落)\s*(?:id|编号)\s*[:#]?\s*\d+|"
    r"(?<![A-Za-z0-9])(?:seed|pid|pcid|scene_id|asset_id)\s*[:=#]\s*\d+)", re.I
)
TEMPLATE = re.compile(
    r"填写本次标题|填写发布正文全文|替换为已经核对过的真实剧本原句|《作品名》|"
    r"【(?:开头钩子|中间两三段|结尾互动提问|待填写|待补)[^】]*】|"
    r"\{\{(?:标题|正文|title|caption)\}\}"
)


def normalized(text):
    return unicodedata.normalize("NFKC", text)


def number_notes(value):
    if not isinstance(value, list):
        raise ValueError("number_notes 须为包含原句、出处及保留理由的数组")
    result = []
    for row in value:
        if not isinstance(row, dict) or set(row) != {"phrase", "source", "reason"}:
            raise ValueError("每条 number_notes 需填写 phrase、source、reason")
        if not all(isinstance(v, str) and v.strip() for v in row.values()):
            raise ValueError("数字说明的原句、出处、保留理由均需填写")
        phrase = normalized(row["phrase"])
        if not NUMBER.search(phrase) or not re.search(r"[^\W\d_]|[《》]", NUMBER.sub("", phrase)):
            raise ValueError("phrase 请填带上下文的数字短语，例如「差 0.02 分」或作品名《1984》")
        result.append(row)
    return result


def review_copy(post, records, notes):
    issues = []
    if post.get("account", "").strip() in {"", "未指定", "账号待定", "待指定", "用户实际选择的账号名", "<account>"}:
        issues.append("尚未指定目标账号。选定账号后生成最终审核包。")
    if post["platform"] == "xiaoheihe" and not post["note"].rstrip().endswith("图文由 if_line 制作"):
        issues.append("小黑盒正文末尾须补上「图文由 if_line 制作」。")
    surfaces = [("标题", post["title"]), ("正文", post["note"])]
    surfaces.extend(("话题", tag) for tag in post["tags"])
    for item in records:
        where = f"第 {item['order']} 张"
        printed = item["printed_text"]
        if item["kind"] == "composite" and item["pages"] > 1:
            # A line may split the number or its context exactly at a page turn.
            printed = printed[:-1]
            if item["page"] == 1:
                end = item["order"] + item["pages"] - 1
                surfaces.append((f"第 {item['order']} 至 {end} 张对白", item["source_text"]))
        surfaces.extend((where, words) for words in printed)
        if item.get("art_text") is None:
            issues.append(f"{where}的底图文字待看图核对，核对后在 art_text 登记，无字填空字符串。")
        else:
            surfaces.append((where + "底图", item["art_text"]))
    result = review_surfaces(surfaces, notes)
    result["issues"] = issues + result["issues"]
    return result


def review_surfaces(surfaces, notes):
    issues, retained = [], {}
    for where, original in surfaces:
        words = normalized(original)
        for match in TEMPLATE.finditer(words):
            issues.append(f"{where}仍有模板文字「{match.group()}」。")
        for match in INTERNAL.finditer(words):
            issues.append(f"{where}出现制作编号「{match.group()}」，请检查是否误排进成品。")
        # Each exception covers only the characters of its exact, contextual phrase.
        covered = []
        for row in notes:
            for hit in re.finditer(re.escape(normalized(row["phrase"])), words):
                covered.append(hit.span())
                locations = retained.setdefault(row["phrase"], {"locations": [], **row})["locations"]
                if where not in locations:
                    locations.append(where)
        for hit in NUMBER.finditer(words):
            if not any(a <= hit.start() and hit.end() <= b for a, b in covered):
                fragment = original if len(original) <= 35 else words[max(0, hit.start() - 9):hit.end() + 9]
                issues.append(f"{where}的「{fragment.strip()}」含待核数字「{hit.group()}」。删去枝节，或登记原作出处和保留理由。")
    return {"issues": list(dict.fromkeys(issues)), "retained": list(retained.values())}
