import pytest
from datetime import datetime
from uuid import uuid4
from random import choice
from dacirco.enums import TCWorkerStatus, TCRequestStatus
from dacirco.dataclasses import TCRequest, TCWorker, SchedulerParameters, PodParameters, VMParameters
from dacirco.controller.momentum_scheduler import MomentumBasedScheduler

@pytest.fixture
def params():
    sched_params = SchedulerParameters(
        max_workers=5,
        call_interval=10,
        max_idle_time=20,
        algorithm=None,
        concentrate_workers=True,
        spread_workers=False,
        runner_type=None,
    )
    pod_params = {"default": PodParameters(image="dacirco-worker", cpu_request="100m", memory_request="100Mi", cpu_limit="500m", memory_limit="500Mi", node_selector="")}
    vm_params = {"default": VMParameters(image="dacirco-worker", flavor="m1.small", key="dacirco", security_group="dacirco", network="dacirco")}
    return sched_params, pod_params, vm_params

@pytest.fixture
def scheduler(params):
    return MomentumBasedScheduler(*params)

@pytest.fixture
def new_request():
    def _new_request(n: int, status=TCRequestStatus.waiting):
        return TCRequest(
            request_id=uuid4(),
            input_video=f"input_{n}.mp4",
            output_video=f"output_{n}.mp4",
            t_received=datetime.fromisoformat(f"2024-10-01T00:{n:02}:00"),
            bitrate=n,
            speed=choice(["fast", "medium", "faster", "veryfast", "ultrafast"]),
            status=status,
        )
    return _new_request

@pytest.fixture
def new_worker():
    def _new_worker(n: int, status=TCWorkerStatus.idle):
        return TCWorker(
            worker_id=uuid4(),
            name=f"worker_{n}",
            param_key="default",
            t_created=datetime.fromisoformat(f"2024-10-01T00:{n:02}:00"),
            status=status,
        )
    return _new_worker

def test_new_request_assign_to_idle_worker(scheduler, new_request, new_worker):
    req = new_request(1)
    worker = new_worker(1, TCWorkerStatus.idle)
    new_workers, pairs = scheduler.new_request(
        new_request_id=req.request_id,
        waiting_requests=[req],
        active_requests=[],
        running_workers=[worker]
    )
    # Le worker idle est assigné
    assert len(pairs) == 1
    assert pairs[0][0] == worker.worker_id
    assert pairs[0][1] == req.request_id
    # Pas de création de nouveaux workers si un idle existe
    assert new_workers == []

def test_worker_available_with_waiting(scheduler, new_request, new_worker):
    req = new_request(1)
    worker = new_worker(1, TCWorkerStatus.idle)
    workers_to_delete, pairs = scheduler.worker_available(
        worker_id=worker.worker_id,
        waiting_requests=[req],
        active_requests=[],
        running_workers=[worker]
    )
    assert len(pairs) == 1
    assert pairs[0][0] == worker.worker_id
    assert pairs[0][1] == req.request_id
    # Pas de suppression si travail à assigner
    assert workers_to_delete == []

def test_worker_available_kill_idle_worker_if_low_momentum(scheduler, new_worker):
    worker = new_worker(1, TCWorkerStatus.idle)
    # Simuler momentum faible
    scheduler._momentum = 10
    workers_to_delete, pairs = scheduler.worker_available(
        worker_id=worker.worker_id,
        waiting_requests=[],
        active_requests=[],
        running_workers=[worker]
    )
    assert workers_to_delete == [worker.worker_id]
    assert pairs == []

def test_worker_available_keep_idle_worker_if_high_momentum(scheduler, new_worker):
    worker = new_worker(1, TCWorkerStatus.idle)
    scheduler._momentum = 50  # supérieur au threshold 40
    workers_to_delete, pairs = scheduler.worker_available(
        worker_id=worker.worker_id,
        waiting_requests=[],
        active_requests=[],
        running_workers=[worker]
    )
    assert workers_to_delete == []
    assert pairs == []

def test_periodic_update_assigns_pending(scheduler, new_request, new_worker):
    req = new_request(1)
    worker = new_worker(1, TCWorkerStatus.idle)
    scheduler._momentum = 20  # moment faible
    new_workers, workers_to_delete, pairs = scheduler.periodic_update(
        waiting_requests=[req],
        active_requests=[],
        running_workers=[worker],
        time_now=datetime.utcnow()
    )
    assert pairs[0][0] == worker.worker_id
    assert pairs[0][1] == req.request_id
    # Le worker est assigné, donc pas de suppression
    assert workers_to_delete == []
    # Aucun nouveau worker créé si idle suffit
    assert new_workers == []

def test_periodic_update_kills_remaining_idle_if_low_momentum(scheduler, new_worker):
    worker1 = new_worker(1, TCWorkerStatus.idle)
    worker2 = new_worker(2, TCWorkerStatus.idle)
    scheduler._momentum = 0
    new_workers, workers_to_delete, pairs = scheduler.periodic_update(
        waiting_requests=[],
        active_requests=[],
        running_workers=[worker1, worker2],
        time_now=datetime.utcnow()
    )
    # Tous les idle restants doivent être tués
    assert set(workers_to_delete) == {worker1.worker_id, worker2.worker_id}
    assert new_workers == []
    assert pairs == []
