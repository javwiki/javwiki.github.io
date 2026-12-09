---
name: add-actress-images
description: 为 javwiki 女优条目查找、核验、添加或修复头像图片。用于维护 thumbnail 和正文 actress-photo，排查失效、错人、低质量或许可不明的图片，以及使用仓库的图片镜像和检查流程。
---

# 添加女优图片

在仓库根目录操作。图片必须同时满足“人物身份可确认、来源可追溯、允许站点使用、URL 可稳定访问”；找不到合格图片时保持空缺。

## 选择来源

按以下顺序查找：

1. Wikimedia Commons 文件页：确认人物、作者、许可和原始文件。
2. 本人事务所或厂商的官方资料页：确认其使用条款允许外链或转载。
3. 本人官方社交账号：仅在可确认授权且链接稳定时使用。

`namu.wiki`、搜索结果缩略图、聚合站和转载站只能作为线索，不能直接证明版权或人物身份。不要把“公开可见”等同于“可转载”。优先选择身份清楚的肖像，避开海报、作品封面、水印图、截屏和无法确认人物的合照。

## 核验

1. 用条目的日文名、别名和读音交叉确认人物，防止同名错配。
2. 打开图片来源页，而非只检查 CDN URL。
3. 检查图片链接返回成功、内容类型为图片且分辨率足够。
4. 对 Wikimedia 图片优先使用 `Special:Redirect/file/{文件名}` 或规范化缩略图 URL；记录对应文件页作为参考资料。
5. 检查仓库中是否已有同一人物的不同 URL，避免无意义替换。

活动照本身不是淘汰理由；应根据构图、清晰度、时效和身份可辨识度选择。不得仅凭文件名自动判断图片正确。

## 写入条目

先改 `docs/zh/人物/女优/` 下的目标条目，再同步到日文和英文的同路径文件。在既有 YAML front matter 中加入经核验的图片 URL。

```yaml
thumbnail: https://example.com/image.jpg
```

在 H1 后加入正文图片，使用各语言条目的显示名写 `alt`。

```html
<img src="https://example.com/image.jpg" alt="女优名" class="actress-photo" style="float: right; max-width: 280px; margin-left: 20px; border-radius: 8px;" />
```

三语页面的 `thumbnail` 与正文 `src` 使用同一 URL。保留现有 front matter 字段。在三语「参考资料」中加入同一个来源说明页，链接文字按语言调整。替换图片时一并更新这两处图片引用和对应出处。

## 镜像、检查与发布

最终页面使用 GitHub Release `images` 的下载地址，来源和资源信息保存在 `maintenance/image-assets.json`。若已确认同一张图在清单里存在，可直接使用对应的 Release URL，并检查清单的页面引用是否一致。

新资源按[图片存放与 CI](../../../maintenance/image-hosting.md#发布流程)处理。`mirror_images.py --publish` 会扫描三语内容树、上传资产、改写页面和更新清单。获授权上传时，先检查当前工作区及待处理的外链，再运行发布命令。遇到下载或上传失败时，按图片存放文档处理，避免提交残留外链的页面。

```bash
uv run --locked --no-dev python scripts/content/mirror_images.py --publish
```

最后审查三语页面和清单的差异，并运行离线校验。完整构建见 [javwiki](../javwiki/SKILL.md#验证与发布)。

```bash
git diff --check
uv run --locked --no-dev python scripts/checks/audit_images.py
uv run --locked --no-dev python scripts/content/mirror_images.py --check
```
