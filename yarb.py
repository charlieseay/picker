#!/usr/bin/python3
# -*- coding: UTF-8 -*-

import json
import argparse
import datetime
from urllib import parse
import listparser
import feedparser
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import yaml

from bot import *
from utils import *

import requests
requests.packages.urllib3.disable_warnings()

today = datetime.datetime.now().strftime("%Y-%m-%d")
yesterday = str(datetime.date.today() + datetime.timedelta(-1))
root_path = Path(__file__).absolute().parent


def update_today(data: dict= {}):
    """更新today"""
    data_path = root_path.joinpath(f'archive/tmp/{today}.json')
    today_path = root_path.joinpath('today.md')
    archive_path = root_path.joinpath(f'archive/daily/{today.split("-")[0]}/{today}.md')

    if not data and data_path.exists():
        with open(data_path, 'r', encoding="utf-8") as f1:
            data = json.load(f1)

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with open(today_path, 'w+', encoding="utf-8") as f1, open(archive_path, 'w+', encoding="utf-8") as f2:
        content = f'# 每日安全资讯（{today}）\n\n'
        for feed, articles in data.items():
            content += f'- {feed}\n'
            for title, url in articles.items():
                content += f'  - [ ] [{title}]({url})\n'
        f1.write(content)
        f2.write(content)


def update_rss(rss: dict, proxy_url=''):
    """更新订阅源文件"""
    proxy = {'http': proxy_url, 'https': proxy_url} if proxy_url else {'http': None, 'https': None}

    (key, value), = rss.items()
    rss_path = root_path.joinpath(f'rss/{value["filename"]}')

    result = None
    if url := value.get('url'):
        r = requests.get(value['url'], proxies=proxy)
        if r.status_code == 200:
            with open(rss_path, 'w+', encoding="utf-8") as f:
                f.write(r.text)
            print(f'[+] 更新完成：{key}')
            result = {key: rss_path}
        elif rss_path.exists():
            print(f'[-] 更新失败，使用旧文件：{key}')
            result = {key: rss_path}
        else:
            print(f'[-] 更新失败，跳过：{key}')
    else:
        print(f'[+] 本地文件：{key}')

    return result


def update_pick():
    yesterday_issues = json.loads(popen(f"gh issue list --label \"pick\" --search \"{yesterday}\" --json title,url,author,body"))
    today_path = root_path.joinpath('today_pick.md')
    if not yesterday_issues:
        console.print("not found any picker articles", style='bold yellow')
        for bot in picker_bots:
            bot.send_raw(f"[{yesterday} 精选汇总]", f"昨日({yesterday})没有精选文章, 别忘了阅读[每日信息流]({conf['repo']}/issues), 并点击`convert to issue` 挑选优质文章^v^")
        with open(today_path, "w+", encoding="utf-8") as f:
            f.write(f"昨日({yesterday})没有精选文章")
        return

    archive_path = root_path.joinpath(f'archive/daily_pick/{yesterday.split("-")[0]}/{yesterday}.md')
    data_path = root_path.joinpath(f'archive/tmp/{yesterday}.json')
    data = {}
    if data_path.exists():
        with open(data_path, 'r', encoding="utf-8") as f1:
            data = json.load(f1)

    picker = {}
    for issue in yesterday_issues:
        found = False
        issue_title = issue["title"].lstrip(f"[{yesterday}] ").strip()
        for feed, articles in data.items():
            for title, link in articles.items():
                if issue_title == title:
                    found = True
                    if not picker.get(feed, ""):
                        picker[feed] = []
                    picker[feed].append((f"[{title}]({link})", issue["url"]))
        if not found:
            custom_feed = f"{issue['author']['login']} 手动精选"
            if not picker.get(custom_feed, ""):
                picker[custom_feed] = []
            title = issue["title"].lstrip(f"[{yesterday}]").strip()
            picker[custom_feed].append((f'[{title}]({issue["body"]})', issue["url"]))

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with open(today_path, 'w+', encoding="utf-8") as f1, open(archive_path, 'w+', encoding="utf-8") as f2:
        content = f'# 昨日精选汇总（{yesterday}）\n\n'
        for feed, articles in picker.items():
            content += f'- {feed}\n\n'
            for link, issue_url in articles:
                content += f'  - {link} - [discussion]({issue_url})\n'

        f1.write(content)
        f2.write(content)

        for bot in picker_bots:
            bot.send_raw(f"[{yesterday} 精选汇总]", content)


