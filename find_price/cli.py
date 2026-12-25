"""命令行入口：批量查商品、单条查询、接口连通性测试。"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Iterable

from tqdm import tqdm

from .config import AppConfig, load_config
from .exporter import export_csv, export_excel, export_report, export_report_csv
from .inputs import parse_input_path, read_keywords
from .secondary.exporter import export_secondary_excel, export_secondary_json
from .secondary.inputs import parse_secondary_keyword, parse_secondary_path
from .secondary.pipeline import run_secondary_batch
from .service import (
    BatchOptions,
    ItemResult,
    all_shops_rows,
    flagship_rows,
    merge_brand_keywords,
    run_batch,
)
from .search import extract_items
from .taobao_client import MockClient, TaobaoClient, TaobaoError


def _make_client(config: AppConfig, mock: bool, fixture: str) -> TaobaoClient | MockClient:
    if mock:
        return MockClient(fixture)
    return TaobaoClient(
        app_key=config.app_key,
        app_secret=config.app_secret,
        gateway=config.gateway,
        timeout=config.timeout,
        max_retries=config.max_retries,
    )


def run_api_test(config: AppConfig) -> int:
    client = TaobaoClient(
        app_key=config.app_key,
        app_secret=config.app_secret,
        gateway=config.gateway,
        timeout=config.timeout,
        max_retries=config.max_retries,
    )
    try:
        data = client.call(
            config.method,
            q="手机壳",
            adzone_id=config.adzone_id,
            page_size=5,
            page_no=1,
        )
    except TaobaoError as exc:
        print(f"接口调用失败: {exc}", file=sys.stderr)
        return 1

    items = extract_items(data)
    print(f"接口调用成功，解析到商品 {len(items)} 条")
    for index, item in enumerate(items[:3], 1):
        print(
            f"{index}. {item['title'][:50]} | 原价 {item['price']:.2f} | "
            f"店铺 {item['shop'] or '-'} | 销量 {item['sales']}"
        )
    if not items:
        preview = json.dumps(data, ensure_ascii=False)
        print("未解析到商品，原始响应前 800 字符：")
        print(preview[:800])
    return 0


def _print_item(item: ItemResult) -> None:
    if item.status == "failed":
        tqdm.write(f"[失败] {item.query}: {item.error}")
        return
    if item.status == "cancelled":
        tqdm.write(f"[取消] {item.query}")
        return
    if item.kind == "secondary":
        result = item.result or {}
        main = result.get("主流价")
        if isinstance(main, (int, float)):
            method = result.get("主流价方式") or ""
            main_text = f"主流价 {main:.2f} 元" + (f"（{method}）" if method else "")
        else:
            main_text = "无数据"
        band = result.get("价格带")
        line = f"低价带 {band} | {main_text}" if band else main_text
        hint = result.get("主流价提示")
        if hint:
            line = f"{line} | {hint}"
        tqdm.write(
            f"[{result.get('样本状态', '完成')}] {item.query}: {line} | "
            f"锚点 {result.get('低价带样本') or '0 条 / 0 家'}"
        )
        return
    if item.kind == "all_shops" and item.summary is not None:
        lowest = item.summary.get("最低原价")
        lowest_text = f"{lowest:.2f} 元" if isinstance(lowest, (int, float)) else "-"
        tqdm.write(
            f"[完成] {item.query}: 匹配 {item.summary.get('匹配数', 0)} 条，最低原价 {lowest_text}"
        )
        return
    result = item.result
    if not result:
        tqdm.write(f"[完成] {item.query}")
        return
    result_type = result.get("结果类型")
    if result_type == "同规格":
        tqdm.write(
            f"[同规格/{result['店铺层级']}] {item.query}: "
            f"{result['同规格价格(元)']:.2f} 元 | {result['店铺']}"
        )
    elif result_type == "大规格换算":
        tqdm.write(
            f"[折算/{result['店铺层级']}] {item.query}: 正装 {result['正装规格']} "
            f"{result['正装大规格单价(元)']:.2f} 元 → {result['规格']} "
            f"合计 {result['换算小规格总价(元)']:.2f} 元 | {result['店铺']}"
        )
    elif result_type == "仅价格":
        tqdm.write(
            f"[仅价格/{result['店铺层级']}] {item.query}: "
            f"{result['同规格价格(元)']:.2f} 元 | {result['店铺']}"
        )
    elif result_type == "同款参考价":
        tqdm.write(
            f"[参考价/{result['店铺层级']}] {item.query}: "
            f"{result['同规格价格(元)']:.2f} 元 | {result['店铺']}"
        )
    else:
        tqdm.write(f"[未找到] {item.query}: {result.get('备注', '')}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="批量查询商品在淘宝上的原价（淘宝开放平台淘宝客接口）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""示例：
  python main.py --api-test
  python main.py --input 商品清单.xlsx --output 结果.xlsx
  python main.py --keyword "iPhone 16" --output 单个商品.xlsx
  python main.py --input 商品清单.xlsx --format csv --output 结果.csv
  python main.py --mock --keyword "手机壳" --output mock.xlsx
""",
    )
    parser.add_argument("--input", "-i", help="商品清单文件（.xlsx/.xlsm/.csv）")
    parser.add_argument("--sheet", help="Excel 工作表名称或序号，默认第一个")
    parser.add_argument("--column", help="商品名称所在列名，默认自动识别")
    parser.add_argument("--keyword", "-k", help="只查询单个商品名称")
    parser.add_argument("--output", "-o", default="结果.xlsx", help="输出文件路径（默认 结果.xlsx）")
    parser.add_argument("--format", "-f", choices=["excel", "csv"], help="输出格式，默认按输出后缀推断")
    parser.add_argument("--max-pages", type=int, help="每个关键词最多翻页数，默认读取配置")
    parser.add_argument(
        "--workers",
        type=int,
        help="二级市场同一商品的并发检索数，默认读取配置（config.yaml 的 secondary.workers）",
    )
    parser.add_argument(
        "--max-variants",
        type=int,
        help="二级市场每个商品最多检索档数，默认读取配置（secondary.max_variants）",
    )
    parser.add_argument("--top", type=int, help="全部店铺模式下每个商品保留的条数，默认 10")
    parser.add_argument(
        "--all-shops",
        action="store_true",
        help="输出全部店铺的比价明细（不做旗舰店筛选）",
    )
    parser.add_argument(
        "--brand-only",
        action="store_true",
        help="只用品牌官方旗舰店，不再使用其他旗舰店",
    )
    parser.add_argument(
        "--secondary",
        action="store_true",
        help="站外二级市场模式（淘宝代购 + 个人/昵称 C 店，合并统计）",
    )
    parser.add_argument(
        "--secondary-sample",
        action="store_true",
        help="二级市场·小样口径：小样/试用装标题不剔除，单独输出样本口径",
    )
    parser.add_argument(
        "--allow-sample",
        action="store_true",
        help="普通二级市场临时允许小样/试用装（会与正装混在同一价格带）",
    )
    parser.add_argument(
        "--json-out",
        help="二级市场模式额外输出 JSON 快照路径（可选）",
    )
    parser.add_argument("--config", default="config.yaml", help="配置文件路径")
    parser.add_argument("--api-test", action="store_true", help="测试凭据与接口权限")
    parser.add_argument("--mock", action="store_true", help="使用本地样例数据离线运行")
    parser.add_argument("--fixture", default="tests/fixtures/material_optional.json", help="Mock 样例文件")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not args.api_test and not args.input and not args.keyword:
        parser.error("请通过 --input 指定商品清单，或用 --keyword 查询单个商品")
    if sum(
        bool(flag)
        for flag in (
            args.all_shops,
            args.brand_only,
            args.secondary,
            args.secondary_sample,
        )
    ) > 1:
        parser.error("--all-shops、--brand-only、--secondary、--secondary-sample 只能选一个")

    try:
        config = load_config(args.config, require_credentials=not args.mock)
    except (FileNotFoundError, ValueError) as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    if args.api_test:
        return run_api_test(config)

    input_brands: list[str] = []
    skus: list = []
    try:
        if args.secondary or args.secondary_sample:
            parsed = (
                parse_secondary_path(
                    args.input, args.sheet, args.column, config.brand_keywords
                )
                if args.input
                else parse_secondary_keyword(args.keyword, config.brand_keywords)
            )
            keywords = parsed.queries
            input_brands = parsed.brands
            skus = parsed.skus
            print(f"二级市场模式：读取到 {len(keywords)} 个商品")
        elif args.input:
            parsed = parse_input_path(args.input, args.sheet, args.column)
            keywords = parsed.queries
            input_brands = parsed.brands
            print(f"从 {args.input} 读取到 {len(keywords)} 个商品名称")
        else:
            keywords = [args.keyword.strip()]
    except (FileNotFoundError, ValueError) as exc:
        print(f"读取输入失败: {exc}", file=sys.stderr)
        return 2

    mode = (
        "secondary_sample"
        if args.secondary_sample
        else "secondary"
        if args.secondary
        else "all_shops"
        if args.all_shops
        else "brand_official"
        if args.brand_only
        else "any_flagship"
    )
    options = BatchOptions(
        mode=mode,
        top_n=args.top or None,
        max_pages=args.max_pages or None,
        workers=args.workers or None,
        max_variants=args.max_variants or None,
        allow_sample=args.allow_sample or None,
        brand_keywords=(
            merge_brand_keywords(config.brand_keywords, input_brands)
            if input_brands
            else None
        ),
    )

    fixture = args.fixture
    if (
        args.mock
        and (args.secondary or args.secondary_sample)
        and fixture == "tests/fixtures/material_optional.json"
    ):
        fixture = "tests/fixtures/secondary_material.json"

    with tqdm(total=len(keywords), desc="查询中", unit="个") as bar:
        def _on_progress(item: ItemResult, processed: int, total: int) -> None:
            bar.update(1)
            _print_item(item)

        items = run_batch(
            queries=keywords,
            config=config,
            options=options,
            client_factory=lambda cfg: _make_client(cfg, args.mock, fixture),
            progress=_on_progress,
            skus=skus,
        ) if mode not in ("secondary", "secondary_sample") else run_secondary_batch(
            queries=keywords,
            skus=skus,
            config=config,
            options=options,
            client_factory=lambda cfg: _make_client(cfg, args.mock, fixture),
            progress=_on_progress,
        )

    output_format = args.format or (
        "csv" if str(args.output).lower().endswith(".csv") else "excel"
    )
    try:
        if mode in ("secondary", "secondary_sample"):
            output_path = args.output
            if not str(output_path).lower().endswith(".xlsx"):
                output_path = str(output_path) + ".xlsx"
            path = export_secondary_excel(items, output_path)
            print(f"已导出: {path}")
            if args.json_out:
                json_path = export_secondary_json(items, args.json_out)
                print(f"已导出 JSON: {json_path}")
            done = [item for item in items if item.status == "done"]
            failed = [item for item in items if item.status == "failed"]
            counts: dict[str, int] = {}
            for item in done:
                state = (item.result or {}).get("样本状态", "")
                counts[state] = counts.get(state, 0) + 1
            print(
                f"商品 {len(done)} 个 | "
                + " | ".join(f"{name} {count}" for name, count in counts.items())
                + f" | 失败 {len(failed)} 个"
            )
        elif mode == "all_shops":
            detail, summary, failed = all_shops_rows(items)
            if output_format == "csv":
                paths = export_csv(detail, summary, failed, args.output)
                print("已导出: " + ", ".join(str(p) for p in paths))
            else:
                path = export_excel(detail, summary, failed, args.output)
                print(f"已导出: {path}")
            print(f"明细 {len(detail)} 条 | 商品 {len(summary)} 个 | 失败 {len(failed)} 个")
        else:
            results, failed = flagship_rows(items)
            if output_format == "csv":
                paths = export_report_csv(results, failed, args.output)
                print("已导出: " + ", ".join(str(p) for p in paths))
            else:
                path = export_report(results, failed, args.output)
                print(f"已导出: {path}")
            counts: dict[str, int] = {}
            for result in results:
                counts[result["结果类型"]] = counts.get(result["结果类型"], 0) + 1
            print(
                f"商品 {len(results)} 个 | "
                + " | ".join(f"{name} {count}" for name, count in counts.items())
                + f" | 失败 {len(failed)} 个"
            )
    except PermissionError:
        print(
            f"无法写入 {args.output}：文件可能正被 Excel 打开。请关闭后重试，或用 --output 换一个文件名。",
            file=sys.stderr,
        )
        return 3

    return 0