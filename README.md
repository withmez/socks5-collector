# socks5-collector

从公开 Telegram 频道 + 公开 HTTP 代理列表抓取 SOCKS5 / HTTP 代理，去重、**按真实握手识别协议**、测活后输出。

Telegram 部分只用 t.me/s/ 网页预览，**免 TG 账号、免 api_id、免 session**（基于 [specialteam/TelegramScraper](https://github.com/specialteam/TelegramScraper) 的 `tgscraper` 库）；列表部分就是下载 GitHub raw 上的纯文本列表。

## 产物

| 文件 | 内容 |
|---|---|
| `socks5.txt` | 每行一个 `socks5://ip:port`（有账号密码的写成 `socks5://user:pass@ip:port`） |
| `http.txt` | 每行一个 `http://ip:port` |
| `proxies.txt` | 上面两种合并，一行一个 URL |
| `proxies.json` | 结构化结果：来源、协议、原帖日期与链接、延迟、统计（`by_protocol` / `sources`） |

## 抓取源（`channels.json`）

### channels —— Telegram 频道（t.me/s/ 预览）

| 频道 | 模式 | 说明 |
|---|---|---|
| [@freeproxysocks5](https://t.me/s/freeproxysocks5) | `plain_socks5` | 正文直接贴一排 `ip:port`（俄语，标 "Рабочие SOCKS5"），量最大，约 3400 条/页 |
| [@socks5freertl](https://t.me/s/socks5freertl) | `plain_socks5` | 每条 20 个 socks5，带地区和延迟，更新频繁 |
| [@AbyssVPN](https://t.me/s/AbyssVPN) | `plain_socks5` | 每帖一个「🌐 服务器: ip:port / 🔗 协议: SOCKS5」的住宅代理，量大更新勤 |
| [@ps_free_proxy_list](https://t.me/s/ps_free_proxy_list) | `mixed` | ProxyScrape，socks4/socks5/http 混排，只取 `socks5://` 行 |
| [@toproxylab](https://t.me/s/toproxylab) | `mixed` | 16K 订阅俄语频道，取 `tg://socks?server=&port=` 深链 |
| [@otcfxq](https://t.me/s/otcfxq) | `mixed` (limit 150) | 混发 CF 优选 IP 和带账号密码的 `socks5://user:pass@ip:port#tag` 的 socks5 帖，只取 socks5 行 |

模式说明：

- `mixed`：只认显式的 `socks5://ip:port` / `socks5://user:pass@ip:port` 和 `tg://socks?server=...&port=...` 深链；
- `plain_socks5`：频道正文里所有 `ip:port` 都当作 socks5（仅用于确认是纯 socks5 的频道）；
- 可选 `limit`：该频道抓多少条帖子（默认用 `--limit`）。

### lists —— 纯文本 HTTP 代理列表（GitHub raw）

| 名称 | 来源 | 说明 |
|---|---|---|
| `ndt-http` | [nguyenduytan/NDT-Proxy-Scraper](https://github.com/nguyenduytan/NDT-Proxy-Scraper) `http.txt` | 约 1.1 万条，每小时更新 |
| `maximilianfeix-http` | [maximilianfeix/free-proxy-list](https://github.com/maximilianfeix/free-proxy-list) `http.txt` | 纯 `ip:port`，每小时实测更新 |
| `maximilianfeix-https` | 同上 `https.txt` | 带 scheme 的混排（`socks5://` 会按 socks5 收，`socks4://` 跳过） |

列表行格式：`[scheme://][user:pass@]ip:port`，`#` 开头为注释；没有 scheme 的行用该源配置的 `protocol`（默认 `http`）。

> 注：`free_proxy_list` / `HQPROX` / `Socks_Proxy_List` 这类只发 `socks5.txt` **附件**的频道，t.me/s/ 预览只给文件名拿不到内容，因此不在源里。

## 协议探测（`--verify`）

`--verify` 不再只做 TCP 建连，而是对每个候选做真实握手判定：

1. 发 SOCKS5 greeting `\x05\x01\x00`，回 `\x05\x00`（免认证）/ `\x05\x02`（要认证）/ `\x05\xff` 都算 **socks5**；
2. 换个连接发 `CONNECT example.com:443 HTTP/1.1`，回 `HTTP/1.x 200` 算 **http**。

测出来的协议会**覆盖**来源假设（`protocol` + `url` 同步改），所以 `plain_socks5` 频道就算混进 http 也能标对。没回应的直接丢掉，按延迟排序。

## 运行

```bash
python3 -m pip install -r requirements.txt
python3 collect.py                 # 抓取 + 去重（不探测，全部保留）
python3 collect.py --verify        # 抓取 + 协议探测 + 测活，只留有回应的
python3 collect.py --limit 50      # 每个频道看 50 条帖子（默认 30）
python3 collect.py --timeout 2 --workers 256   # 探测超时/并发
```

## 自动更新

`.github/workflows/collect.yml` 每 6 小时跑一次 `collect.py --verify`，有变化就自动 commit 回仓库。
也可以手动在 Actions 页点 "Run workflow"。
