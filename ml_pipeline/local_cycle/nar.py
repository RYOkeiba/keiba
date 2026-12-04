"""Minimal adapter for public NAR program, card, market and final payout pages."""

from datetime import datetime
from html.parser import HTMLParser
import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .lifecycle import JST, LimitedVenue, digest


ROOT = "https://www.keiba.go.jp/KeibaWeb/TodayRaceInfo/"
HOST = "www.keiba.go.jp"
ENDPOINTS = {"TodayRaceInfoTop", "RaceList", "DebaTable", "OddsTanFuku", "RefundMoneyList"}
VOID = set("area base br col embed hr img input link meta param source track wbr".split())


class Element:
    def __init__(self, tag, attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    @property
    def string(self):
        return " ".join("".join(item.string if isinstance(item, Element) else item for item in self.children).split())

    def find(self, tag=None, cls=None):
        for node in self.children:
            if isinstance(node, Element):
                if (tag is None or node.tag == tag) and (cls is None or cls in node.attrs.get("class", "").split()):
                    yield node
                yield from node.find(tag, cls)


class Tree(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Element("document")
        self.stack = [self.root]
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        node = Element(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def one(nodes):
    nodes = list(nodes)
    if len(nodes) != 1:
        raise ValueError("official page node missing or ambiguous")
    return nodes[0]


def url_for(endpoint, day, venue=None, race=None):
    if endpoint not in ENDPOINTS or venue is not None and not re.fullmatch(r"[0-9]{1,2}", venue):
        raise ValueError("invalid NAR endpoint or venue")
    args = {"k_raceDate": day.strftime("%Y/%m/%d")}
    if venue is not None:
        args["k_babaCode"] = venue
    if race is not None:
        args["k_raceNo"] = race
    return ROOT + endpoint + "?" + urlencode(args)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Official:
    def __init__(self, opener=None, monotonic=time.monotonic, sleep=time.sleep):
        self.opener = opener or build_opener(NoRedirect())
        self.monotonic, self.sleep = monotonic, sleep
        self.last_finished = None
        self.limited = {}

    def get(self, url):
        parts = urlsplit(url)
        venue = parse_qs(parts.query).get("k_babaCode", [None])[0]
        if (parts.scheme != "https" or parts.netloc != HOST or not parts.path.startswith("/KeibaWeb/TodayRaceInfo/")
                or parts.path.split("/")[-1] not in ENDPOINTS):
            raise ValueError("unapproved official URL")
        if venue in self.limited or None in self.limited:
            raise LimitedVenue(self.limited.get(venue, self.limited.get(None)))
        if self.last_finished is not None:
            self.sleep(max(0, 3 - (self.monotonic() - self.last_finished)))
        status, size = None, 0
        try:
            req = Request(url, headers={"User-Agent": "RYOkeiba LOCAL paper records (read-only upstream)"})
            with self.opener.open(req, timeout=15) as page:
                status = page.status
                if status != 200 or urlsplit(page.geturl()).netloc != HOST:
                    raise ValueError("unexpected official response")
                data = page.read(2_000_001)
                size = len(data)
                if size > 2_000_000:
                    raise ValueError("official response exceeds limit")
                return data.decode(page.headers.get_content_charset() or "utf-8")
        except HTTPError as exc:
            status = exc.code
            if status in (403,429):
                self.limited[venue] = status
                raise LimitedVenue(status) from exc
            raise
        finally:
            self.last_finished = self.monotonic()
            print(json.dumps({"endpoint": parts.path.rsplit("/",1)[-1], "venue": venue,
                              "http": status, "fetched_at": datetime.now(JST).isoformat(timespec="seconds"),
                              "bytes": size}, ensure_ascii=False), flush=True)


def check_identity(tree, day, venue_name, race, post):
    target = f"{day.year}年{day.month}月{day.day}日"
    normalize = lambda x: re.sub(r"\s+", "", x)
    candidates = [h.string for h in tree.root.find("h4") if target in h.string and "競走" in h.string]
    if len(candidates) != 1:
        raise ValueError("official race header missing")
    title = normalize(candidates[0])
    if not (normalize(venue_name) in title and f"第{race}競走" in title and f"{post:%H:%M}発走" in title):
        raise ValueError("official exam identity or post time disagrees with ledger")


def card(html, day, venue_name, race, post):
    tree = Tree(html)
    check_identity(tree, day, venue_name, race, post)
    out = {}
    for row in tree.root.find("tr"):
        number = [n for n in row.children if isinstance(n, Element) and n.tag == "td"
                  and "horseNum" in n.attrs.get("class", "").split()]
        if not number or [v.string for v in number] == ["馬番"]:
            continue
        name = one(row.find("a", "horseName")).string
        n = int(one(number).string)
        if n in out or not name:
            raise ValueError("duplicate or missing official horse")
        history = []
        # Ranks are present only for actual starts. Explicit blank/scratch slots are not counted.
        for cell in row.find("div", "raceInfo"):
            for rank in cell.find("span", "pastRank"):
                v = rank.string
                if not v.isascii() or not v.isdecimal():
                    if v not in ("", "中止", "取消", "除外", "失格", "取止"):
                        raise ValueError("unknown official placing")
                else:
                    history.append(int(v))
        if len(history) > 5:
            raise ValueError("unexpected history length")
        out[n] = {"horse_number": n, "horse_name": name, "last5_top3": sum(1 <= v <= 3 for v in history)}
    if not out:
        raise ValueError("no official card runners")
    return out


def cells(row):
    return [n.string for n in row.children if isinstance(n, Element) and n.tag in ("td", "th")]


def odds(html, day, venue_name, race, post, runners):
    tree = Tree(html)
    check_identity(tree, day, venue_name, race, post)
    title = one(h for h in tree.root.find("h4") if re.search(r"オッズ\s*[（(].*現在", h.string))
    match = re.search(r"オッズ\s*[（(]\s*(\d\d):(\d\d)\s*現在",title.string)
    if not match:
        raise ValueError("official odds snapshot has no valid time")
    h, m = map(int, match.groups())
    snapshot = datetime(day.year, day.month, day.day, h, m, tzinfo=JST)
    table = one(tree.root.find("table", "odd_popular_table_02"))
    rows = []
    seen = set()
    for row in table.find("tr"):
        cols = cells(row)
        if not cols or not cols[0].isdigit():
            continue
        # Header can use rowspan in the frame column; identify the horse number + matching name.
        found = [(idx, int(cols[idx])) for idx in (0,1) if len(cols) > idx+2 and cols[idx].isdigit()
                 and int(cols[idx]) in runners and runners[int(cols[idx])]["horse_name"] == cols[idx+1]]
        if len(found) != 1:
            raise ValueError("odds-card runner mismatch")
        i, n = found[0]
        if n in seen:
            raise ValueError("duplicate odds runner")
        candidate = cols[i+2]
        withdrawn = any(re.search(r"取消|除外", c) for c in cols[i+2:])
        if not withdrawn and not re.fullmatch(r"[0-9]+\.[0-9]+", candidate):
            raise ValueError("incomplete official market")
        seen.add(n)
        rows.append({**runners[n], "win_odds": candidate if not withdrawn else None, "withdrawn": withdrawn})
    if set(runners) != seen:
        raise ValueError("official card and market field sizes differ")
    return snapshot, rows


def refund(html, day, venue, venue_name, race):
    root = Tree(html).root
    header = one(root.find("h3","refund")).string
    if f"{day.year}年{day.month}月{day.day}日" not in header or venue_name not in header:
        raise ValueError("official refund date or venue mismatch")
    groups = [p for p in root.find("div", "roundWrapper")
              if [x.string for x in p.find("p", "roundNum")] == [f"{race}R"]]
    if not groups:
        return None
    group = one(groups)
    if any(flag in group.string for flag in ("返還", "同着", "取止", "競走中止")):
        raise ValueError("nonstandard result or refunds; requires separate verification")
    links = [n for n in group.find("a","resultBtn") if n.string == "競走成績"]
    if not links:
        return None
    parts = urlsplit(one(links).attrs["href"])
    if ((parts.netloc and parts.netloc != HOST) or parts.path.rsplit("/",1)[-1] != "RaceMarkTable"
            or parse_qs(parts.query) != {"k_raceDate": [day.strftime("%Y/%m/%d")],
                                        "k_raceNo": [str(race)], "k_babaCode": [venue]}):
        raise ValueError("official result reference mismatch")
    table = one(group.find("table","raceResult"))
    finish = []
    for row in table.find("tr"):
        cols = cells(row)
        if len(cols) == 5 and cols[0] in ("1", "2", "3"):
            finish.append((int(cols[0]), int(cols[2])))
    # Refuse ambiguous ties/nonstandard payout instead of estimating.
    if [a for a, _ in sorted(finish)] != [1,2,3]:
        raise ValueError("no unique official finishing positions")
    live = False
    pay = {}
    for node in group.find("tr"):
        cols = cells(node)
        if len(cols) != 4:
            continue
        if cols[0] == "ワイド":
            if live or pay:
                raise ValueError("multiple wide payouts")
            live = True
        elif cols[0]:
            live = False
        if live:
            pair = re.fullmatch(r"(\d+)-(\d+)", cols[1])
            amount = re.fullmatch(r"([\d,]+)円", cols[2])
            if not pair or not amount:
                raise ValueError("invalid official wide")
            a, b = sorted(map(int, pair.groups()))
            key = f"wide:{a}-{b}"
            if key in pay:
                raise ValueError("duplicate payout combination")
            pay[key] = int(amount[1].replace(",",""))
    if len(pay) != 3:
        raise ValueError("incomplete official wide payouts")
    identity = ROOT + "RaceMarkTable?" + urlencode({"k_raceDate": day.strftime("%Y/%m/%d"),
                                                    "k_raceNo": race, "k_babaCode": venue})
    return identity, [n for _, n in sorted(finish)], pay
