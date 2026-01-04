#!/usr/bin/env python3

import asyncio
import sys
from dataclasses import dataclass
from datetime import datetime

import click
import httpx
from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table


@dataclass
class Worker:
    name: str
    id: str
    cpus: str
    memory: str
    node: str
    state: str


@dataclass
class Job:
    id: str
    file_name: str
    bitrate: str
    speed: str
    state: str


class RestMonitor:
    def __init__(
        self,
        workers_base_url: str,
        jobs_base_url: str,
        refresh_interval: float,
        max_display_rows: int = 20,
    ):
        self.workers_base_url = workers_base_url
        self.jobs_base_url = jobs_base_url
        self.refresh_interval = refresh_interval
        self.max_display_rows = max_display_rows
        self.jobs_dict: dict[str, Job] = {}
        self.workers_dict: dict[str, Worker] = {}
        self.last_update = datetime.now()

    async def get_worker(self, worker_id: str):
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.workers_base_url}/{worker_id}", timeout=15.0
            )
            response_dict = response.json()
            return response_dict

    async def get_worker_state(self, worker_id: str):
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.workers_base_url}/{worker_id}/state", timeout=15.0
            )
            state = response.json()
            return {"id": worker_id, "state": state}

    async def get_workers(self):
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(self.workers_base_url, timeout=15.0)
                response.raise_for_status()  # Raise exception for HTTP errors
                response_dict = response.json()
                worker_id_list = response_dict["items"]

            if not worker_id_list:
                # No workers yet, keep existing dict
                return

            workers_task_list = []
            for worker_id in worker_id_list:
                workers_task_list.append(self.get_worker(worker_id=worker_id))
            worker_list = await asyncio.gather(*workers_task_list)
            worker_state_task_list = []
            for worker_id in worker_id_list:
                worker_state_task_list.append(
                    self.get_worker_state(worker_id=worker_id)
                )
            worker_state_list = await asyncio.gather(*worker_state_task_list)
            workers_dict: dict[str, Worker] = {}

            for w in worker_list:
                worker = Worker(
                    name=w["name"],
                    id=w["id"],
                    cpus=str(w["cpus"]),
                    memory=str(w["memory"]),
                    node=w["node"],
                    state="",
                )
                workers_dict[w["id"]] = worker
            for w in worker_state_list:
                workers_dict[w["id"]].state = w["state"]
            self.workers_dict = workers_dict
        except Exception as e:
            # Keep existing workers_dict on error
            raise e

    async def get_job(self, job_id: str):
        async with httpx.AsyncClient() as client:
            response = await client.get(f"{self.jobs_base_url}/{job_id}", timeout=15.0)
            response_dict = response.json()
            return {"id": job_id, "job_desc": response_dict}

    async def get_job_state(self, job_id: str):
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.jobs_base_url}/{job_id}/state", timeout=15.0
            )
            state = response.json()
            return {"id": job_id, "state": state}

    async def get_jobs(self):
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(self.jobs_base_url, timeout=15.0)
                response.raise_for_status()  # Raise exception for HTTP errors
                response_dict = response.json()
                job_id_list = response_dict["items"]

            if not job_id_list:
                # No jobs yet, keep existing dict
                return

            jobs_task_list = []
            for job_id in job_id_list:
                jobs_task_list.append(self.get_job(job_id=job_id))
            job_list = await asyncio.gather(*jobs_task_list)
            job_state_task_list = []
            for job_id in job_id_list:
                job_state_task_list.append(self.get_job_state(job_id=job_id))
            job_state_list = await asyncio.gather(*job_state_task_list)
            jobs_dict: dict[str, Job] = {}

            for j in job_list:
                job = Job(
                    id=j["id"],
                    file_name=j["job_desc"]["id_video"],
                    bitrate=str(j["job_desc"]["bitrate"]),
                    speed=j["job_desc"]["speed"],
                    state="",
                )
                jobs_dict[j["id"]] = job
            for j in job_state_list:
                jobs_dict[j["id"]].state = j["state"]
            self.jobs_dict = jobs_dict
        except Exception as e:
            # Keep existing jobs_dict on error
            raise e

    def create_workers_table(self) -> Table:
        """Create a Rich table for workers."""
        total_workers = len(self.workers_dict)
        title = f"Workers ({total_workers} total)"
        if total_workers > self.max_display_rows:
            title = f"Workers (showing {self.max_display_rows} of {total_workers})"

        table = Table(title=title, show_header=True, header_style="bold magenta")
        table.add_column("Name", style="cyan")
        table.add_column("ID", style="yellow")
        table.add_column("CPUs", justify="right")
        table.add_column("Memory", justify="right")
        table.add_column("Node", style="green")
        table.add_column("State", style="bold")

        # Get the most recent workers (limited by max_display_rows)
        workers_list = list(self.workers_dict.values())
        displayed_workers = (
            workers_list[-self.max_display_rows :]
            if len(workers_list) > self.max_display_rows
            else workers_list
        )

        for worker in displayed_workers:
            # Color code the state
            state_text = worker.state
            if worker.state == "IDLE":
                state_text = f"[green]{worker.state}[/green]"
            elif worker.state == "BUSY":
                state_text = f"[yellow]{worker.state}[/yellow]"
            elif worker.state == "BOOTING":
                state_text = f"[blue]{worker.state}[/blue]"
            elif worker.state == "STOPPED":
                state_text = f"[red]{worker.state}[/red]"

            table.add_row(
                worker.name,
                worker.id,
                worker.cpus,
                worker.memory,
                worker.node,
                state_text,
            )

        return table

    def create_jobs_table(self) -> Table:
        """Create a Rich table for jobs."""
        total_jobs = len(self.jobs_dict)
        title = f"Jobs ({total_jobs} total)"
        if total_jobs > self.max_display_rows:
            title = f"Jobs (showing {self.max_display_rows} of {total_jobs})"

        table = Table(title=title, show_header=True, header_style="bold magenta")
        table.add_column("ID", style="yellow")
        table.add_column("File Name", style="cyan")
        table.add_column("Bitrate", justify="right")
        table.add_column("Speed")
        table.add_column("State", style="bold")

        # Get the most recent jobs (limited by max_display_rows)
        jobs_list = list(self.jobs_dict.values())
        displayed_jobs = (
            jobs_list[-self.max_display_rows :]
            if len(jobs_list) > self.max_display_rows
            else jobs_list
        )

        for job in displayed_jobs:
            # Color code the state
            state_text = job.state
            if job.state == "COMPLETED":
                state_text = f"[green]{job.state}[/green]"
            elif job.state == "STARTED":
                state_text = f"[yellow]{job.state}[/yellow]"
            elif job.state == "WAITING":
                state_text = f"[blue]{job.state}[/blue]"
            elif job.state == "ERROR":
                state_text = f"[red]{job.state}[/red]"

            table.add_row(
                job.id,
                job.file_name,
                str(job.bitrate),
                job.speed,
                state_text,
            )

        return table

    def create_layout(self) -> Layout:
        """Create the layout for the monitor display."""
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="workers"),
            Layout(name="jobs"),
        )

        # Header with timestamp and counts
        worker_count = len(self.workers_dict)
        job_count = len(self.jobs_dict)
        header_text = (
            f"DaCirco Monitor - Last Update: {self.last_update.strftime('%Y-%m-%d %H:%M:%S')} | "
            f"Workers: {worker_count} | Jobs: {job_count}"
        )
        layout["header"].update(Panel(header_text, style="bold white on blue"))
        layout["workers"].update(Panel(self.create_workers_table()))
        layout["jobs"].update(Panel(self.create_jobs_table()))

        return layout

    async def get_all(self):
        """Fetch all data and update timestamp."""
        await asyncio.gather(
            self.get_workers(),
            self.get_jobs(),
        )
        self.last_update = datetime.now()


