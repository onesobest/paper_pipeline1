"""Run the phase-one paper metadata exporter without a frontend page."""

import argparse
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="按原始 DOI CSV 为下载成功的 PDF 生成论文元数据 Excel")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--all", action="store_true", help="处理数据库中所有包含成功 PDF 的任务")
    target.add_argument("--job-id", action="append", help="只处理指定任务；可以重复使用")
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("PAPER_PIPELINE_DATA_DIR", str(ROOT / "data")),
        help="项目数据目录",
    )
    parser.add_argument("--force", action="store_true", help="忽略已有断点记录，重新解析指定任务")
    parser.add_argument("--limit-jobs", type=int, default=0, help="测试时最多处理前 N 个任务，0 表示不限制")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    data_dir = Path(args.data_dir).resolve()

    from paper_web.metadata import MetadataWriter
    from paper_web.storage import PaperStore

    store = PaperStore(data_dir / "paper_pipeline.sqlite3")
    writer = MetadataWriter(store, data_dir / "paper_metadata", data_dir / "pdfs")
    if args.all:
        job_ids = [job["id"] for job in reversed(store.list_jobs()) if int(job.get("success") or 0) > 0]
    else:
        job_ids = list(dict.fromkeys(args.job_id or []))
    if args.limit_jobs > 0:
        job_ids = job_ids[: args.limit_jobs]

    if not job_ids:
        print("没有找到包含成功 PDF 的任务。")
        return 0

    failures = 0
    for index, job_id in enumerate(job_ids, start=1):
        print(f"[{index}/{len(job_ids)}] 开始处理 {job_id}", flush=True)
        try:
            result = writer.generate(job_id, force=args.force)
            if result["output_path"]:
                print(f"  已生成 {result['rows']} 行：{result['output_path']}", flush=True)
            else:
                print(f"  未生成Excel：没有有效PDF；跳过 {result['invalid']} 个文件", flush=True)
        except Exception as exc:
            failures += 1
            print(f"  处理失败：{exc}", flush=True)

    print(f"处理完成：任务 {len(job_ids)} 个，失败 {failures} 个。", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
