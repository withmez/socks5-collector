# socks5-collector

从公开 Telegram 频道抓取 SOCKS5 代理并去重输出。**只用 t.me/s/ 网页预览，免 TG 账号、免 api_id、免 session**（基于 [specialteam/TelegramScraper](https://github.com/specialteam/TelegramScraper) 的 `tgscraper` 库）。

## 产物

| 文件 | 内容 |
|---|---|
| `socks5.txt` | 每行一个 `socks5://ip:port`（有账号密码的会写成 `socks5://user:pass@ip:port`），可直接当订阅/列表用 |
| `proxies.json` | 结构化结果：来源频道、原帖日期与链接、测活结果与延迟、统计 |

## 抓取源（`channels.json`）

| 频道 | 模式 | 说明 |
|---|---|---|
| [@freeproxysocks5](https://t.me/s/freeproxysocks5) | `plain_socks5` | 正文直接贴一排 `ip:port`（俄语，标 "Рабочие SOCKS5"），量最大，约 3400 条/页 |
| [@socks5freertl](https://t.me/s/socks5freertl) | `plain_socks5` | 每条 20 个 socks5，带地区和延迟，更新频繁 |
| [@ps_free_proxy_list](https://t.me/s/ps_free_proxy_list) | `mixed` | ProxyScrape，socks4/socks5/http 混排，只取 `socks5://` 行 |
| [@toproxylab](https://t.me/s/toproxylab) | `mixed` | 16K 订阅俄语频道，取 `tg://socks?server=&port=` 深链（可区分 MTProto / SOCKS5 段落） |
| [@otcfxq](https://t.me/s/otcfxq) | `mixed` (limit 150) | 中文频道，混发 CF 优选 IP 和带账号密码的 `socks5://user:pass@ip:port#tag`（"socks5 OTC独家资源分享"），只取 socks5 行 |

模式说明：

- `mixed`：只认显式的 `socks5://ip:port` / `socks5://user:pass@ip:port` 和 `tg://socks?server=...&port=...` 深链，最安全；
- `plain_socks5`：频道正文里所有 `ip:port` 都当作 socks5（仅用于确认是纯 socks5 的频道）。

> 注：`free_proxy_list` / `HQPROX` / `Socks_Proxy_List` 这类只发 `socks5.txt` **附件**的频道，t.me/s/ 预览只给文件名拿不到内容，因此不在源里。

## 运行

```bash
python3 -m pip install -r requirements.txt
python3 collect.py                 # 抓取 + 去重，写 socks5.txt / proxies.json
python3 collect.py --verify        # 额外做 TCP 连通测试，只保留可连接的（带延迟，按延迟排序）
python3 collect.py --limit 50      # 每个频道看 50 条帖子（默认 30）
```

> 需要测活的话，本机网络环境会影响结果（能连上 ≠ 真 socks5 握手成功，只是 TCP 端口通）。

## 自动更新

`.github/workflows/collect.yml` 每 6 小时跑一次 `collect.py --verify`，有变化就自动 commit 回仓库。
也可以手动在 Actions 页点 "Run workflow"。