@click.command()
@click.option(
    "-p",
    "--port",
    type=int,
    default=8000,
    show_default=True,
    help="The port number of the REST server",
)
@click.option(
    "--rest-server",
    default="localhost",
    show_default=True,
    help="The name (or IP address) of the REST server",
)
@click.option(
    "--refresh-interval",
    default="3",
    show_default=True,
    type=float,
    help="How often to fetch the data (in seconds)",
)
@click.option(
    "--max-rows",
    default=5,
    show_default=True,
    type=int,
    help="Maximum number of rows to display in each table",
)
def run_rest_monitor(
    port: int, rest_server: str, refresh_interval: float, max_rows: int
):
    workers_base_url: str = f"http://{rest_server}:{port}/workers"
    jobs_base_url: str = f"http://{rest_server}:{port}/jobs"
    rest_monitor = RestMonitor(
        workers_base_url=workers_base_url,
        jobs_base_url=jobs_base_url,
        refresh_interval=refresh_interval,
        max_display_rows=max_rows,
    )

    async def monitor_loop():
        """Main monitoring loop with Live display."""
        # Initial data fetch before starting Live display
        try:
            await rest_monitor.get_all()
        except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as e:
            console = Console()
            console.print(f"[red]Cannot connect to REST API: {e}[/red]")
            console.print("[yellow]Make sure the REST API is running and accessible[/yellow]")
            console.print("[yellow]Monitor cannot start.[/yellow]")
            return
        except Exception as e:
            console = Console()
            console.print(f"[red]Error during initial data fetch: {e}[/red]")
            console.print(
                "[yellow]Make sure the REST API is running and accessible[/yellow]"
            )
            return

        with Live(
            rest_monitor.create_layout(), refresh_per_second=4, screen=True
        ) as live:
            while True:
                try:
                    await rest_monitor.get_all()
                    live.update(rest_monitor.create_layout())
                    await asyncio.sleep(refresh_interval)
                except KeyboardInterrupt:
                    break
                except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as e:
                    # REST API is unavailable - terminate monitor
                    # Stop Live display first to ensure message is visible
                    live.stop()
                    console = Console(file=sys.stderr)
                    console.print(f"\n[red]REST API connection failed: {type(e).__name__}[/red]")
                    console.print("[yellow]The REST API is not responding.[/yellow]")
                    console.print("[yellow]Terminating monitor...[/yellow]")
                    break
                except httpx.HTTPStatusError as e:
                    # HTTP error from REST API (e.g., 503 Service Unavailable)
                    if e.response.status_code == 503:
                        # Stop Live display first to ensure message is visible
                        live.stop()
                        console = Console(file=sys.stderr)
                        console.print("\n[red]REST API returned error 503: Service Unavailable[/red]")
                        console.print("[yellow]The REST API is not responding (backend controller may be down).[/yellow]")
                        console.print("[yellow]Terminating monitor...[/yellow]")
                        break
                    else:
                        # Other HTTP errors - log but continue
                        live.console.print(f"[red]HTTP Error {e.response.status_code}: {e}[/red]")
                        await asyncio.sleep(refresh_interval)
                except Exception as e:
                    # Other errors - stop and show full error for debugging
                    live.stop()
                    console = Console(file=sys.stderr)
                    console.print(f"\n[red]Unexpected error: {type(e).__name__}: {e}[/red]")
                    console.print("[yellow]Terminating monitor...[/yellow]")
                    break

    try:
        asyncio.run(monitor_loop())
    except KeyboardInterrupt:
        console = Console()
        console.print("\n[yellow]Monitor stopped by user[/yellow]")
