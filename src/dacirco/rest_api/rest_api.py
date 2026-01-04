#!/usr/bin/env python3
import asyncio
import logging
import os
import signal
import sys
from typing import Optional

import click
import grpc  # type: ignore
import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request, Response

from dacirco.proto.dacirco_pb2 import (
    GrpcEmpty,
    GrpcRequestID,
    GrpcRequestIDList,
    GrpcTCRequest,
    GrpcTCRequestReply,
    GrpcTCRequestStatus,
    GrpcWorkerFullDesc,
    GrpcWorkerID,
    GrpcWorkerIDList,
    GrpcWorkerState,
)
from dacirco.proto.dacirco_pb2_grpc import DaCircogRPCServiceStub
from dacirco.rest_api.rest_api_schema import (
    Job,
    RequestIDsListRest,
    RequestState,
    Worker,
    WorkerIDsListRest,
    WorkerState,
)

_logger = logging.getLogger(__name__)


app = FastAPI(title="Da Circo API ")
g_grpc_channel: Optional[grpc.Channel] = None
g_grpc_stub: Optional[DaCircogRPCServiceStub] = None
g_grpc_server = ""
g_grpc_port = ""
g_monitor_task: Optional[asyncio.Task] = None


async def monitor_grpc_connection():
    """Monitor the gRPC channel state and terminate if connection is lost."""
    global g_grpc_stub

    if g_grpc_stub is None:
        _logger.error("No gRPC stub to monitor")
        return

    _logger.info("Starting gRPC connection monitor")

    try:
        while True:
            # Actively check connection by making a lightweight RPC call
            try:
                # Use a short timeout to fail fast if controller is down
                g_grpc_stub.get_requests(GrpcEmpty(), timeout=2)
            except grpc.RpcError as e:
                if e.code() == grpc.StatusCode.UNAVAILABLE:
                    _logger.error(
                        "gRPC controller is unavailable. Connection lost. Terminating REST API."
                    )
                    # Send SIGTERM to ourselves to trigger graceful shutdown
                    os.kill(os.getpid(), signal.SIGTERM)
                    break
                else:
                    # Other gRPC errors should not terminate the service
                    _logger.warning("gRPC health check error: %s", e)

            # Wait before next check (check every 3 seconds)
            await asyncio.sleep(3)
    except Exception as e:
        _logger.error("Error in gRPC connection monitor: %s", e)
        os.kill(os.getpid(), signal.SIGTERM)


@app.on_event("startup")
async def startup_event():
    """Initialize gRPC connection on startup."""
    global g_grpc_channel, g_grpc_stub, g_monitor_task

    grpc_target = f"{g_grpc_server}:{g_grpc_port}"
    _logger.info("Connecting to gRPC server at %s", grpc_target)

    # Create persistent channel
    g_grpc_channel = grpc.insecure_channel(grpc_target)
    g_grpc_stub = DaCircogRPCServiceStub(g_grpc_channel)

    # Test connection
    try:
        g_grpc_stub.get_requests(GrpcEmpty(), timeout=5)
        _logger.info("Successfully connected to gRPC server")
    except grpc.RpcError as e:
        _logger.error("Failed to connect to gRPC server: %s", e)
        _logger.error("REST API cannot start without controller connection. Exiting.")
        sys.exit(1)

    # Start connection monitoring task
    g_monitor_task = asyncio.create_task(monitor_grpc_connection())


@app.on_event("shutdown")
async def shutdown_event():
    """Clean up resources on shutdown."""
    global g_grpc_channel, g_monitor_task

    _logger.info("Shutting down REST API")

    # Cancel monitor task
    if g_monitor_task:
        g_monitor_task.cancel()
        try:
            await g_monitor_task
        except asyncio.CancelledError:
            pass

    # Close gRPC channel
    if g_grpc_channel:
        g_grpc_channel.close()
        _logger.info("gRPC channel closed")


