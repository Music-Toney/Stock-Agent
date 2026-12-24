"""Discover BYD issuer disclosures from CNINFO and validate their sales tables."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import unescape
from io import BytesIO
import json
import re
import unicodedata

import pandas as pd
from pypdf import PdfReader
from pypdf.errors import PdfReadError

CNINFO_QUERY = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
CNINFO_PDF = "https://static.cninfo.com.cn/"
BASIS = ["海外销售新能源乘用车", "海外销售新能源汽车", "出口新能源汽车"]
FIELDS = {
    "total": "合计",
    "bev": "纯电动",
    "phev": "插电式混合动力",
    "nev": "新能源汽车",
    "passenger": "乘用车",
    "commercial": "商用车",
    "fuel": "燃油汽车",
}
COLUMNS = ["month", "total", "bev", "phev", "overseas", "basis", "source_url",
           "nev", "passenger", "commercial", "fuel", "included_exports", "published_at"]
MONTH_IN_TITLE = re.compile(r"(20\d{2})年(1[0-2]|0?[1-9])月")
AMOUNT = r"\d[\d,]*"
CELL = re.compile(r"(?:[+\-−]?\d[\d,]*(?:\.\d+)?%?|[-—–])")
WINDOW_DAYS = 120


@dataclass(frozen=True)
class Announcement:
    month: pd.Period
    published: datetime
    url: str

    @property
    def timestamp(self):
        return self.published.isoformat(timespec="seconds")


def discover(retrieve, start, asof):
    """Read timestamped A-share announcements within the requested publication window."""
    candidates = {}
    page = 1
    asof_month = pd.Period(asof.date(), freq="M")
    while True:
        params = {
            "pageNum": page, "pageSize": 50, "column": "szse", "tabName": "fulltext",
            "stock": "002594,gshk0001211", "searchkey": "产销快报", "isHLtitle": "true",
            "seDate": f"{start}~{asof.date()}", "sortName": "time", "sortType": "desc",
        }
        payload = json.loads(retrieve(CNINFO_QUERY, form=params, headers={
            "Referer": "https://www.cninfo.com.cn/",
            "Origin": "https://www.cninfo.com.cn",
            "X-Requested-With": "XMLHttpRequest",
        }))
        if "hasMore" not in payload or not isinstance(payload.get("announcements"), (list, type(None))):
            raise ValueError("巨潮资讯公告列表响应无法识别")
        for entry in payload["announcements"] or []:
            if entry.get("secCode") != "002594":
                continue
            title = unescape(re.sub(r"<[^>]*>", "", entry["announcementTitle"]))
            title = re.sub(r"\s+", "", unicodedata.normalize("NFKC", title))
            month_match = MONTH_IN_TITLE.search(title)
            if "产销快报" not in title or not month_match:
                continue
            month = pd.Period(f"{month_match[1]}-{int(month_match[2]):02d}", freq="M")
            published = datetime.fromtimestamp(entry["announcementTime"] / 1000, asof.tzinfo)
            if published > asof or month >= asof_month or month < pd.Period("2021-01", freq="M"):
                continue
            relative = entry.get("adjunctUrl", "")
            if not re.fullmatch(r"finalpage/\d{4}-\d{2}-\d{2}/[\w.-]+\.pdf", relative, re.IGNORECASE):
                raise ValueError(f"无法确认 {month} 产销快报的公告 PDF 地址")
            announcement = Announcement(month, published, CNINFO_PDF + relative)
            priority = (published, int(entry["announcementId"]))
            if month not in candidates or priority > candidates[month][0]:
                candidates[month] = (priority, announcement)
        if not payload["hasMore"]:
            break
        page += 1
        if page > 50:
            raise ValueError("公告搜索分页未完成")
    return [candidates[month][1] for month in sorted(candidates)]


def parse_disclosure(blob, announcement):
    if not blob.startswith(b"%PDF"):
        raise ValueError("公告地址未返回 PDF")
    try:
        text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(blob)).pages)
    except PdfReadError as error:
        raise ValueError("公告 PDF 无法读取") from error

    text = unicodedata.normalize("NFKC", text)
    flat = re.sub(r"\s+", "", text)
    month = announcement.month
    if ("比亚迪股份有限公司" not in flat or "002594" not in flat or
            not re.search(rf"{month.year}年0?{month.month}月产销快报", flat) or
            "产量销量项目类别本月去年同期本年累计去年累计累计同比本月去年同期本年累计去年累计累计同比" not in flat):
        raise ValueError("公司、月份或产量/销量表头无法确认")

    row = dict(month=str(month), source_url=announcement.url, published_at=announcement.timestamp)
    # The first five cells are production. Read from the independently verified sales block.
    prior, ytd = {}, {}
    for key, label in FIELDS.items():
        line = re.search(rf"^[ \t]*[-—–]?[ \t]*{label}[ \t]+([^\n]+)", text, re.MULTILINE)
        if line is None and key == "fuel":
            row["fuel"] = 0
            continue
        numbers = line[1].split() if line else []
        if len(numbers) != 10 or not all(CELL.fullmatch(cell) for cell in numbers):
            raise ValueError(f"{label}列格式已改变，无法区分销量与产量")
        integers = [numbers[index].replace(",", "") for index in (5, 6, 7)]
        if key == "fuel":
            integers = ["0" if value in {"-", "—", "–"} else value for value in integers]
        if not all(value.isdecimal() for value in integers):
            raise ValueError(f"{label}销量字段不是非负整数")
        row[key], prior[key], ytd[key] = map(int, integers)

    if (row["bev"] + row["phev"] != row["passenger"]
            or row["passenger"] + row["commercial"] != row["nev"]
            or row["nev"] + row["fuel"] != row["total"]):
        raise ValueError("公告销量分项合计不一致")

    overseas_pattern = rf"({'|'.join(BASIS)})(?:销量)?(?:合计|为)?({AMOUNT})辆"
    matches = re.findall(overseas_pattern, flat)
    if len(set(matches)) > 1:
        raise ValueError("同一公告有多套海外或出口口径，需要核对")
    if not matches and re.search(r"(?:海外|出口)[^。；]{0,30}\d[\d,]*辆", flat):
        raise ValueError("海外或出口表述发生变化，需要核对")
    row["basis"], row["overseas"] = ("未披露", None)
    if matches:
        row["basis"], value = matches[0]
        row["overseas"] = int(value.replace(",", ""))
    extra = re.search(rf"其中出口(?:合计|为)?({AMOUNT})辆", flat)
    row["included_exports"] = int(extra[1].replace(",", "")) if extra else None
    if extra and (row["overseas"] is None or row["included_exports"] > row["overseas"]):
        raise ValueError("其中出口销量须小于或等于海外合计")
    return row, prior, ytd


def validate_sales(sales):
    """Validate the complete cache, including pre-existing monthly data."""
    if sales.empty or not sales.index.equals(pd.period_range("2021-01", sales.index[-1], freq="M")):
        raise ValueError("销量必须自 2021-01 起逐月连续，且每月只有一行")
    amounts = sales[list(FIELDS)]
    optional = sales[["overseas", "included_exports"]].stack().dropna()
    if (amounts.isna().any().any() or (amounts < 0).any().any()
            or (amounts % 1 != 0).any().any() or (optional < 0).any()
            or (optional % 1 != 0).any()):
        raise ValueError("销量必须为非负整数。海外与出口可按公告披露情况留空")
    if not (sales.source_url.str.startswith("https://", na=False).all()
            and sales.basis.notna().all()
            and (sales.overseas.isna() == sales.basis.eq("未披露")).all()
            and (sales.included_exports.fillna(0) <= sales.overseas.fillna(0)).all()):
        raise ValueError("每行须有公告链接与披露口径，并检查其中出口是否超过海外销量")
    checks = ((sales.bev + sales.phev == sales.passenger)
              & (sales.passenger + sales.commercial == sales.nev)
              & (sales.nev + sales.fuel == sales.total))
    if not checks.all():
        raise ValueError(f"销量未通过分项加总检查 {list(sales.index[~checks])}")


def verify_totals(sales, month, prior, ytd):
    year_start = pd.Period(f"{month.year}-01", freq="M")
    for field, total in ytd.items():
        if sales.loc[year_start:month, field].sum() != total:
            raise ValueError(f"{month} 公告累计销量与月度数据不符（{FIELDS[field]}）")
    if month - 12 in sales.index:
        for field, amount in prior.items():
            if sales.at[month - 12, field] != amount:
                raise ValueError(f"{month} 公告去年同月销量与历史数据不符（{FIELDS[field]}）")


def load_sales(path, asof, offline, retrieve, write, persist=True):
    cache = pd.read_csv(path, dtype={"month": str, "basis": str, "source_url": str})
    cache.index = pd.PeriodIndex(cache.pop("month"), freq="M", name="month")
    cache = cache.sort_index()
    if "published_at" not in cache:
        cache["published_at"] = pd.NA
    validate_sales(cache)
    asof_month = pd.Period(asof.date(), freq="M")
    published = pd.to_datetime(cache.published_at, utc=True, errors="raise")
    visible = (cache.index < asof_month) & (published.isna() | (published <= asof))
    sales = cache.loc[visible].copy()
    if offline:
        notes = ["离线模式，销量使用本地已核验的公告缓存。"]
    else:
        # Check for revisions over the last four months and backfill longer gaps in the cache.
        search_start = min(asof.date() - timedelta(days=WINDOW_DAYS),
                           sales.index[-1].end_time.date()) if not sales.empty else asof.date() - timedelta(days=WINDOW_DAYS)
        try:
            candidates = discover(retrieve, search_start, asof)
            if not candidates:
                raise ValueError("公告索引未返回可校验的月度快报")
            if not sales.empty and candidates[-1].month < sales.index[-1]:
                raise ValueError("公告索引的最新月份早于本地缓存")
            staged = sales.copy()
            to_verify = []
            for item in candidates:
                if (item.month in staged.index and staged.at[item.month, "source_url"] == item.url
                        and pd.notna(staged.at[item.month, "published_at"])
                        and staged.at[item.month, "published_at"] == item.timestamp):
                    continue
                try:
                    row, prior, ytd = parse_disclosure(retrieve(item.url), item)
                except (ValueError, OSError) as error:
                    raise ValueError(f"{item.month} 快报校验失败（{error}，{item.url}）") from error
                staged.loc[item.month, list(FIELDS)] = [row[key] for key in FIELDS]
                for field in ("overseas", "included_exports", "basis", "source_url", "published_at"):
                    staged.at[item.month, field] = row[field]
                to_verify.append((item.month, prior, ytd))
            staged = staged.sort_index()
            validate_sales(staged)
            for month, prior, ytd in to_verify:
                verify_totals(staged, month, prior, ytd)
            if to_verify and persist:
                # Keep newer cache versions when running with a historical cut-off.
                combined = pd.concat([staged, cache.loc[~visible]]).sort_index()
                validate_sales(combined)
                output = combined.reset_index().reindex(columns=COLUMNS)
                for field in (*FIELDS, "overseas", "included_exports"):
                    output[field] = output[field].astype("Int64")
                write(path, output.to_csv(index=False))
            sales = staged
            notes = [f"销量已查询巨潮资讯的公司产销快报，最新核验月份 {candidates[-1].month}。"
                     + (f"本次读取并校验 {len(to_verify)} 份公告。" if to_verify else "已与公告索引核对，暂无更新。")]
        except (ValueError, OSError, KeyError, TypeError) as error:
            notes = [f"销量刷新未完成，继续使用本地已核验的公告缓存。{error}"]
    validate_sales(sales)
    sales["export"] = sales.overseas.where(sales.basis.eq(BASIS[2]), sales.included_exports)
    sales["ttm"] = sales.total.rolling(12).sum()
    return sales, notes
