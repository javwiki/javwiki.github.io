# 维护脚本

所有命令从仓库根目录运行。

```text
scripts/
├── build_site.sh         # 手动三语严格构建与校验入口
├── checks/               # 源内容和生成站点的校验
├── content/              # 分类索引、导航生成与图片镜像
├── i18n/                 # 翻译装配、显示名和五十音索引维护
└── legacy/               # 归档的一次性抓取与修复脚本
```

| 路径 | 用途 |
| --- | --- |
| `build_site.sh` | 检查生成索引与导航、三语内容与维护数据，再严格构建三个版本，最后校验站内链接、语言切换和页面体积。 |
| `checks/check_i18n.py` | 检查三语结构、相对链接、女优索引覆盖、维护列表、排名镜像、作品受保护区和制作公司关系元数据。 |
| `checks/check_site.py` | 检查生成 HTML 的内部文件链接、锚点、语言切换和体积预算。 |
| `content/generate_indexes.py` | 从制作公司／厂牌元数据生成分类索引，从目录和本语页面标题生成三个配置中的完整导航；`--check` 只检查漂移。 |
| `i18n/en_display_names.py` | 从中文源生成英文显示名，更新英文页面与 `maintenance/en/list.{md,yaml}`；列头含 `(Japanese)` 的表格列保留日文显示名；`--check` 只报告。 |
| `i18n/en_index_pages.py` | 重建英文五十音行段索引和维护列表标题。 |
| `i18n/en_fix_name_openings.py` | 修正文首的英文显示名；`--check` 只报告。 |
| `checks/audit_images.py` | 清点当前三语全部 Markdown 中的 thumbnail、HTML、srcset、Markdown图片及引用式图片，报告缺图、三语差异、缩略图与正文不一致、缺少alt。拒绝空内容树；不把清点结果当作远程或视觉审查。`--output /tmp/image-inventory.json`可导出逐页记录。 |
| `content/mirror_images.py` | 把外链图片下载到 GitHub Release `images`，校验图片类型、写入 `maintenance/image-assets.json` 并改写三语页面；`--check` 离线检查是否有外链或清单缺失，`--check --verify` 再确认 release 资源存在。 |
| `i18n/assemble_actress.py` | 装配英文女优条目的 front matter 和图片，再检查结构；`--check` 只报告。 |

CI 通过 `pip install zensical pyyaml` 安装构建依赖，发布前执行 `mirror_images.py --check`；独立的 Images workflow 在内容或清单变化时执行 `--check --verify`。CI 不读取本地维护的 `uv.lock`，不调用其他维护脚本；`build_site.sh` 保留为手动完整校验入口。

每次 push 前，先完成修改；新增或移动页面、调整标题或关系元数据后，先生成索引与导航。随后从仓库根目录依次执行完整校验、测试、Ruff、依赖审计和差异检查：

```bash
uv run --locked --no-dev python scripts/content/generate_indexes.py
./scripts/build_site.sh
uv run --locked --group dev --group scraper pytest
uv run --locked --group dev ruff format --check scripts/checks scripts/content scrapers/fanza/spider.py tests
uv run --locked --group dev ruff check scripts/checks scripts/content scrapers/fanza/spider.py tests
uv run --locked --group dev --group scraper pip-audit
git diff --check
```

全部通过后检查工作区，只暂存本次修改的文件，提交并 push。失败时先修复并重跑；校验后继续修改时，重跑受影响的检查。单项检查用于定位问题，不能代替 push 前的完整流程。CI 在 push 后只构建和部署，不代替本地校验。

三语共用相对路径；女优页面位于 `docs/{lang}/人物/女优/{行}/{段}/`。维护资料和姓名映射见 [maintenance](../maintenance/README.md)，翻译约定见 [TRANSLATION.md](../maintenance/TRANSLATION.md)。

`legacy/` 中的脚本依赖已不存在的旧输入目录，保留作历史参考，不纳入日常构建。复用前需先调整输入、输出与依赖。

## 图片审查

严格构建已加入离线图片清点。无图片本身不导致构建失败；缺少alt、缩略图与正文不一致、三语图片引用不同会失败。缺图与外部访问失败均须保留在审查清单中，不能按文件名、扩展名或HTTP失败推定人物正确、内容适合或图片失效。

```bash
uv run --locked --no-dev python scripts/checks/audit_images.py --output /tmp/image-inventory.json
```

内容图片本身存放在 GitHub Release `images`，页面只引用 release 下载地址，来源、哈希和引用页面记录在 `maintenance/image-assets.json`。新增外链图片后先发布，再做离线检查：

```bash
uv run --locked --no-dev python scripts/content/mirror_images.py --publish
uv run --locked --no-dev python scripts/content/mirror_images.py --check
```

`--publish` 需要已登录且对仓库有写权限的 `gh`。详细流程和失败处理见[图片存放与 CI](../maintenance/image-hosting.md)。

[2026-10-11审查记录](../maintenance/image-audit-20261011.md)分别保存清点、访问、实际查看与来源核验范围。旧`legacy/audit_images.py`已转到当前入口，不再扫描迁移前的`src/`目录。