def _handle_grpc_error(e: grpc.RpcError) -> None:
    """Handle gRPC errors and terminate if controller is unavailable."""
    if e.code() == grpc.StatusCode.UNAVAILABLE:
        _logger.error("gRPC controller unavailable during request. Terminating REST API.")
        # Trigger shutdown
        os.kill(os.getpid(), signal.SIGTERM)
    raise HTTPException(status_code=503, detail=f"Service unavailable: {e.details()}")


@app.get("/jobs", response_model=RequestIDsListRest, status_code=200)
async def get_jobs():
    """Handler for the GET /jobs request.

    Returns the list of all active and terminated jobs.
    """
    try:
        grpc_response: GrpcRequestIDList = g_grpc_stub.get_requests(GrpcEmpty())
        return {"items": list(grpc_response.request_ids), "has_more": False}
    except grpc.RpcError as e:
        _handle_grpc_error(e)


@app.get("/jobs/{jobId}", response_model=Job, status_code=200)
async def get_job(jobId: str):
    """Handler for the GET /jobs/{jobId} request.

    Returns information about job #jobId

    :return: the description of the job

    :param jobId: the ID of the job
    """
    try:
        grpc_response: GrpcTCRequest = g_grpc_stub.get_request(GrpcRequestID(request_id=jobId))
        if grpc_response.input_video:
            res = Job(
                id_video=grpc_response.input_video,
                bitrate=grpc_response.bitrate,
                speed=grpc_response.speed,
            )
        else:
            res = {}
            raise HTTPException(status_code=404, detail="Request does not exist")

        return res
    except grpc.RpcError as e:
        _handle_grpc_error(e)


@app.get("/jobs/{jobId}/state")
async def get_job_state(jobId: str):
    """Handler for the GET /jobs/{jobID}/state request.

    Returns the state of job #jobId

    :return: the state of the job

    :param jobId: the ID of the job
    """
    try:
        grpc_response: GrpcTCRequestStatus = g_grpc_stub.get_request_status(
            GrpcRequestID(request_id=jobId)
        )
        res = RequestState.ERROR
        if grpc_response.request_status is GrpcTCRequestStatus.NOT_FOUND:
            raise HTTPException(status_code=404, detail="Request does not exist")
        elif grpc_response.request_status is GrpcTCRequestStatus.WAITING:
            res = RequestState.WAITING
        elif grpc_response.request_status is GrpcTCRequestStatus.STARTED:
            res = RequestState.STARTED
        elif grpc_response.request_status is GrpcTCRequestStatus.COMPLETED:
            res = RequestState.COMPLETED
        elif grpc_response.request_status is GrpcTCRequestStatus.ERROR:
            res = RequestState.ERROR
        else:
            raise HTTPException(status_code=503, detail="Internal server error")
        return res
    except grpc.RpcError as e:
        _handle_grpc_error(e)


@app.post("/jobs", status_code=201)
async def create_job(
    request: Request,
    response: Response,
    job: Job = Body(
        ...,
        examples=[
            {
                "id_video": "vid-12.mp4",
                "bitrate": 7000,
                "speed": "ultrafast",
            }
        ],
    ),
):
    """Handler for the POST /jobs/{"id_video", "bitrate", "speed"} request.

    Ask Da Circo Job Manager to create a new job to handle this request.
    Returns the Id of the created job.

    :param request: the received request
    :param response: the answer sent in response of the request
    :param job: the parameters of the job to create
    """
    try:
        _logger.debug("New job request, video: %s, ", job.id_video)
        grpc_response: GrpcTCRequestReply = g_grpc_stub.submit_request(
            GrpcTCRequest(
                input_video=job.id_video,
                bitrate=job.bitrate,
                speed=job.speed,
                output_video="out-" + job.id_video,
            )
        )
        _logger.debug(
            "Grpc response: %s, request_id: %s",
            str(grpc_response.success),
            grpc_response.request_id,
        )
        resp = []
        resp.append(f"http://{request.url.hostname}:{request.url.port}")
        resp.append("jobs")
        resp.append(grpc_response.request_id)
        response.headers["Location"] = "/".join(resp)
        return grpc_response.request_id
    except grpc.RpcError as e:
        _handle_grpc_error(e)