def push_issue(issue_number):
    issue = json.loads(popen(f"gh issue view {issue_number} --json title,url,author,body"))
    issue_title = issue["title"].lstrip(f"[{today}]").strip()
    success = False
    data_path = root_path.joinpath(f'archive/tmp/{today}.json')
    if data_path.exists():
        with open(data_path, 'r', encoding="utf-8") as f1:
            data = json.load(f1)

        for feed, articles in data.items():
            for title, link in articles.items():
                if title == issue_title:
                    success = True

    if not success:
        console.print(f"not found article: {issue_title}", style='bold yellow')
        return

    for bot in bots:
        bot.send_issue(issue)


def parse_feed(feed_path, proxy_url=''):
    """解析订阅源"""
    proxy = {'http': proxy_url, 'https': proxy_url} if proxy_url else {'http': None, 'https': None}

    result = {}
    if str(feed_path).endswith('.opml'):
        rss_list = listparser.parse(str(feed_path))
        for rss in rss_list.feeds:
            try:
                r = feedparser.parse(rss.url, request_headers={'User-Agent': 'Mozilla/5.0'})
                for entry in r.entries:
                    if hasattr(entry, 'published_parsed') and entry.published_parsed:
                        pub_date = datetime.datetime(*entry.published_parsed[:6])
                        if pub_date.strftime("%Y-%m-%d") == today:
                            if not result.get(rss.title, ""):
                                result[rss.title] = {}
                            result[rss.title][entry.title] = entry.link
            except Exception as e:
                console.print(f"[-] 解析失败：{rss.url} - {e}", style='bold red')
    else:
        try:
            r = feedparser.parse(str(feed_path))
            feed_title = r.feed.get('title', str(feed_path))
            for entry in r.entries:
                if hasattr(entry, 'published_parsed') and entry.published_parsed:
                    pub_date = datetime.datetime(*entry.published_parsed[:6])
                    if pub_date.strftime("%Y-%m-%d") == today:
                        if not result.get(feed_title, ""):
                            result[feed_title] = {}
                        result[feed_title][entry.title] = entry.link
        except Exception as e:
            console.print(f"[-] 解析失败：{feed_path} - {e}", style='bold red')

    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--update-rss', action='store_true', help='更新订阅源文件')
    parser.add_argument('--update-today', action='store_true', help='更新today.md')
    parser.add_argument('--update-pick', action='store_true', help='更新精选')
    parser.add_argument('--push-issue', type=int, help='推送issue')
    parser.add_argument('--proxy', type=str, default='', help='代理地址')
    args = parser.parse_args()

    conf_path = root_path.joinpath('conf.yml')
    global conf, bots, picker_bots
    with open(conf_path, 'r', encoding="utf-8") as f:
        conf = yaml.safe_load(f)

    bots = init_bots(conf)
    picker_bots = init_bots(conf, pick=True)

    if args.update_rss:
        rss_conf_path = root_path.joinpath('rss.yml')
        with open(rss_conf_path, 'r', encoding="utf-8") as f:
            rss_conf = yaml.safe_load(f)

        rss_list = [{k: v} for k, v in rss_conf.items()]
        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = {executor.submit(update_rss, rss, args.proxy): rss for rss in rss_list}
            for future in as_completed(futures):
                result = future.result()

    elif args.update_today:
        data_path = root_path.joinpath(f'archive/tmp/{today}.json')
        data = {}

        rss_conf_path = root_path.joinpath('rss.yml')
        with open(rss_conf_path, 'r', encoding="utf-8") as f:
            rss_conf = yaml.safe_load(f)

        rss_paths = []
        for key, value in rss_conf.items():
            rss_path = root_path.joinpath(f'rss/{value["filename"]}')
            if rss_path.exists():
                rss_paths.append(rss_path)

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = {executor.submit(parse_feed, rss_path, args.proxy): rss_path for rss_path in rss_paths}
            for future in as_completed(futures):
                result = future.result()
                data.update(result)

        data_path.parent.mkdir(parents=True, exist_ok=True)
        with open(data_path, 'w+', encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        update_today(data)

        for bot in bots:
            today_path = root_path.joinpath('today.md')
            with open(today_path, 'r', encoding="utf-8") as f:
                content = f.read()
            bot.send_today(content)

    elif args.update_pick:
        update_pick()

    elif args.push_issue:
        push_issue(args.push_issue)


if __name__ == '__main__':
    main()