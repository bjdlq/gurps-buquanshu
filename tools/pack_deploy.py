#!/usr/bin/env python3
"""打包发布产物：site/ → work/dist/泛统不全书-site-<日期>.zip（可直接上传静态托管）。

做三件小事：
  1. 刷新 robots.txt 与 sitemap.xml（正常已由 build_site.py 写好，这里只为
     「改了 site.yml 的 base_url、只想重新打包」的场景再刷一次）；
  2. 排除构建内部账本（.build-manifest.json）——它只对构建器有意义；
  3. 打 zip + 写一份上传说明。

用法：
    $PY tools\\pack_deploy.py                 # 打包
    $PY tools\\pack_deploy.py --no-zip         # 只刷 robots/sitemap
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_site as B  # noqa: E402  （复用同一套 robots/sitemap 生成，别各写一份）
import common as C  # noqa: E402

SKIP = {".build-manifest.json"}


def main() -> None:
    ap = argparse.ArgumentParser(description="打包发布产物")
    ap.add_argument("--site", default=str(C.SITE_DIR))
    ap.add_argument("--out", default="work/dist")
    ap.add_argument("--no-zip", action="store_true")
    args = ap.parse_args()

    site = Path(args.site)
    if not (site / "index.htm").exists():
        C.die(f"没找到 {site}/index.htm，先跑 tools/build_site.py")

    # robots/sitemap 由 build_site.emit_seo 统一生成（页面扩展名改了也不会留失效链接）
    # ⚠️ lastmod 必须一起传：这里是「没有 Item 列表」的重刷场景，
    #    2026-10-06 就是因为没传，打包时把构建刚写好的 lastmod 全冲掉了。
    cfg = C.load_site_config()
    base, n = B.emit_seo(site, cfg, set(), B.build_lastmod_map())
    print(f"robots.txt / sitemap.xml 已刷新（{n} 条 URL，域名 {base}）")
    if args.no_zip:
        return

    dst_dir = Path(args.out)
    dst_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d")
    zip_path = dst_dir / f"泛统不全书-site-{stamp}.zip"
    files = [p for p in sorted(site.rglob("*"))
             if p.is_file() and p.relative_to(site).as_posix() not in SKIP]
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            z.write(p, p.relative_to(site).as_posix())
    total = sum(p.stat().st_size for p in files)
    print(f"打包 {len(files)} 个文件（原始 {total/1024/1024:.1f} MB）→ {C.rel(zip_path)}"
          f"（{zip_path.stat().st_size/1024/1024:.1f} MB）")

    readme = dst_dir / "README-上传说明.txt"
    readme.write_text(
        "泛统不全书 · 上线包\n"
        "====================\n\n"
        f"包内是完整静态站点（{len(files)} 个文件）。上传到 Cloudflare Pages 的\n"
        "「Upload assets」后即可访问 https://" + base.split("//")[-1] + "/\n\n"
        "步骤见仓库里的 work/DEPLOY-公网部署.md。\n\n"
        "· 首页文件是 index.htm（同时有一份 index.html，根路径 / 也能打开）\n"
        "· 不要漏传 assets/ 与 topics/ 两个目录\n"
        "· 以后更新：重新 build_site.py + 重新打包 + 重新上传覆盖\n",
        encoding="utf-8")
    print(f"说明 → {C.rel(readme)}")


if __name__ == "__main__":
    main()