@app.get("/workers", response_model=WorkerIDsListRest, status_code=200)
async def get_workers():
    """Handler for the GET /workers request.

    Returns the list of all active and stopped workers.
    """
    try:
        grpc_response: GrpcWorkerIDList = g_grpc_stub.get_workers(GrpcEmpty())
        return {"items": list(grpc_response.worker_ids), "has_more": False}
    except grpc.RpcError as e:
        _handle_grpc_error(e)


@app.get("/workers/{workerId}", response_model=Worker, status_code=200)
async def get_worker(workerId: str):
    """Handler for the GET /workers/{workerId} request.

    Returns information about worker #workerId

    :return: the description of the worker

    :param workerId: the ID of the worker
    """
    try:
        grpc_response: GrpcWorkerFullDesc = g_grpc_stub.get_worker(
            GrpcWorkerID(worker_id=workerId)
        )
        if grpc_response.name:
            res = Worker(
                name=grpc_response.name,
                id=grpc_response.id,
                cpus=grpc_response.cpus,
                memory=grpc_response.memory,
                node=grpc_response.node,
            )
        else:
            res = {}
            raise HTTPException(status_code=404, detail="Worker does not exist")

        return res
    except grpc.RpcError as e:
        _handle_grpc_error(e)


@app.get("/workers/{workerId}/state")
async def get_worker_state(workerId: str):
    """Handler for the GET /workers/{workerId}/state request.

    Returns the state of the worker with id #workerId

    :return: the state of the worker

    :param workerId: the ID of the worker
    """
    try:
        grpc_response: GrpcWorkerState = g_grpc_stub.get_worker_status(
            GrpcWorkerID(worker_id=workerId)
        )
        res = RequestState.ERROR
        if grpc_response.worker_status is GrpcWorkerState.NOT_FOUND:
            raise HTTPException(status_code=404, detail="Worker does not exist")
        elif grpc_response.worker_status is GrpcWorkerState.BOOTING:
            res = WorkerState.BOOTING
        elif grpc_response.worker_status is GrpcWorkerState.BUSY:
            res = WorkerState.BUSY
        elif grpc_response.worker_status is GrpcWorkerState.IDLE:
            res = WorkerState.IDLE
        elif grpc_response.worker_status is GrpcWorkerState.STOPPED:
            res = WorkerState.STOPPED
        else:
            raise HTTPException(status_code=503, detail="Internal server error")
        return res
    except grpc.RpcError as e:
        _handle_grpc_error(e)


@click.command()
@click.option("-v", "--verbose", count=True, help="Increase verbosity")
@click.option(
    "-p",
    "--port",
    type=int,
    default=8000,
    show_default=True,
    help="The port number to bind to",
)
@click.option(
    "--grpc-server",
    default="localhost",
    show_default=True,
    help="The name (or IP address) of the gRPC server",
)
@click.option(
    "--grpc-port",
    default="50051",
    show_default=True,
    help="The port number of the gRPC server",
)
def run_rest_api(verbose: int, port: int, grpc_server: str, grpc_port: int):
    global g_grpc_server, g_grpc_port

    loglevel = logging.WARN
    if verbose == 1:
        loglevel = logging.INFO
    elif verbose == 2:
        loglevel = logging.DEBUG
    logger = logging.getLogger("")
    logger.setLevel(loglevel)
    g_grpc_server = grpc_server
    g_grpc_port = str(grpc_port)
    _logger.debug("grpc server: %s:%s", g_grpc_server, g_grpc_port)
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")  # type: ignore
