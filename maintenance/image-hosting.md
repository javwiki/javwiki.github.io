# 图片存放与 CI

内容图片不放进 Git 仓库，也不直接长期外链来源站。所有页面图片存放在本仓库的一个 GitHub Release 中，页面引用 release 下载地址；`maintenance/image-assets.json` 保留原始来源和校验信息。

## 存放位置

- Release tag：`images`
- Release 标题：`Content images`
- 资源地址：`https://github.com/javwiki/javwiki.github.io/releases/download/images/<hash>.<ext>`
- 资源命名：图片内容的 SHA-256 前 20 位加扩展名，例如 `73d6a061e57235e9944b.png`。

不要删除、改名或移动 `images` release：页面 URL 依赖 tag 和资源名。替换图片时新增哈希资源即可，旧资源保留。

同一张图片即使被三语页面或多个条目引用，也只上传一次。内容不变时重复运行发布脚本会复用已有资源；内容变化会产生新的哈希资源，旧资源保留在 release 中，不影响历史页面。

## 清单

`maintenance/image-assets.json` 以原始图片 URL 为键，记录：

| 字段 | 含义 |
| --- | --- |
| `asset` | Release 中的资源名 |
| `sha256` | 下载内容的完整 SHA-256 |
| `bytes` | 字节数，用于和 release 资源比对 |
| `content_type` | 来源返回的 Content-Type |
| `pages` | 引用该图片的 Markdown 路径（三语合计） |

清单同时记录 release 的 `repo`、`tag` 和 `base_url`。原始 URL 是来源审计的入口，不应为了“看起来干净”而删除；替换图片时新增条目，旧条目可保留。

## 发布流程

先按[添加女优图片](../.reasonix/skills/add-actress-images/SKILL.md)确认人物、来源和许可，把外链写进条目，然后运行：

```bash
uv run --locked --no-dev python scripts/content/mirror_images.py --publish
```

脚本会：

1. 扫描 `docs/{zh,ja,en}` 中的 `thumbnail:`、`<img>`、`srcset`、Markdown 图片和引用式图片；
2. 下载尚未镜像的外链，校验 Content-Type 或文件头，计算 SHA-256；
3. 必要时创建 `images` release，并把资源上传到该 release；
4. 把三语页面中的原始 URL 替换为 release 下载地址；
5. 更新 `maintenance/image-assets.json`。

需要 `gh` 已登录且对仓库有写权限。脚本默认 2 个并发下载、对 429/5xx 做退避重试；Wikimedia 等站点对高并发敏感，不要随意调大 `--workers`。

## 失败处理

某个来源返回 404、403、TLS 失败或内容不是图片时，脚本会保留原外链、列出失败项，并以非零状态退出。此时不要提交“半镜像”状态：

- 优先换成可下载、人物可确认、来源具名的图片；
- 找不到合格替代图时，移除该页面的图片和 `thumbnail`，保持无图；
- 不把作品封面、他人照片、未署名转载图或第三方图片代理结果当作替代；
- 不因为 HTTP 失败就断言原图失效，来源和失败原因仍写入图片审查记录。

`--refresh` 可忽略 `.cache/image-mirror/` 中的下载缓存，重新获取来源内容；来源站更新了同一 URL 的图片时使用。缓存位于 `.cache/`，不进入 Git。

## 检查与 CI

离线检查：

```bash
uv run --locked --no-dev python scripts/content/mirror_images.py --check
```

它确认三语页面没有残留外链，并且每个 release 地址都能在清单中找到对应资源。`./scripts/build_site.sh` 和发布 workflow 都会执行这一步。

在线校验：

```bash
uv run --locked --no-dev python scripts/content/mirror_images.py --check --verify
```

`--verify` 通过 `gh release view` 读取 release 资源列表，检查清单中的资源是否存在、字节数是否一致。`.github/workflows/images.yml` 在 `docs/**/*.md`、清单或脚本变化时运行这一命令，使用 `GITHUB_TOKEN` 只读访问 release。

发布 workflow 在构建前执行离线 `--check`，因此残留外链会阻止部署；Images workflow 负责远程资源存在性。若要把在线校验设为合并门槛，需要在仓库分支保护中把 Images / verify 设为必需检查。

## 与图片审查的关系

Release 镜像解决的是托管和链接稳定性，不替代图片审查。`scripts/checks/audit_images.py` 仍负责清点缺图、`thumbnail` 与正文不一致、缺少 `alt` 和三语引用差异；图片访问、画面内容和来源归属继续记录在 `maintenance/image-audit-*.md` 与 CSV 中。

## 迁移记录

2026-12-03 初次迁移：三语各 544 页、609 处图片引用，改写为 304 个不同的 release 地址；清单记录 305 条来源 URL。新有菜与桥本有菜的两个 Wikimedia 地址（括号编码不同）指向同一文件，合并为一个资源。迁移时移除帆志科南的 X 头像：原 `pbs.twimg.com` 地址返回 404，未找到可核验的替代图，三语条目保持无图；其余图片均成功下载并上传。

### Namu 旧图处理（2026-12-03）

历史审查中的 23 个 `i.namu.wiki` 地址在 Webtop 的 Chrome 通过 Cloudflare Turnstile 后仍然全部返回 `403 code:9`，说明不是挑战失败，而是图片服务端拒绝或文件已不再提供，无法按原地址恢复。

随后从 Namu 当前 AV 女优个人页取头像，替换对应三语页面并上传 release：

- 22 张成功取得并替换；`荒木レナ` 在 Namu 只有同名动漫角色条目，没有 AV 女优个人页，保留原图。
- 部分页面使用改名义：`蜜美杏` 使用 `후지이 란란`（藤井蘭々）页，`由愛可奈` 使用 `미즈카와 준`（水川潤）页，`奏音花音` 使用 `카나데 카논` 页。
- 每张图的 Namu 页面、原始 CDN 地址和旧 release 地址记录在 `maintenance/image-assets.json` 的 `source_page`、`source_alt`、`replaces` 字段，三语页面「参考资料」追加 Namu 链接。
- 分辨率偏低：飯島愛 337×450，紅音ほたる、冬月かえで 250×300，羽生ありさ 512×341。后续找到更高分辨率的官方或经纪公司图时应优先替换。

### 帆志科南头像补入（2026-12-06）

迁移时移除的 `@popopom81` 头像（`pbs.twimg.com/profile_images/2108190242318798848/`）仍返回 404，未恢复。2026-12-06 改用同一人物另一 X 账号 `@hosh_kana` 的公开头像（400×400）补入三语条目，参考资料追加该账号；资源为 `305f96e15635b1df4633.jpg`。这是本人自述账号头像，不是事务所官方肖像，画面与分辨率仍需按图片审查流程补记。

同日为 `作品/单部/EBOD-613.md` 三语正文补入既有 thumbnail 图片，消除 `thumbnail_metadata_only`；未新增资源。

### Wikimedia 同文件升级（2026-12-10）

35 张以 `thumb.wikimedia.org` 250px 缩略图镜像的女优照片，改为同一 Commons 文件的 500px 缩略图后重新发布：先逐张下载核对新版本宽度为 500px，再走 `mirror_images.py --publish` 上传并回写三语页面的 `thumbnail:` 与正文图。清单新条目的 `replaces` 记录旧 Release 地址，旧 250px 条目移除；旧资源按既有政策保留在 Release 中。处理明细（逐页映射）见 `image-audit-20261210.csv` 中归属为 `same_file_500px_upgrade_replaces_recorded` 的行。
