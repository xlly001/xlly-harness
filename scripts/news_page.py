#!/usr/bin/env python3
"""实时抓取新闻源，生成一个手机友好的静态网页。

用法：
    python3 scripts/news_page.py              # 抓默认源，写 Download/news.html
    python3 scripts/news_page.py -o /path/x.html

设计取舍：
  · 只用 stdlib（urllib + re），不引 requests/bs4 —— Termux 上少一个装不上的
    依赖就少一次失败。
  · 解析走通用正则（抓 <a> 的文本+链接），不为每个站点写定制解析器：站点改版
    的概率远高于正则失效的概率，通用方案抗改版更强。
  · 单个源失败不中断，最后在页面底部如实列出哪些源没抓到。
"""
import argparse
import html
import logging
import os
import re
import ssl
import time
import urllib.request
from urllib.parse import urljoin

log = logging.getLogger("news_page")

UA = ("Mozilla/5.0 (Linux; Android 12; Pixel) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")

SOURCES = [
    ("澎湃新闻", "https://www.thepaper.cn"),
    ("新浪新闻", "https://news.sina.com.cn"),
    ("腾讯新闻", "https://news.qq.com"),
    ("百度新闻", "https://news.baidu.com"),
    ("36氪", "https://36kr.com"),
]

# 过滤掉导航/栏目类的短词与噪声
NOISE = {"首页", "登录", "注册", "更多", "下载", "客户端", "关于我们", "联系我们",
         "广告服务", "意见反馈", "用户协议", "隐私政策", "English", "APP"}


def fetch(url, timeout=12):
    """抓一个页面，返回解码后的 HTML；失败抛异常。"""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        raw = r.read()
    for enc in ("utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def extract_items(page, base, limit=25):
    """从页面里抠出 (标题, 链接)。通用正则，不依赖站点结构。"""
    items, seen = [], set()
    for m in re.finditer(r"<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>",
                         page, re.S | re.I):
        href, inner = m.group(1), m.group(2)
        text = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        text = re.sub(r"\s+", " ", text)
        if not (8 <= len(text) <= 60):
            continue
        if text in NOISE or text in seen:
            continue
        if href.startswith("//"):
            href = "https:" + href
        elif href.startswith("/"):
            href = urljoin(base, href)
        elif not href.startswith("http"):
            continue
        seen.add(text)
        items.append((text, href))
        if len(items) >= limit:
            break
    return items


def build_html(groups, failed, generated_at):
    """生成深色卡片式页面，手机优先。"""
    esc = html.escape
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        "<title>实时新闻速览</title>",
        "<style>",
        ":root{color-scheme:dark}",
        "*{box-sizing:border-box}",
        "body{margin:0;padding:16px 14px 48px;background:#0b1220;color:#e6edf6;",
        "font:16px/1.6 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif}",
        "h1{font-size:20px;margin:0 0 4px}",
        ".meta{color:#7d8ba1;font-size:13px;margin-bottom:18px}",
        "h2{font-size:15px;margin:24px 0 10px;color:#4fc3f7;",
        "border-left:3px solid #4fc3f7;padding-left:8px}",
        ".card{background:#131c2e;border:1px solid #1f2b42;border-radius:12px;",
        "padding:12px 14px;margin-bottom:10px}",
        ".card a{color:#e6edf6;text-decoration:none;display:block}",
        ".card a:active{color:#4fc3f7}",
        ".idx{color:#4fc3f7;font-weight:600;margin-right:6px}",
        ".warn{margin-top:26px;padding:12px 14px;border-radius:12px;",
        "background:#2a1f14;border:1px solid #4a3418;color:#e0b884;font-size:13px}",
        "footer{margin-top:26px;color:#5b6a80;font-size:12px;text-align:center}",
        "</style></head><body>",
        "<h1>实时新闻速览</h1>",
        '<div class="meta">抓取时间 %s · 共 %d 条 · 来源 %d 个</div>'
        % (esc(generated_at), sum(len(v) for v in groups.values()), len(groups)),
    ]
    for name, items in groups.items():
        if not items:
            continue
        parts.append("<h2>%s</h2>" % esc(name))
        for i, (title, href) in enumerate(items, 1):
            parts.append(
                '<div class="card"><a href="%s" target="_blank" rel="noopener">'
                '<span class="idx">%d</span>%s</a></div>'
                % (esc(href, quote=True), i, esc(title)))
    if failed:
        parts.append('<div class="warn">本次没抓到的源（可能是网络或站点变动）：%s</div>'
                     % esc("、".join(failed)))
    parts.append("<footer>由 XLLY 生成 · 内容版权归各新闻源</footer>")
    parts.append("</body></html>")
    return "\n".join(parts)


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser()
    default_out = os.path.expanduser("~/storage/shared/Download/news.html")
    ap.add_argument("-o", "--out", default=default_out)
    ap.add_argument("--limit", type=int, default=25, help="每个源最多几条")
    args = ap.parse_args()

    groups, failed = {}, []
    for name, url in SOURCES:
        try:
            page = fetch(url)
            items = extract_items(page, url, limit=args.limit)
            if items:
                groups[name] = items
                log.info("%s：%d 条", name, len(items))
            else:
                failed.append(name)
                log.warning("%s：页面抓到了但没提取到标题", name)
        except Exception as e:
            failed.append(name)
            log.warning("%s 抓取失败：%s: %s", name, type(e).__name__,
                        str(e)[:80])

    if not groups:
        log.error("所有源都没抓到，不生成页面")
        return 1

    doc = build_html(groups, failed,
                     time.strftime("%Y-%m-%d %H:%M:%S"))
    out = os.path.expanduser(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(doc)
    log.info("已生成：%s（%d 字节）", out, len(doc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
