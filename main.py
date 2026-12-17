"""CLI entry point: run -> report -> export-hf."""

from typing import Optional

import typer
from dotenv import load_dotenv

from src import config
from src.adapters import ADAPTER_CLASSES
from src.exporter import export_hf, write_benchmarks_json
from src.metrics import aggregate, render_markdown_table
from src.models import PROFILES
from src.runner import load_records, run_benchmark, select_source, select_targets

app = typer.Typer(add_completion=False, help="Benchmark scraping / RAG extraction APIs on real billed cost.")


def _load_selected(source: str):
    records, resolved = select_source(load_records(config.raw_runs_path()), source)
    if not records:
        typer.secho(
            f"No '{resolved}' records in {config.raw_runs_path()}. Run `python main.py run` first.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(1)
    return records, resolved


@app.command()
def run(
    vendors: str = typer.Option(",".join(ADAPTER_CLASSES), help="Comma-separated vendors."),
    tier: str = typer.Option("all", help="all | tier_1_static | tier_2_js_spa | tier_3_cloudflare | tier_4_ecommerce"),
    profile: str = typer.Option("auto", help="auto | basic | js_render | stealth_js"),
    limit: Optional[int] = typer.Option(None, help="Max number of targets (round-robin across tiers)."),
    concurrency: int = typer.Option(3, help="Concurrent requests."),
    mock: bool = typer.Option(False, "--mock", help="Zero-cost simulated vendors; no API keys needed."),
    resume: bool = typer.Option(False, "--resume", help="Skip (vendor, target, profile) combos already in raw_runs.jsonl."),
) -> None:
    """Run the benchmark and append every result to data/raw_runs.jsonl."""
    import asyncio

    load_dotenv()
    vendor_list = [v.strip() for v in vendors.split(",") if v.strip()]
    unknown = [v for v in vendor_list if v not in ADAPTER_CLASSES]
    if unknown:
        raise typer.BadParameter(f"unknown vendors: {unknown}")
    if profile != "auto" and profile not in PROFILES:
        raise typer.BadParameter(f"profile must be auto or one of {PROFILES}")

    pricing = config.load_pricing()
    targets = select_targets(config.load_targets(), tier, limit)

    def show(r) -> None:
        typer.echo(
            f"{r.vendor:<10} {r.target_id:<28} {r.profile:<10} {r.validation_status:<16} "
            f"credits={r.billed_credits} usd={r.billed_usd_direct} {r.latency_ms:.0f}ms"
        )

    try:
        records = asyncio.run(
            run_benchmark(
                targets=targets,
                vendors=vendor_list,
                pricing=pricing,
                out_path=config.raw_runs_path(),
                profile=profile,
                concurrency=concurrency,
                mock=mock,
                resume=resume,
                on_record=show,
            )
        )
    except RuntimeError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    typer.echo(f"{len(records)} requests recorded -> {config.raw_runs_path()}")


@app.command()
def report(
    source: str = typer.Option("auto", help="auto | real | mock | all"),
) -> None:
    """Aggregate raw_runs.jsonl into data/benchmarks.json and print a Markdown table."""
    records, resolved = _load_selected(source)
    pricing = config.load_pricing()
    write_benchmarks_json(records, pricing, config.benchmarks_json_path(), resolved)
    if any(r.is_mock for r in records):
        typer.secho("NOTE: report includes synthetic --mock data.", fg=typer.colors.YELLOW)
    typer.echo(render_markdown_table(aggregate(records, pricing)))
    typer.echo(f"\nWrote {config.benchmarks_json_path()}")


@app.command("export-hf")
def export_hf_cmd(
    source: str = typer.Option("auto", help="auto | real | mock | all"),
) -> None:
    """Export Parquet, summary CSV and a Hugging Face Dataset Card to data/hf_export/."""
    records, resolved = _load_selected(source)
    paths = export_hf(records, config.load_pricing(), config.hf_export_dir(), resolved)
    for p in paths.values():
        typer.echo(f"Wrote {p}")


if __name__ == "__main__":
    app()
